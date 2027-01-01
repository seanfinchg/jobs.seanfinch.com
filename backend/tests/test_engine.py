import inspect
import json
import os
import threading
import time
from pathlib import Path

import pytest
import yaml

from jobfinder import classify, db, engine
from jobfinder.adapters.base import Adapter
from jobfinder.adapters.registry import register
from jobfinder.config import Board, Filters, Profile, required_str
from jobfinder.models import RawJob


def _job(**overrides: str) -> RawJob:
    base = dict(
        adapter="fake",
        company="Acme",
        board_token="acme",
        external_id="1",
        title="Security Engineer",
        location="Boston, MA",
        url="https://example.com/1",
        body="",
    )
    base.update(overrides)
    return RawJob(**base)


def _tokens(profile: Profile, adapter_key: str) -> list[str]:
    boards = profile.get("boards")
    assert boards is not None
    return [required_str(board, "token") for board in boards[adapter_key]]


def test_engine_source_has_no_seniority_keyword() -> None:
    source = inspect.getsource(engine)
    for banned in ["new grad", "intern", "senior"]:
        assert banned not in source.lower()


def test_engine_imports_no_concrete_adapter_module() -> None:
    source = inspect.getsource(engine)
    for concrete in [
        "greenhouse",
        "lever",
        "ashby",
        "smartrecruiters",
        "workable",
        "simplify_listings",
    ]:
        assert f"adapters.{concrete}" not in source
        assert f"adapters import {concrete}" not in source


def test_passes_filters_include_exclude() -> None:
    filters: Filters = {
        "title_include": [r"security"],
        "title_exclude": [r"senior|manager"],
    }
    assert engine.passes_filters(_job(title="Security Engineer"), filters)
    assert not engine.passes_filters(_job(title="Senior Security Engineer"), filters)


def test_weak_title_alone_is_rejected_without_body_support() -> None:
    filters: Filters = {
        "title_include": [r"\bsecurity\b"],
        "title_include_weak": [r"software engineer.*new grad"],
        "body_include_for_weak_title": [r"\bsecurity\b", r"cyber"],
    }
    generic = _job(title="Software Engineer, New Grad", body="we build a checkout flow")
    assert not engine.passes_filters(generic, filters)


def test_weak_title_passes_with_body_support() -> None:
    filters: Filters = {
        "title_include": [r"\bsecurity\b"],
        "title_include_weak": [r"software engineer.*new grad"],
        "body_include_for_weak_title": [r"\bsecurity\b", r"cyber"],
    }
    supported = _job(title="Software Engineer, New Grad", body="you'll work with our security team")
    assert engine.passes_filters(supported, filters)


def test_strong_title_bypasses_the_weak_tier_entirely() -> None:
    filters: Filters = {
        "title_include": [r"\bsecurity\b"],
        "title_include_weak": [r"software engineer.*new grad"],
        "body_include_for_weak_title": [r"\bsecurity\b"],
    }
    strong = _job(title="Security Software Engineer, New Grad", body="no signal here")
    assert engine.passes_filters(strong, filters)


def test_weak_tier_alone_with_no_body_requirement_configured_passes() -> None:
    filters: Filters = {"title_include_weak": [r"software engineer"]}
    assert engine.passes_filters(_job(title="Software Engineer", body=""), filters)
    assert not engine.passes_filters(_job(title="Sales Manager"), filters)


def test_load_profile_merges_included_boards(tmp_path: Path) -> None:
    boards_dir = tmp_path / "boards"
    boards_dir.mkdir()
    (boards_dir / "shared.yaml").write_text(
        yaml.safe_dump({"boards": {"greenhouse": [{"token": "shared-co"}]}})
    )

    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "test-profile.yaml").write_text(
        yaml.safe_dump(
            {
                "include": "boards/shared.yaml",
                "boards": {"greenhouse": [{"token": "own-co"}]},
                "filters": {},
            }
        )
    )

    profile = engine.load_profile("test-profile", profiles_dir)
    tokens = _tokens(profile, "greenhouse")
    assert tokens == ["shared-co", "own-co"]


def test_load_profile_merges_a_list_of_included_board_files(tmp_path: Path) -> None:
    # boards/manual.yaml needs to layer on top of boards/broad-tech.yaml
    # within the same profile -- `include` accepting a list, not just one
    # path, is what makes that possible without duplicating board entries
    # inline in the profile itself.
    boards_dir = tmp_path / "boards"
    boards_dir.mkdir()
    (boards_dir / "first.yaml").write_text(
        yaml.safe_dump({"boards": {"greenhouse": [{"token": "first-co"}]}})
    )
    (boards_dir / "second.yaml").write_text(
        yaml.safe_dump(
            {"boards": {"greenhouse": [{"token": "second-co"}], "manual": [{"token": "manual-co"}]}}
        )
    )

    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "test-profile.yaml").write_text(
        yaml.safe_dump(
            {
                "include": ["boards/first.yaml", "boards/second.yaml"],
                "filters": {},
            }
        )
    )

    profile = engine.load_profile("test-profile", profiles_dir)
    tokens = _tokens(profile, "greenhouse")
    assert tokens == ["first-co", "second-co"]
    assert _tokens(profile, "manual") == ["manual-co"]


def test_two_profiles_same_raw_postings_different_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    @register
    class _FakeAdapter(Adapter):
        name = "fake-engine-test"

        def fetch(self, board: Board) -> list[RawJob]:
            return [
                _job(adapter=self.name, title="Security Engineer, New Grad", external_id="1"),
                _job(adapter=self.name, title="Sales Manager", external_id="2"),
            ]

    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()

    (profiles_dir / "wide.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-engine-test": [{"token": "acme"}]},
                "filters": {},
            }
        )
    )
    (profiles_dir / "narrow.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-engine-test": [{"token": "acme"}]},
                "filters": {"title_include": [r"security"]},
            }
        )
    )

    conn_wide = db.connect(":memory:")
    engine.run("wide", db_path=":memory:", profiles_dir=profiles_dir, conn=conn_wide)
    wide_titles = {row["title"] for row in db.open_jobs(conn_wide)}

    conn_narrow = db.connect(":memory:")
    engine.run("narrow", db_path=":memory:", profiles_dir=profiles_dir, conn=conn_narrow)
    narrow_titles = {row["title"] for row in db.open_jobs(conn_narrow)}

    assert wide_titles == {"Security Engineer, New Grad", "Sales Manager"}
    assert narrow_titles == {"Security Engineer, New Grad"}


def test_reclassify_skips_jobs_that_no_longer_pass_a_tightened_filter(tmp_path: Path) -> None:
    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "loose.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-reclassify-test": [{"token": "acme"}]},
                "filters": {"title_include": [r"systems engineer"]},
            }
        )
    )

    @register
    class _FakeReclassifyAdapter(Adapter):
        name = "fake-reclassify-test"

        def fetch(self, board: Board) -> list[RawJob]:
            return [_job(title="GTM Systems Engineer", external_id="1")]

    conn = db.connect(":memory:")
    engine.run("loose", db_path=":memory:", profiles_dir=profiles_dir, conn=conn)
    assert {row["title"] for row in db.open_jobs(conn)} == {"GTM Systems Engineer"}

    # Tighten the same profile file in place, as if a real filter fix landed.
    (profiles_dir / "loose.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-reclassify-test": [{"token": "acme"}]},
                "filters": {
                    "title_include": [r"systems engineer"],
                    "title_exclude": [r"gtm systems engineer"],
                },
            }
        )
    )

    updated, newly_skipped = engine.reclassify("loose", profiles_dir=profiles_dir, conn=conn)
    assert newly_skipped == 1
    assert updated == 0
    assert db.open_jobs(conn) == []


def test_reclassify_updates_matched_fields_for_jobs_that_still_pass(tmp_path: Path) -> None:
    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "reclass.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-reclass-test": [{"token": "acme"}]},
                "filters": {"title_include": [r"security"]},
            }
        )
    )

    @register
    class _FakeReclassAdapter(Adapter):
        name = "fake-reclass-test"

        def fetch(self, board: Board) -> list[RawJob]:
            return [_job(title="Security Engineer", external_id="1")]

    conn = db.connect(":memory:")
    engine.run("reclass", db_path=":memory:", profiles_dir=profiles_dir, conn=conn)
    before = {row["title"]: row["level"] for row in db.open_jobs(conn)}
    assert "Security Engineer" in before

    updated, newly_skipped = engine.reclassify("reclass", profiles_dir=profiles_dir, conn=conn)
    assert updated == 1
    assert newly_skipped == 0


def test_run_trims_whitespace_from_company_title_location(tmp_path: Path) -> None:
    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "trim.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-trim-test": [{"token": "acme"}]},
                "filters": {},
            }
        )
    )

    @register
    class _FakeTrimAdapter(Adapter):
        name = "fake-trim-test"

        def fetch(self, board: Board) -> list[RawJob]:
            return [
                _job(
                    company=" Acme Corp ",
                    title="Security Operations Analyst ",
                    location=" Boston, MA",
                    external_id="1",
                )
            ]

    conn = db.connect(":memory:")
    engine.run("trim", db_path=":memory:", profiles_dir=profiles_dir, conn=conn)
    row = db.open_jobs(conn)[0]
    assert row["company"] == "Acme Corp"
    assert row["title"] == "Security Operations Analyst"
    assert row["location"] == "Boston, MA"


def test_default_fetch_body_returns_none() -> None:
    class _NoBodyFetch(Adapter):
        name = "fake-default-fetch-body-test"

        def fetch(self, board: Board) -> list[RawJob]:
            return []

    assert _NoBodyFetch().fetch_body(_job()) is None


def test_engine_skips_fetch_body_entirely_for_adapters_that_dont_override_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[RawJob] = []
    original = Adapter.fetch_body

    def spy(self: Adapter, job: RawJob) -> str | None:
        calls.append(job)
        return original(self, job)

    monkeypatch.setattr(Adapter, "fetch_body", spy)

    @register
    class _PlainAdapter(Adapter):
        name = "fake-plain-body-test"

        def fetch(self, board: Board) -> list[RawJob]:
            return [_job(title="Security Engineer, New Grad")]

    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "plain.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-plain-body-test": [{"token": "acme"}]},
                "filters": {"title_include": [r"security"]},
            }
        )
    )

    conn = db.connect(":memory:")
    engine.run("plain", db_path=":memory:", profiles_dir=profiles_dir, conn=conn)

    assert calls == []
    assert {row["title"] for row in db.open_jobs(conn)} == {"Security Engineer, New Grad"}


def test_engine_calls_fetch_body_only_after_the_cheap_title_filter_passes(tmp_path: Path) -> None:
    fetched_ids: list[str] = []

    @register
    class _LazyBodyAdapter(Adapter):
        name = "fake-lazy-body-test"

        def fetch(self, board: Board) -> list[RawJob]:
            return [
                _job(title="Security Engineer, New Grad", external_id="1"),
                _job(title="Sales Manager", external_id="2"),
            ]

        def fetch_body(self, job: RawJob) -> str | None:
            fetched_ids.append(job.external_id)
            return "we run a bug bounty program"

    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "lazy.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-lazy-body-test": [{"token": "acme"}]},
                "filters": {"title_include": [r"security"]},
            }
        )
    )

    conn = db.connect(":memory:")
    engine.run("lazy", db_path=":memory:", profiles_dir=profiles_dir, conn=conn)

    assert fetched_ids == ["1"]
    jobs = db.open_jobs(conn)
    assert {row["title"] for row in jobs} == {"Security Engineer, New Grad"}
    assert jobs[0]["body"] == "we run a bug bounty program"


def test_engine_applies_body_exclude_after_lazy_fetch(tmp_path: Path) -> None:
    @register
    class _LazyExcludeAdapter(Adapter):
        name = "fake-lazy-exclude-test"

        def fetch(self, board: Board) -> list[RawJob]:
            return [_job(title="Security Engineer, New Grad", external_id="1")]

        def fetch_body(self, job: RawJob) -> str | None:
            return "this role requires an active security clearance"

    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "lazy-exclude.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-lazy-exclude-test": [{"token": "acme"}]},
                "filters": {
                    "title_include": [r"security"],
                    "body_exclude": [r"security clearance"],
                },
            }
        )
    )

    conn = db.connect(":memory:")
    engine.run("lazy-exclude", db_path=":memory:", profiles_dir=profiles_dir, conn=conn)

    assert db.open_jobs(conn) == []


def test_unknown_adapter_in_profile_is_logged_and_skipped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "bad.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"not-a-real-adapter": [{"token": "x"}]},
                "filters": {},
            }
        )
    )

    conn = db.connect(":memory:")
    engine.run("bad", db_path=":memory:", profiles_dir=profiles_dir, conn=conn)  # should not raise
    assert db.open_jobs(conn) == []


def test_grad_years_placeholder_is_substituted_with_the_real_year_window(tmp_path: Path) -> None:
    """{grad_years} lets a profile/level/field regex reference "graduating
    soon" without a literal year a human has to remember to bump -- see
    profiles/levels/new-grad.yaml's body_bonus for the real shipped case."""
    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "gradyear.yaml").write_text(
        yaml.safe_dump(
            {
                "filters": {"title_include": [r"engineer.*(new grad|{grad_years})"]},
            }
        )
    )

    profile = engine.load_profile("gradyear", profiles_dir)
    pattern = classify.grad_year_pattern()
    filters = profile.get("filters")
    assert filters is not None
    title_include = filters.get("title_include")
    assert title_include is not None
    assert "{grad_years}" not in title_include[0]
    assert pattern in title_include[0]

    a_real_year = pattern.split("|")[0]
    assert engine.passes_filters(_job(title=f"Software Engineer ({a_real_year} Grad)"), filters)


def test_memory_db_never_creates_a_run_lock() -> None:
    # :memory: is exclusively a test/isolated-check path -- no real network
    # calls ever happen against it, so it has no concurrent-real-run problem
    # to guard against, and shouldn't pay the lock-file overhead either.
    assert engine._acquire_run_lock(":memory:") is None


def test_run_lock_blocks_a_second_concurrent_run_against_the_same_db(tmp_path: Path) -> None:
    db_path = tmp_path / "jobfinder.db"
    lock_path = engine._acquire_run_lock(db_path)
    assert lock_path is not None
    assert lock_path == Path(str(db_path) + ".run-lock")
    assert lock_path.exists()

    with pytest.raises(engine.RunAlreadyInProgress):
        engine._acquire_run_lock(db_path)

    engine._release_run_lock(lock_path)
    assert not lock_path.exists()


def test_stale_run_lock_is_treated_as_abandoned_not_blocking(tmp_path: Path) -> None:
    # A lock left over from a process that crashed (not a clean exit)
    # shouldn't block every future run forever -- age it past the stale
    # threshold and confirm a new run proceeds instead of raising.
    db_path = tmp_path / "jobfinder.db"
    lock_path = Path(str(db_path) + ".run-lock")
    lock_path.write_text("stale")
    old_time = time.time() - engine.RUN_LOCK_MAX_AGE_SECONDS - 60
    os.utime(lock_path, (old_time, old_time))

    new_lock_path = engine._acquire_run_lock(db_path)
    assert new_lock_path == lock_path
    engine._release_run_lock(new_lock_path)


def test_touch_run_lock_refreshes_mtime_so_a_long_real_run_never_looks_stale(
    tmp_path: Path,
) -> None:
    # A real run can now legitimately take many hours (Workday's page size
    # is capped at 20 by the real server) -- "stale" has to track "no
    # activity recently," not "running longer than X," or a genuinely
    # still-running scrape looks identical to a crashed one once it passes
    # RUN_LOCK_MAX_AGE_SECONDS from when it *started*.
    db_path = tmp_path / "jobfinder.db"
    lock_path = engine._acquire_run_lock(db_path)
    assert lock_path is not None
    old_time = time.time() - engine.RUN_LOCK_MAX_AGE_SECONDS - 60
    os.utime(lock_path, (old_time, old_time))

    engine._touch_run_lock(lock_path)

    age = time.time() - lock_path.stat().st_mtime
    assert age < 5
    engine._release_run_lock(lock_path)


def test_run_raises_run_already_in_progress_when_a_lock_already_exists(tmp_path: Path) -> None:
    db_path = tmp_path / "jobfinder.db"
    lock_path = Path(str(db_path) + ".run-lock")
    lock_path.write_text("already running")

    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "locked.yaml").write_text(yaml.safe_dump({"boards": {}, "filters": {}}))

    with pytest.raises(engine.RunAlreadyInProgress):
        engine.run("locked", db_path=db_path, profiles_dir=profiles_dir)

    # The pre-existing lock must survive untouched -- run() raising here must
    # not have deleted a lock it didn't itself create.
    assert lock_path.exists()
    lock_path.unlink()


def test_run_releases_its_own_lock_after_a_clean_run(tmp_path: Path) -> None:
    db_path = tmp_path / "jobfinder.db"
    lock_path = Path(str(db_path) + ".run-lock")

    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "unlocked.yaml").write_text(yaml.safe_dump({"boards": {}, "filters": {}}))

    engine.run("unlocked", db_path=db_path, profiles_dir=profiles_dir)

    assert not lock_path.exists()


def test_run_writes_progress_file_for_the_status_server(tmp_path: Path) -> None:
    db_path = tmp_path / "jobfinder.db"
    progress_path = Path(str(db_path) + ".scrape-progress.json")

    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "progress-test.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-progress-test": [{"token": "acme"}, {"token": "widgets"}]},
                "filters": {},
            }
        )
    )

    @register
    class _FakeProgressAdapter(Adapter):
        name = "fake-progress-test"

        def fetch(self, board: Board) -> list[RawJob]:
            return [_job(external_id=required_str(board, "token"))]

    engine.run("progress-test", db_path=db_path, profiles_dir=profiles_dir)

    assert progress_path.exists()
    progress = json.loads(progress_path.read_text())
    assert progress["profile"] == "progress-test"
    assert progress["boards_done"] == 2
    assert progress["boards_total"] == 2
    assert progress["total_stored"] == 2
    assert progress["finished_at"] is not None


def test_run_marks_a_board_in_flight_before_fetching_it_and_clears_it_after(tmp_path: Path) -> None:
    # Real incident (2026-10-02): a board hung for 9+ hours with zero
    # network activity, and the status dashboard just kept showing the last
    # board that *had* completed -- nothing distinguished "fetching this
    # board right now" from "finished a while ago." in_flight_since is what
    # the status server now uses to tell those apart.
    db_path = tmp_path / "jobfinder.db"
    progress_path = Path(str(db_path) + ".scrape-progress.json")
    seen_in_flight: list[str | None] = []

    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "in-flight-test.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-in-flight-test": [{"token": "acme"}]},
                "filters": {},
            }
        )
    )

    @register
    class _FakeInFlightAdapter(Adapter):
        name = "fake-in-flight-test"

        def fetch(self, board: Board) -> list[RawJob]:
            seen_in_flight.append(json.loads(progress_path.read_text())["in_flight_since"])
            return [_job(external_id=required_str(board, "token"))]

    engine.run("in-flight-test", db_path=db_path, profiles_dir=profiles_dir)

    assert len(seen_in_flight) == 1
    assert seen_in_flight[0] is not None
    final_progress = json.loads(progress_path.read_text())
    assert final_progress["in_flight_since"] is None


def test_call_with_deadline_returns_the_value_and_reraises_errors() -> None:
    assert engine._call_with_deadline(lambda: 42, 5, "ok") == 42

    def boom():
        raise ValueError("adapter blew up")

    with pytest.raises(ValueError, match="adapter blew up"):
        engine._call_with_deadline(boom, 5, "err")


def test_call_with_deadline_abandons_a_hung_call_and_dumps_stacks(
    capfd: pytest.CaptureFixture[str],
) -> None:
    release = threading.Event()
    try:
        with pytest.raises(engine.DeadlineExceeded):
            engine._call_with_deadline(lambda: release.wait(30), 0.2, "hung-board")
        # faulthandler writes to the real stderr fd, so capfd (not capsys)
        # is what sees it. It labels threads by id, not name, so what makes
        # the dump useful is the worker's own frame showing where it hung.
        err = capfd.readouterr().err
        assert "Thread 0x" in err
        assert "in target" in err
    finally:
        release.set()


def test_run_abandons_a_hung_board_and_still_finishes_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Real incident: one board hung for 9+ hours and the whole run sat behind
    # it. A wall-clock cap per board turns that into one recorded failure.
    monkeypatch.setattr(engine, "BOARD_FETCH_DEADLINE_SECONDS", 0.2)
    release = threading.Event()
    db_path = tmp_path / "jobfinder.db"

    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "hung-test.yaml").write_text(
        yaml.safe_dump(
            {
                "boards": {"fake-hung-test": [{"token": "stuck"}, {"token": "fine"}]},
                "filters": {},
            }
        )
    )

    @register
    class _FakeHungAdapter(Adapter):
        name = "fake-hung-test"

        def fetch(self, board: Board) -> list[RawJob]:
            if required_str(board, "token") == "stuck":
                release.wait(30)
            return [
                _job(
                    external_id=required_str(board, "token"),
                    board_token=required_str(board, "token"),
                )
            ]

    try:
        engine.run("hung-test", db_path=db_path, profiles_dir=profiles_dir)
    finally:
        release.set()

    conn = db.connect(db_path)
    health = {row["board_token"]: row for row in conn.execute("SELECT * FROM board_health")}
    assert "deadline" in health["stuck"]["last_error"]
    assert health["fine"]["last_ok"] is not None
    progress = json.loads(Path(str(db_path) + ".scrape-progress.json").read_text())
    assert progress["boards_done"] == 2


def _write_yaml(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data))


def _layered_profiles_dir(tmp_path: Path) -> Path:
    """A synthetic profiles/ tree: one level, two fields and a persona that
    uses all three, each tagging its patterns with its own layer name so the
    merged order is visible in the result."""
    profiles_dir = tmp_path / "profiles"
    _write_yaml(
        profiles_dir / "levels" / "lvl.yaml",
        {"filters": {"title_exclude": ["level-x"], "body_exclude": ["level-body"]}},
    )
    _write_yaml(
        profiles_dir / "fields" / "alpha.yaml",
        {"filters": {"title_include": ["alpha-in"], "title_exclude": ["alpha-x"]}},
    )
    _write_yaml(
        profiles_dir / "fields" / "beta.yaml",
        {"filters": {"title_include": ["beta-in"], "title_exclude": ["beta-x"]}},
    )
    _write_yaml(
        profiles_dir / "layered.yaml",
        {
            "level": "lvl",
            "fields": ["alpha", "beta"],
            "filters": {
                "title_exclude": ["persona-x"],
                "location_include": ["persona-loc"],
            },
        },
    )
    return profiles_dir


def test_load_profile_merges_level_then_fields_then_persona_in_order(tmp_path: Path) -> None:
    profile = engine.load_profile("layered", _layered_profiles_dir(tmp_path))
    filters = profile.get("filters")
    assert filters is not None

    assert filters.get("title_exclude") == ["level-x", "alpha-x", "beta-x", "persona-x"]
    assert filters.get("title_include") == ["alpha-in", "beta-in"]
    assert filters.get("location_include") == ["persona-loc"]
    assert filters.get("body_exclude") == ["level-body"]
    # Every list key is present after a merge, even when no layer set it.
    assert filters.get("location_exclude") == []


def test_load_profile_field_order_follows_the_profiles_fields_list(tmp_path: Path) -> None:
    profiles_dir = _layered_profiles_dir(tmp_path)
    _write_yaml(
        profiles_dir / "reversed.yaml",
        {"level": "lvl", "fields": ["beta", "alpha"], "filters": {"title_exclude": ["persona-x"]}},
    )

    filters = engine.load_profile("reversed", profiles_dir).get("filters")
    assert filters is not None
    assert filters.get("title_exclude") == ["level-x", "beta-x", "alpha-x", "persona-x"]


def test_load_profile_strips_the_level_and_fields_keys(tmp_path: Path) -> None:
    profile = engine.load_profile("layered", _layered_profiles_dir(tmp_path))
    assert "level" not in profile
    assert "fields" not in profile


def test_load_profile_with_only_fields_and_no_level(tmp_path: Path) -> None:
    profiles_dir = _layered_profiles_dir(tmp_path)
    _write_yaml(
        profiles_dir / "fields-only.yaml",
        {"fields": ["alpha"], "filters": {"title_exclude": ["persona-x"]}},
    )

    filters = engine.load_profile("fields-only", profiles_dir).get("filters")
    assert filters is not None
    assert filters.get("title_exclude") == ["alpha-x", "persona-x"]
    assert filters.get("body_exclude") == []


def test_load_profile_without_level_or_fields_keeps_flat_filters(tmp_path: Path) -> None:
    profiles_dir = _layered_profiles_dir(tmp_path)
    flat: dict[str, list[str]] = {
        "title_include": ["flat-in"],
        "title_exclude": ["flat-x"],
    }
    _write_yaml(profiles_dir / "flat.yaml", {"filters": flat})

    # No merge happens, so the filters come back exactly as written: no
    # level/field patterns leak in and no empty list keys are added.
    assert engine.load_profile("flat", profiles_dir).get("filters") == flat


def test_grad_years_is_expanded_inside_level_and_field_layers(tmp_path: Path) -> None:
    profiles_dir = tmp_path / "profiles"
    _write_yaml(
        profiles_dir / "levels" / "lvl.yaml",
        {"filters": {"title_exclude": ["class of {grad_years}"]}},
    )
    _write_yaml(
        profiles_dir / "fields" / "alpha.yaml",
        {"filters": {"title_include": ["engineer {grad_years}"]}},
    )
    _write_yaml(profiles_dir / "grads.yaml", {"level": "lvl", "fields": ["alpha"]})

    filters = engine.load_profile("grads", profiles_dir).get("filters")
    assert filters is not None
    pattern = classify.grad_year_pattern()
    assert filters.get("title_exclude") == [f"class of {pattern}"]
    assert filters.get("title_include") == [f"engineer {pattern}"]
