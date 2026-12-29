# CI policy: flaky tests

| | |
|---|---|
| Status | Accepted 2026-12-29. Items marked **(to implement)** need a workflow or config change that has not been made yet |
| Applies to | `.github/workflows/ci.yml`; the required checks on `main` |
| Owner | Repository owner (the pipeline owner) |

## Why this policy exists

A flaky test passes and fails on the same code. Each false red teaches people that red might mean nothing, and the habit that follows, "just re-run it", is how real failures get merged. A pipeline that people no longer believe is not a gate.

In this repository the cost is higher than it looks:

- The required checks on `main` are `lint and format`, `test (shard 1)` and `test (shard 2)`. Both test jobs are required.
- Both "shards" currently run **the whole suite** (`pytest -q --cov=src --cov-fail-under=70`); the matrix duplicates rather than splits. So every test runs twice per pipeline, and either copy failing blocks the merge. A test that fails independently one run in four blocks **1 − 0.75² ≈ 44%** of pipelines, not 25%.
- The tests run against real services: a Postgres 16 service container in each test job, and since Session 4 the integration tests start their own Postgres and Redis with Testcontainers. Real services make tests more truthful, but they add timing-dependent failure sources (container start-up, ports, image pulls).

## Definitions

- **Flaky test:** a test that has both passed and failed on the **same commit SHA** with no change to its code or dependencies.
- **Infrastructure failure:** the job failed before or outside the tests: runner lost, `pip install` or image pull failed (Docker Hub rate limits apply to Testcontainers pulls), the Postgres service never became healthy. These are not test flakes and are handled separately (below).

## 1. Detection: how flakiness is found and measured

1. **Every red-then-green re-run is a flake report.** If a failed required job is re-run on the same SHA and passes, whoever re-ran it opens (or comments on) a GitHub issue labelled `flaky-test` with both run URLs and the failing test name. *Justification:* at this repository's volume, 11 workflow runs in all of December, a statistical threshold over "the last 100 runs" would take months to trigger. A same-SHA pass and fail is direct proof, needing no statistics.
2. **Per-test results are kept.** Each test job writes `pytest --junitxml=junit.xml` and uploads it next to the existing `coverage-<shard>` artefact **(to implement)**. *Justification:* the job log says a job failed, while JUnit XML says which test, which is what ownership and the flake rate need.
3. **Flake rate**, per test = failures on SHAs where the same test also passed ÷ all runs of that test, over the **last 30 days**. Computed from the JUnit artefacts with `gh run list` / `gh run download`. *Justification:* 30 days covers several sessions' worth of runs here; shorter windows hold too few runs to mean anything.
4. **Infrastructure failures are counted separately** (by job, not by test) so that a Docker Hub outage is not blamed on a test, and a real flaky test is not excused as "infra".

## 2. What happens automatically

1. **No automatic retries in required jobs.** No `pytest-rerunfailures`, no retry loops around `pytest`. *Justification:* an automatic retry turns a 1-in-4 flaky test green almost every time, so the flake becomes invisible, and so does a real intermittent bug (a race, a missing `ORDER BY`, a connection leak) that would fail the same way in production.
2. **One manual re-run of a failed job is allowed**, and only with the flake report from section 1. A second failure on the same SHA is treated as a real failure. *Justification:* one re-run separates "unlucky" from "broken" cheaply; the report keeps the re-run from being silent.
3. **Infrastructure failures may be retried at step level** (for example a retry around `pip install` or an image pull) **(to implement if they recur)**. *Justification:* these failures say nothing about the code, and retrying them does not hide a product bug.
4. **Quarantine mechanism (to implement):**
   - register a `quarantine` marker in `pyproject.toml` under `[tool.pytest.ini_options] markers`;
   - required test jobs run `pytest -m "not quarantine" ...`;
   - a separate, **non-required** job `quarantine` runs `pytest -m quarantine` with `continue-on-error: true` on every pipeline, so the test keeps running and producing data while it cannot block merges.

   *Justification:* removing a test from the gate without deleting it keeps the signal flowing. Skipping it (`@pytest.mark.skip`) would stop the data, and the test would be forgotten.
5. **Coverage gate:** quarantined tests do not count towards `--cov-fail-under=70`. If quarantining a test drops coverage below 70%, the gate fails and the test must be fixed rather than quarantined. *Justification:* quarantine must not quietly lower the bar.

## 3. Quarantine rules

- **When:** a test is quarantined after **two flake reports within 30 days**, or **one** if it blocked a merge that was otherwise ready. *Justification:* one report may be a one-off; two in a month is a pattern. But a flake that is actively blocking work costs more than the temporary loss of one test.
- **Never quarantined:** tests that encode a safety or design rule, for example `test_healthz_does_not_touch_the_database` (liveness must not depend on the database; Session 5 showed what happens otherwise). If one of these flakes, merges wait until it is fixed. *Justification:* switching off the guard for a rule whose failure mode is an outage is worse than a blocked merge.
- **Cap: at most 2 tests in quarantine at once.** The suite had 12 tests at Session 4; quarantining more than 2 would take a sixth of it out of the gate. A third candidate means stopping feature work to fix flakes. *Justification:* without a cap, quarantine becomes a graveyard and the gate erodes.

## 4. Ownership

- **Owner of the fix:** the author of the test (from the pull request that added it), or, if they have left, whoever last changed the code it covers. While the repository has one author, that is the repository owner.
- The `flaky-test` issue is assigned to the owner when the test is quarantined, and links the failing runs.
- **The pipeline owner** (repository owner) owns infrastructure failures and the quarantine job.

*Justification:* "the team" owning a flake means no one does. The author knows what the test meant to check, which is most of the diagnosis.

## 5. Expiry: when quarantine ends

- **Quarantine expires after 14 days.** By then the test is either fixed and returned to the required jobs, or deleted and replaced with a deterministic test of the same behaviour, recorded in the issue. *Justification:* two weeks is enough to reproduce and fix a timing problem, and short enough that the behaviour the test protects is not unguarded for a whole release.
- **Return criterion: 50 consecutive local passes** of the fixed test (for example `for i in $(seq 50); do pytest -q -p no:cacheprovider tests/<file>::<test> || break; done`) **and** 5 consecutive passes in the CI `quarantine` job. *Justification:* if the fix did nothing and the test still fails one run in four, 50 passes in a row has a probability of 0.75⁵⁰, about 1 in 1.8 million. Even a test that still failed one run in fifty would pass all 50 only about 36% of the time (0.98⁵⁰), so a remaining weaker flake is likely to show. The 5 CI runs check the CI environment, which timing bugs depend on.
- **No extensions** without a written reason in the issue, and at most one extension.

## 6. Common causes to check first

Wall-clock timing and `sleep`-based waits (use polling with a deadline instead); test order and shared state (tests here must delete what they create, as `tests/test_tasks.py` does); queries without `ORDER BY` (see the Session 1 conflict mistake); service readiness (rely on the health-checked service container or Testcontainers' wait strategy, not a fixed delay); network calls to the outside world.

## Related

- `docs/adr/0001-branching.md`: trunk-based development depends on CI that people trust.
- TC 2.1: really splitting the suite across the two shards would run each test once per pipeline, cutting the exposure described above from about 44% to 25% for a one-in-four flake.
