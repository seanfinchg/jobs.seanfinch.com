# Good first tasks

Concrete, approachable work. Earlier tasks for layer merging, the featured and defense lists, and migration upgrades are done. "Safe first PR" means it touches no pipeline logic and is hard to break. Comment on or open an issue before starting so two people do not take the same one. Read [getting-started.md](getting-started.md) first.

| # | Task | Safe first PR |
| --- | --- | --- |
| 1 | Add companies to the board lists | Yes |
| 2 | Add a workday adapter fetch test | Yes |
| 3 | Add a new discipline (field YAML) | After one smaller PR |
| 4 | Documentation polish | Yes |
| 5 | Fix a misclassified title | After one smaller PR |
| 6 | Add an ATS adapter | No, discuss first |

## 1. Add companies to the board lists

Files: `backend/boards/*.yaml` (for example `broad-tech.yaml`), helper `backend/scripts/discover_tokens.py`.

Steps: run `python scripts/discover_tokens.py "Company Name"` from `backend/`. It checks slug variants against each ATS's live endpoint and prints a YAML fragment. Paste the fragment under the right adapter in the board file, keeping the existing `{company: X, token: y}` style. Run `python -m jobfinder profile show broad-cs` to confirm the file still loads.

Done when: each added token returned postings from the live endpoint (say so in the PR, with the job count the script printed), nothing is duplicated, and the suite passes. Do not run a full scrape to test it; use a one-board scratch profile.

## 2. Add a workday adapter fetch test

Files: `backend/jobfinder/adapters/workday.py`, `backend/tests/test_workday.py`, new `backend/tests/fixtures/workday_sample.json`.

Only the URL helpers are tested today. Record one real response page from a Workday board (a single `POST` to the jobs endpoint described in the module), trim it to a few postings, and test `WorkdayAdapter.fetch` with the shared session monkeypatched, following the pattern in [testing.md](testing.md). Cover pagination stopping, the posted-date parsing (`_parse_posted_on`), and a board with no postings.

Done when: new tests pass offline, and the fixture holds no personal data.

## 3. Add a new discipline

Files: `backend/profiles/fields/<name>.yaml`, [adding-a-field.md](adding-a-field.md), `backend/tests/test_profile_broad_cs.py` for the pattern.

Add a field file with `label`, `filters.title_include` and `title_exclude`, and optional `subfields`. Add the field to a profile's `fields:` list only if the owner agrees. Use `python -m jobfinder profile show broad-cs` and the real titles from the live `data.json` to check for false positives, and add the titles that motivated your regexes to a test. Remember to single-quote regexes in YAML.

Done when: the new field appears in `fields.json` after `jobfinder dashboard`, tests cover at least three titles that should match and three that should not, and the suite passes.

## 4. Documentation polish

Files: anything under `docs/`, `README.md`, the `*.md` files at the root.

Follow each guide from a clean clone and fix whatever does not work, is unclear, or has gone stale. Include the exact command and output that differed in the PR.

Done when: links resolve and commands in your diff were run.

## 5. Fix a misclassified title

Files: `backend/jobfinder/classify.py` or a `backend/profiles/fields/*.yaml`, with a test in `backend/tests/test_classify.py` or a `test_profile_*.py`.

Find a real title in the live `data.json` that has the wrong level or field. Fix the pattern, add that exact title to a test, then run `python -m jobfinder reclassify --profile <name>` against a local database to see the effect. Classifier changes need a real-endpoint check; see [testing.md](testing.md).

Done when: the title classifies correctly, existing classification tests still pass, and the PR lists other titles you checked for regressions.

## 6. Add an ATS adapter

Files: new `backend/jobfinder/adapters/<name>.py`, [adding-an-adapter.md](adding-an-adapter.md).

Open an issue first with a link to the ATS's public, unauthenticated postings endpoint. An adapter needs a recorded-fixture test, a registry entry, and a run against the real API. It must respect the polite-client delays.

Done when: the checklist at the end of the adapter guide is complete.
