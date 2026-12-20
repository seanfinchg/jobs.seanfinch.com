from __future__ import annotations

import json
import re
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import TypedDict, cast

from jobfinder import classify, db, defense, featured
from jobfinder.config import read_config_file, required_str

# The React app lives in ../frontend (a sibling of this package's repo,
# backend/) and reads this at runtime via fetch("data.json").
DASHBOARD_PUBLIC_DIR = Path("..") / "frontend" / "public"

# Allowlist, not a denylist -- anything not named here never leaves the
# private DB. In particular: no answers, no resume, no application status,
# no notes, no internal profile/reasons fields. content_hash is exposed
# only as an opaque row id (a hash of company+title+location, not personal
# data) -- gives the frontend a stable React key and lets it look up every
# apply_url a job was seen at, not just the single best one.
PUBLIC_FIELDS = [
    "content_hash",
    "company",
    "title",
    "location",
    "best_apply_url",
    "first_seen",
    "posted_at",
    "salary_min",
    "salary_max",
    "level",
    "matched_fields",
    "matched_subfields",
    "grad_year",
]


# Per-field job files are served as /jobs/<slug>.json, so a slug must be safe in a
# URL path and a file name on every OS. Field file names are already like this.
SAFE_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class SubfieldMetadata(TypedDict):
    tag: str
    label: str


class FieldMetadata(TypedDict):
    slug: str
    label: str
    subfields: list[SubfieldMetadata]


def _load_fields_metadata(fields_dir: Path = classify.FIELDS_DIR) -> list[FieldMetadata]:
    """Per-field display metadata for the dashboard's role filter -- a
    field's slug, label, and its {tag, label} subfields, read straight off
    profiles/fields/*.yaml so a new field file needs no frontend edit to
    show up with a real label instead of its raw slug."""
    fields: list[FieldMetadata] = []
    for path in sorted(fields_dir.glob("*.yaml")):
        data = read_config_file(path)
        label = data.get("label")
        if not label:
            continue
        subfields: list[SubfieldMetadata] = [
            {"tag": required_str(sf, "tag"), "label": sf.get("label", required_str(sf, "tag"))}
            for sf in (data.get("subfields") or [])
        ]
        fields.append({"slug": path.stem, "label": label, "subfields": subfields})
    return fields


def export_data(
    conn: sqlite3.Connection,
    docs_dir: Path = DASHBOARD_PUBLIC_DIR,
    *,
    generated_at: str | None = None,
) -> Path:
    docs_dir.mkdir(parents=True, exist_ok=True)
    # last_seen DESC, not a relevance score -- the ranking-bonus system this
    # used to sort by is gone; most-recently-confirmed-open is the closest
    # sensible substitute (the frontend's own default sort is by posted
    # date, so this only matters as the pre-sort order data.json ships in).
    rows = conn.execute(
        f"SELECT {', '.join(PUBLIC_FIELDS)} FROM jobs "
        "WHERE status NOT IN ('closed', 'skipped') ORDER BY last_seen DESC"
    ).fetchall()

    data: list[dict[str, object]] = []
    for row in rows:
        # Read from the row (typed Any by sqlite3), not the copy being reshaped.
        entry: dict[str, object] = dict(row)
        content_hash: str = row["content_hash"]
        del entry["content_hash"]
        entry["id"] = content_hash
        entry["apply_urls"] = db.sighting_urls(conn, content_hash)
        entry["featured"] = featured.is_featured(row["company"])
        entry["defense"] = defense.is_defense_surveillance(row["company"])
        entry["matched_fields"] = json.loads(row["matched_fields"] or "[]")
        entry["matched_subfields"] = json.loads(row["matched_subfields"] or "[]")
        data.append(entry)

    out_path = docs_dir / "data.json"
    # Compact on purpose: indent=2 pads 10k postings out to ~8.3 MB, and the browser
    # parses every byte. Same JSON, same shape, ~16% smaller uncompressed (about 2.5%
    # smaller on the wire, since compression already removes most of the whitespace).
    out_path.write_text(json.dumps(data, separators=(",", ":")))
    _write_field_split(data, docs_dir)

    # Separate from data.json on purpose -- data.json's shape is a bare
    # array (the frontend fetches it straight into Job[]), so run metadata
    # goes in its own small file rather than changing that contract. This is
    # meant to be "when the last real scrape finished," not "whenever this
    # function happened to run" -- export_data() is also called from
    # docker-entrypoint.sh's deploy() to regenerate data.json/fields.json
    # from the already-persisted DB on a code-only redeploy (no new fetch),
    # which must NOT make the site's "jobs last updated" timestamp lie about
    # a scrape that didn't happen. Callers that just finished a real scrape
    # pass their own current-time string; callers regenerating from
    # already-scraped data pass the real last-scrape timestamp instead (see
    # docker-entrypoint.sh's deploy()). Defaults to now for plain ad hoc
    # `jobfinder dashboard` CLI usage, which has no other timestamp to use.
    meta_path = docs_dir / "meta.json"
    meta_path.write_text(
        json.dumps({"generated_at": generated_at or datetime.now(UTC).isoformat()})
    )

    # Also separate from data.json: per-field display metadata (label,
    # subfields) doesn't change per job row, so it belongs in its own file
    # rather than repeated on every entry in the array.
    fields_path = docs_dir / "fields.json"
    fields_path.write_text(json.dumps(_load_fields_metadata(), indent=2))

    return out_path


def _fields_of(entry: dict[str, object]) -> list[str]:
    return cast(list[str], entry["matched_fields"])


def field_counts(data: list[dict[str, object]]) -> dict[str, object]:
    """Job counts per distinct set of matched fields. The picker needs how many
    distinct jobs match any of several fields (a job can match more than one), and
    summing per-field counts would double-count; the combinations are few (tens), so
    the frontend can sum the ones that intersect its slug set exactly."""
    combos: dict[tuple[str, ...], int] = {}
    for entry in data:
        key = tuple(sorted(_fields_of(entry)))
        combos[key] = combos.get(key, 0) + 1
    return {
        "total": len(data),
        "combos": [{"fields": list(k), "count": n} for k, n in sorted(combos.items())],
    }


def _write_field_split(data: list[dict[str, object]], docs_dir: Path) -> None:
    """field-counts.json plus jobs/<slug>.json (the data.json rows matching one
    field), so the first screen loads a few KB instead of the whole data.json and a
    single-field pick loads only its own rows. data.json itself stays as it is: it is
    the public contract and the multi-field views still use it."""
    (docs_dir / "field-counts.json").write_text(
        json.dumps(field_counts(data), separators=(",", ":"))
    )
    jobs_dir = docs_dir / "jobs"
    # Start clean so a removed or renamed field never leaves a stale file deployed.
    shutil.rmtree(jobs_dir, ignore_errors=True)
    jobs_dir.mkdir()
    slugs = sorted({f for entry in data for f in _fields_of(entry)})
    for slug in slugs:
        if not SAFE_SLUG.match(slug):
            raise ValueError(f"field slug {slug!r} is not URL-safe; rename its YAML file")
        rows = [e for e in data if slug in _fields_of(e)]
        (jobs_dir / f"{slug}.json").write_text(json.dumps(rows, separators=(",", ":")))
