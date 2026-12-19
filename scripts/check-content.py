#!/usr/bin/env python3
"""Content policy for CI: commits credit the owner only and carry no personal data.

Vendored from the harness baseline (device/hooks/content_policy.py and pii_gate.py, same
patterns), so it runs on any runner with python3 and git, and nothing else. Edit it in the
harness and copy it out; don't fork it per repo.

AI credit (commit messages, commit identities, added lines): co-author trailers naming an AI
tool, "generated with <tool>" footers, tool session links, the assistant's noreply address and
the robot emoji. Plain mentions pass (CLAUDE.md, ".claude/", a headline about AI).

Personal data (files the commits add or change, as they are now): .env files, database files,
real exports, large data files in test or data folders, many emails, phone numbers or street
addresses in one file, any SSN-shaped number, dates of birth. A file passes when it is listed in
.pii-allow (one glob per line) or sits next to a README that says `synthetic: true`.

    python3 scripts/check-content.py range <a..b>    CI: every commit in a range
    python3 scripts/check-content.py msg <file>      commit-msg hook
    python3 scripts/check-content.py text            text on stdin (PR title and body)

Exit 1 when something is found, one line per problem on stderr. The offending text is never
echoed, so a CI log can't leak it. Standard library only.
"""

from __future__ import annotations

import fnmatch
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

# ---------------------------------------------------------------- AI credit

AI = "claude|anthropic|copilot|chatgpt|openai|gemini|cursor|codeium|windsurf|devin"
AI_NAME = re.compile(rf"\b({AI})\b", re.IGNORECASE)
ATTRIBUTION = (
    re.compile(rf"^\s*co-authored-by:.*\b({AI})\b", re.IGNORECASE),
    re.compile(
        rf"\b(generated|written|made|created|authored|built)\s+(with|by|using|in)\s+\[?({AI})\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bnoreply@anthropic\.com\b", re.IGNORECASE),
    re.compile(r"claude\.(com|ai)/(claude-)?code", re.IGNORECASE),
    re.compile("\U0001f916"),
)

# Files that legitimately contain the patterns this script looks for.
SELF_NAMES = frozenset(
    {
        "check-content.py",
        "check-content.ts",
        "check-content.mjs",
        "check-content.test.mjs",
        "test_check_content.py",
        "test_device_hooks.py",
        "test_guard.py",
        "content_policy.py",
        "pii_gate.py",
    }
)
SKIP = re.compile(
    r"(^|/)(node_modules|\.venv|venv|dist|build|\.next)/"
    r"|(^|/)(pnpm-lock\.yaml|package-lock\.json|yarn\.lock|poetry\.lock|uv\.lock|Cargo\.lock"
    r"|gradle\.lockfile)$"
    r"|\.(png|jpe?g|webp|gif|ico|pdf|woff2?|ttf|zip|gz|mp4|mp3|svg|jar)$",
    re.IGNORECASE,
)


def attribution_problem(line: str) -> str | None:
    """``"AI attribution"`` if the line credits an AI tool, else None."""
    return "AI attribution" if any(p.search(line) for p in ATTRIBUTION) else None


def scan_text(where: str, text: str) -> list[str]:
    """Every AI-credit problem in ``text``, as ``"<where>, line <n>: <why>"``."""
    problems: list[str] = []
    for index, line in enumerate(text.splitlines(), start=1):
        why = attribution_problem(line)
        if why:
            problems.append(f"{where}, line {index}: {why}")
    return problems


# ---------------------------------------------------------------- personal data

LARGE_BYTES = 100 * 1024
MAX_SCAN_BYTES = 5 * 1024 * 1024
ENV_FILE = re.compile(r"(^|/)\.env(\.[^/]+)?$", re.IGNORECASE)
ENV_TEMPLATE = re.compile(r"\.(example|sample|template|dist|defaults?)$", re.IGNORECASE)
DATABASE = re.compile(r"\.(sqlite3?|sqlite-wal|sqlite-shm|db|mdb|accdb)$", re.IGNORECASE)
EXPORT_DIRS = frozenset({"exports", "export", "dumps", "dump"})
DATA_DIRS = frozenset(
    {"test", "tests", "__tests__", "fixtures", "__fixtures__", "testdata", "data", "seed", "seeds"}
)
SOURCE_EXT = re.compile(
    r"\.(ts|tsx|mts|cts|js|jsx|mjs|cjs|py|rb|go|rs|java|kt|kts|scala|cs|fs|php|swift|dart|c|h"
    r"|cc|cpp|hpp|m|lua|sh|ps1|vue|svelte|astro|css|scss)$",
    re.IGNORECASE,
)
DATA_EXT = re.compile(r"\.(csv|tsv|json|ndjson|jsonl|xlsx?|sql|xml|vcf|parquet)$", re.IGNORECASE)
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b")
EXAMPLE_EMAIL = re.compile(
    r"@(example\.(com|org|net)|test\.com|localhost|users\.noreply\.github\.com)$"
    r"|^(noreply|no-reply|test|user|you|name|someone|admin|info|hello|contact)@",
    re.IGNORECASE,
)
PHONE = re.compile(r"(?<![\w.])(\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?![\w.])")
SSN = re.compile(r"(?<![\w-])(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?![\w-])")
DOB = re.compile(
    r"\b(dob|date[ _-]?of[ _-]?birth|birth[ _-]?date|birthday)\b"
    r"\W{0,4}\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}",
    re.IGNORECASE,
)
STREET = re.compile(
    r"\b\d{1,5}\s+(?:[A-Z][a-z]+\s+){1,3}(Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln"
    r"|Drive|Dr|Court|Ct|Way|Place|Pl)\b\.?"
)
PROFILE = re.compile(
    r"https?://(www\.)?(instagram\.com|facebook\.com|x\.com|twitter\.com|tiktok\.com/@"
    r"|linkedin\.com/in|threads\.net/@|bsky\.app/profile)/?[A-Za-z0-9_.@-]+",
    re.IGNORECASE,
)
#: How many distinct hits in one file make it look like real personal data.
THRESHOLDS = {"emails": 10, "phone numbers": 10, "street addresses": 10, "profile links": 21}


def path_problem(path: str, size: int | None) -> str | None:
    """Why a path may not be committed, from its name and size alone."""
    name = PurePosixPath(path).name
    if ENV_FILE.search(path) and not ENV_TEMPLATE.search(name):
        return "secrets file (.env); keep it local and commit a .env.example instead"
    if DATABASE.search(name):
        return "database file; commit a script or a small synthetic fixture instead"
    parts = [part.lower() for part in PurePosixPath(path).parts[:-1]]
    if EXPORT_DIRS.intersection(parts) and not SOURCE_EXT.search(name):
        return "file in an export or dump folder; real exports stay out of git"
    if size is not None and size > LARGE_BYTES and DATA_EXT.search(name):
        if DATA_DIRS.intersection(parts):
            return (
                "data file over 100 KB in a test, fixture or data folder; "
                "trim it or make it synthetic"
            )
    return None


def personal_data(text: str) -> list[str]:
    """Personal-data shapes in one file's text, one reason per kind."""
    found: list[str] = []
    emails = {m.group(0).lower() for m in EMAIL.finditer(text)}
    counts = {
        "emails": len({e for e in emails if not EXAMPLE_EMAIL.search(e)}),
        "phone numbers": len({m.group(0) for m in PHONE.finditer(text)}),
        "street addresses": len({m.group(0) for m in STREET.finditer(text)}),
        "profile links": len({m.group(0).lower() for m in PROFILE.finditer(text)}),
    }
    for kind, count in counts.items():
        if count >= THRESHOLDS[kind]:
            found.append(f"{count} {kind}")
    if SSN.search(text):
        found.append("an SSN-shaped number")
    dobs = len(DOB.findall(text))
    if dobs >= 2:
        found.append(f"{dobs} dates of birth")
    return found


class Allowlist:
    """``.pii-allow`` globs plus folders whose README says ``synthetic: true``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.globs: list[str] = []
        allow = root / ".pii-allow"
        if allow.is_file():
            for line in allow.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    self.globs.append(line.rstrip("/"))
        self._synthetic: dict[str, bool] = {}

    def _synthetic_dir(self, directory: PurePosixPath) -> bool:
        key = str(directory)
        if key not in self._synthetic:
            marked = False
            for name in ("README.md", "README", "README.txt"):
                readme = self.root / key / name
                if readme.is_file():
                    text = readme.read_text(encoding="utf-8", errors="replace")
                    if re.search(r"synthetic:\s*true", text, re.IGNORECASE):
                        marked = True
                        break
            self._synthetic[key] = marked
        return self._synthetic[key]

    def allows(self, path: str) -> bool:
        for pattern in self.globs:
            if fnmatch.fnmatch(path, pattern) or path.startswith(pattern + "/"):
                return True
        return self._synthetic_dir(PurePosixPath(path).parent)


def _read(file: Path) -> tuple[str | None, int | None]:
    try:
        size = file.stat().st_size
    except OSError:
        return None, None
    if size > MAX_SCAN_BYTES:
        return None, size
    try:
        data = file.read_bytes()
    except OSError:
        return None, size
    if b"\x00" in data[:8192]:
        return None, size
    return data.decode("utf-8", errors="replace"), size


def scan_paths(root: Path, paths: Sequence[str]) -> list[str]:
    """Personal-data problems in the files at ``paths`` as they are on disk now."""
    allow = Allowlist(root)
    problems: list[str] = []
    for path in sorted(set(paths)):
        if not _scannable(path) or allow.allows(path):
            continue
        text, size = _read(root / path)
        if size is None:
            continue  # deleted or renamed later in the range
        why = path_problem(path, size)
        if why:
            problems.append(f"{path}: {why}")
        elif text is not None:
            problems.extend(f"{path}: looks like personal data: {w}" for w in personal_data(text))
    return problems


# ---------------------------------------------------------------- git


def _git(args: Sequence[str], cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "git {} failed".format(" ".join(args)))
    return result.stdout


def _lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line]


def _added(diff: str) -> str:
    return "\n".join(
        line[1:]
        for line in diff.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


def _scannable(path: str) -> bool:
    return PurePosixPath(path).name not in SELF_NAMES and not SKIP.search(path)


def scan_commit(sha: str, cwd: Path | None = None) -> tuple[list[str], list[str]]:
    """AI-credit problems in one commit, and the paths it adds or changes."""
    short = sha[:7]
    problems = scan_text(f"commit {short} message", _git(["log", "-1", "--format=%B", sha], cwd))
    identity = _git(["log", "-1", "--format=%an <%ae>%n%cn <%ce>", sha], cwd)
    if AI_NAME.search(identity):
        problems.append(f"commit {short} author/committer: AI identity")
    files = _lines(
        _git(
            ["diff-tree", "--no-commit-id", "--name-only", "--diff-filter=ACMR", "-r", "--root"]
            + ["-m", "--first-parent", sha],
            cwd,
        )
    )
    for path in files:
        if _scannable(path):
            diff = _git(
                ["show", "--format=", "--no-color", "-U0", "-m", "--first-parent", sha, "--", path],
                cwd,
            )
            problems.extend(scan_text(f"commit {short} {path}", _added(diff)))
    return problems, files


def scan_range(spec: str, cwd: Path | None = None) -> list[str]:
    problems: list[str] = []
    touched: set[str] = set()
    for sha in _lines(_git(["rev-list", "--no-merges", *spec.split()], cwd)):
        found, files = scan_commit(sha, cwd)
        problems.extend(found)
        touched.update(files)
    root = Path(_git(["rev-parse", "--show-toplevel"], cwd).strip())
    problems.extend(scan_paths(root, sorted(touched)))
    return problems


# ---------------------------------------------------------------- CLI

USAGE = "usage: check-content.py range <a..b> | msg <file> | text\n"


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        sys.stderr.write(USAGE)
        return 2
    mode, rest = argv[0], argv[1:]
    try:
        if mode == "range":
            problems = scan_range(rest[0] if rest else "HEAD^!")
        elif mode == "msg" and rest:
            text = Path(rest[0]).read_text(encoding="utf-8")
            body = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
            problems = scan_text("commit message", body)
        elif mode == "text":
            problems = scan_text("text", sys.stdin.read())
        else:
            sys.stderr.write(USAGE)
            return 2
    except (RuntimeError, OSError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    if problems:
        sys.stderr.write(
            "Content policy: {} problem(s). Commits credit the owner only and carry no personal "
            "data.\n  {}\nIf a data file is synthetic, list it in .pii-allow or put a README "
            "with `synthetic: true` next to it.\n".format(len(problems), "\n  ".join(problems))
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
