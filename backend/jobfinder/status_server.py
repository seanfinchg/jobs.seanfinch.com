from __future__ import annotations

import hmac
import json
import os
import sqlite3
import sys
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TypedDict
from urllib.parse import parse_qs, urlsplit

from pydantic import TypeAdapter, ValidationError

from jobfinder.engine import DB_PATH, RUN_LOCK_MAX_AGE_SECONDS

# Board health and scrape progress only, never job content or the answer bank.
# Binds to loopback by default. To listen on another interface (for example
# 0.0.0.0 inside the Docker container, so the published port can reach it),
# set JOBFINDER_STATUS_HOST; a non-loopback host also requires
# JOBFINDER_STATUS_TOKEN, sent as "Authorization: Bearer <token>" or ?token=.
PORT = int(os.environ.get("JOBFINDER_STATUS_PORT", "8787"))
DEFAULT_HOST = "127.0.0.1"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

LOCK_PATH = Path(str(DB_PATH) + ".run-lock")
PROGRESS_PATH = Path(str(DB_PATH) + ".scrape-progress.json")
LAST_SCRAPE_PATH = Path(os.environ.get("JOBFINDER_DATA_DIR", "/data")) / "last-scrape-epoch"

# Real boards finish in low single-digit seconds to about a minute (even a
# huge Workday tenant with hundreds of paginated requests lands well under
# this). Found the hard way on 2026-10-02: a single board hung for 9+ hours
# with zero network activity and nothing on the dashboard said so -- it just
# kept showing the last board that *had* completed, looking perfectly
# healthy. This is a separate, earlier warning than RUN_LOCK_MAX_AGE_SECONDS
# (which means "abandon and allow a redeploy to recreate the container") --
# this one means "still within the no-redeploy window, but worth a human
# looking at."
STALL_WARNING_SECONDS = 10 * 60


class ProgressFile(TypedDict, total=False):
    """engine.Progress as read back from disk. Every key is optional: the
    file may come from an older engine or be read mid-write."""

    profile: str
    adapter: str | None
    token: str | None
    boards_done: int
    boards_total: int
    total_stored: int
    started_at: str
    updated_at: str
    in_flight_since: str | None
    finished_at: str | None


class FailingBoard(TypedDict):
    adapter: str
    board_token: str
    last_ok: str | None
    last_error: str | None


class BoardHealth(TypedDict):
    total_boards: int
    failing: list[FailingBoard]
    total_jobs: int | None


class Status(TypedDict):
    scraping: bool
    progress: ProgressFile | None
    in_flight_seconds: float | None
    stalled: bool
    last_scrape_at: str | None
    board_health: BoardHealth
    checked_at: str


_PROGRESS_FILE: TypeAdapter[ProgressFile] = TypeAdapter(ProgressFile)


def _read_progress() -> ProgressFile | None:
    if not PROGRESS_PATH.exists():
        return None
    try:
        return _PROGRESS_FILE.validate_json(PROGRESS_PATH.read_text())
    except (OSError, ValidationError):
        return None


def _lock_age_seconds() -> float | None:
    if not LOCK_PATH.exists():
        return None
    return time.time() - LOCK_PATH.stat().st_mtime


def _is_scraping() -> bool:
    age = _lock_age_seconds()
    return age is not None and age < RUN_LOCK_MAX_AGE_SECONDS


def _last_scrape_iso() -> str | None:
    if not LAST_SCRAPE_PATH.exists():
        return None
    try:
        epoch = float(LAST_SCRAPE_PATH.read_text().strip())
    except (OSError, ValueError):
        return None
    return datetime.fromtimestamp(epoch, tz=UTC).isoformat()


def _board_health_summary() -> BoardHealth:
    """Read-only against the live DB -- board_health is written by engine.py
    mid-run, so this needs to tolerate reading while a write is in flight
    rather than lock the writer out (SQLite's WAL mode already makes that
    safe, see docker-entrypoint.sh's own symlink comment for why the DB
    lives on the persistent volume in the first place)."""
    if not Path(DB_PATH).exists():
        return {"total_boards": 0, "failing": [], "total_jobs": None}
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        total_boards = conn.execute("SELECT COUNT(*) FROM board_health").fetchone()[0]
        failing: list[FailingBoard] = [
            {
                "adapter": row["adapter"],
                "board_token": row["board_token"],
                "last_ok": row["last_ok"],
                "last_error": row["last_error"],
            }
            for row in conn.execute(
                """SELECT adapter, board_token, last_ok, last_error FROM board_health
                   WHERE last_error IS NOT NULL ORDER BY adapter, board_token LIMIT 50"""
            ).fetchall()
        ]
        total_jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        return {"total_boards": total_boards, "failing": failing, "total_jobs": total_jobs}
    finally:
        conn.close()


def _in_flight_seconds(progress: ProgressFile | None) -> float | None:
    in_flight_since = progress.get("in_flight_since") if progress else None
    if not in_flight_since:
        return None
    since = datetime.fromisoformat(in_flight_since)
    return (datetime.now(UTC) - since).total_seconds()


def build_status() -> Status:
    progress = _read_progress()
    health = _board_health_summary()
    in_flight_seconds = _in_flight_seconds(progress)
    return {
        "scraping": _is_scraping(),
        "progress": progress,
        "in_flight_seconds": in_flight_seconds,
        "stalled": in_flight_seconds is not None and in_flight_seconds > STALL_WARNING_SECONDS,
        "last_scrape_at": _last_scrape_iso(),
        "board_health": health,
        "checked_at": datetime.now(UTC).isoformat(),
    }


def _render_html(status: Status) -> str:
    progress = status["progress"]
    if status["scraping"] and progress:
        boards_total = progress.get("boards_total")
        pct = round(100 * progress.get("boards_done", 0) / boards_total) if boards_total else 0
        in_flight_seconds = status["in_flight_seconds"]
        if in_flight_seconds is not None:
            board_line = (
                f"-- currently fetching <code>{progress.get('adapter')}:{progress.get('token')}</code> "
                f"(started {round(in_flight_seconds)}s ago)"
            )
            stall_html = (
                f"""<p style="color:#e07b39;"><strong>Possibly stalled</strong> --
                    no activity on this board for over {round(in_flight_seconds / 60)} minute(s),
                    well past how long any real board has taken historically.</p>"""
                if status["stalled"]
                else ""
            )
        else:
            board_line = (
                f"-- last completed <code>{progress.get('adapter')}:{progress.get('token')}</code>"
            )
            stall_html = ""
        progress_html = f"""
        <p><strong>Scraping now</strong> -- profile <code>{progress.get("profile")}</code></p>
        <p>Board {progress.get("boards_done")} of {boards_total} ({pct}%) {board_line}</p>
        {stall_html}
        <p>{progress.get("total_stored")} posting(s) stored/updated so far this run, started {progress.get("started_at")}</p>
        """
    elif progress:
        progress_html = f"""
        <p><strong>Idle</strong> -- last run (<code>{progress.get("profile")}</code>) finished
           {progress.get("finished_at", "unknown")}</p>
        <p>{progress.get("boards_done")} of {progress.get("boards_total")} boards,
           {progress.get("total_stored")} posting(s) stored/updated</p>
        """
    else:
        progress_html = "<p>No scrape has run yet since this container started.</p>"

    failing_rows = "".join(
        f"<tr><td>{f['adapter']}</td><td>{f['board_token']}</td>"
        f"<td>{f['last_ok'] or '&mdash;'}</td><td>{f['last_error']}</td></tr>"
        for f in status["board_health"]["failing"]
    )
    failing_html = (
        f"<table><thead><tr><th>Adapter</th><th>Board</th><th>Last OK</th><th>Last error</th></tr></thead>"
        f"<tbody>{failing_rows}</tbody></table>"
        if failing_rows
        else "<p>No boards currently failing.</p>"
    )

    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta http-equiv="refresh" content="15">
<title>jobfinder status</title>
<style>
body {{ font-family: system-ui, sans-serif; background: #1a1a1a; color: #e5e5e5; padding: 2rem; max-width: 800px; margin: 0 auto; }}
code {{ background: #2a2a2a; padding: 0.1rem 0.3rem; border-radius: 3px; }}
table {{ width: 100%; border-collapse: collapse; margin-top: 0.5rem; }}
th, td {{ text-align: left; padding: 0.4rem 0.6rem; border-bottom: 1px solid #333; font-size: 0.85rem; }}
h1 {{ font-size: 1.3rem; }} h2 {{ font-size: 1rem; color: #aaa; margin-top: 2rem; }}
</style></head>
<body>
<h1>jobfinder scrape status</h1>
{progress_html}
<h2>Last completed scrape</h2>
<p>{status["last_scrape_at"] or "never"}</p>
<h2>Total jobs in DB</h2>
<p>{status["board_health"]["total_jobs"]}</p>
<h2>Board health -- {len(status["board_health"]["failing"])} of {status["board_health"]["total_boards"]} currently failing</h2>
{failing_html}
<p style="color:#666; font-size:0.8rem; margin-top:2rem;">Checked {status["checked_at"]} -- refreshes every 15s.</p>
</body></html>"""


class StatusServerConfigError(ValueError):
    """The bind settings are unsafe: a non-loopback host without a token."""


def resolve_bind(env: dict[str, str] | None = None) -> tuple[str, str | None]:
    """Return (host, token) from the environment. Loopback needs no token;
    any other host refuses to start without one."""
    env = dict(os.environ) if env is None else env
    host = env.get("JOBFINDER_STATUS_HOST", "").strip() or DEFAULT_HOST
    token = env.get("JOBFINDER_STATUS_TOKEN", "").strip() or None
    if host not in LOOPBACK_HOSTS and token is None:
        raise StatusServerConfigError(
            f"JOBFINDER_STATUS_HOST={host} is not loopback; set JOBFINDER_STATUS_TOKEN "
            "so the status page is not readable without auth"
        )
    return host, token


def is_authorized(token: str | None, authorization: str | None, path: str) -> bool:
    """True when no token is configured, or the request carries it as a Bearer
    header or a ?token= query parameter. Compared in constant time."""
    if token is None:
        return True
    expected = token.encode("utf-8")
    if authorization and authorization.startswith("Bearer "):
        presented = authorization[len("Bearer ") :].strip().encode("utf-8")
        if hmac.compare_digest(presented, expected):
            return True
    for candidate in parse_qs(urlsplit(path).query).get("token", []):
        if hmac.compare_digest(candidate.encode("utf-8"), expected):
            return True
    return False


class _Handler(BaseHTTPRequestHandler):
    token: str | None = None

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass  # the container's own stdout is for scrape progress, not HTTP access logs

    def do_GET(self) -> None:  # noqa: N802
        if not is_authorized(self.token, self.headers.get("Authorization"), self.path):
            body = b"unauthorized\n"
            self.send_response(401)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("WWW-Authenticate", "Bearer")
            self.end_headers()
            self.wfile.write(body)
            return
        status = build_status()
        if urlsplit(self.path).path == "/health.json":
            body = json.dumps(status).encode("utf-8")
            content_type = "application/json"
        else:
            body = _render_html(status).encode("utf-8")
            content_type = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def make_server(host: str, port: int, token: str | None) -> ThreadingHTTPServer:
    handler = type("_ConfiguredHandler", (_Handler,), {"token": token})
    return ThreadingHTTPServer((host, port), handler)


def serve() -> None:
    try:
        host, token = resolve_bind()
    except StatusServerConfigError as exc:
        print(f"status server not started: {exc}", file=sys.stderr)
        sys.exit(2)
    make_server(host, PORT, token).serve_forever()


if __name__ == "__main__":
    serve()
