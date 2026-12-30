# Test infrastructure — journal

**ID:** TST-002 · **Systems:** TST (+ RUN) · **Type:** feature · **Status:** TST-002 done (.2 with named gaps); TST-003 to TST-007 done (TST-005.2's real PASS at G1); TST-008 to TST-014 done (M3 approved, 2026-11-10; TST-013 and TST-014 human-side) · **Milestone:** m1 (TST-003 to TST-007: m2; TST-008 to TST-014: m3) ·
**Issues:** #19 (PR #31), #20 (PR #28), #21 (PR #29), #22 (PR #41); M2: #53 (TST-003.1), #54 (TST-004.1), #55 (TST-005.1), #58 (TST-005.2), #68 (TST-006.1), #78 (TST-007.1); M3: #96 (TST-008.1), #95 (TST-008.2), #103 (TST-008.3) · **Branch:** `office/pixel-0e36` (.1), `office/sprocket-debd` (.2), `office/nibble-f70d` (.3), `office/nibble-7c73` (.4)

<!--
Rules: CLAUDE.md §1 (DOC-001). Public repo: never write image file names, captions,
references or host paths here. Use hashes.
-->

---

## TST-002 — Requirement (DESIGN.md M1 and CLAUDE.md §3, 2026-10-06)

- **Objective:** Give M1 the shared test infrastructure CLAUDE.md §3 promises, and turn `scripts/gate_1.py` from a stub into the M1 gate.
- **Details:**
  - **Db fixture:** one migrated test database per session (`alembic upgrade head` on `db-test`), with each test in a transaction that is rolled back.
  - **Tier audit:** `tests/devtools/test_tier_audit.py` fails if a `unit` test opens a db connection, loads a model or calls Ollama, and names the `tests/conftest.py` line to add.
  - **Read-only source:** a test asserts that `app` mounts the source read-only (R-FOP-8).
  - **Gate 1:** "Re-running on the same folder skips 100% of files, with no new ledger rows."
- **Constraint:**
  - Never skip to green. Missing prerequisites fail with a message naming them.
  - The gate reports aggregates and hashes only, never file names.
  - Tests never read `source_root` or `results_root`.
- **Implements:** CLAUDE.md §3 (tiers, tier audit, shared setup), R-FOP-8, DESIGN.md §11 M1 gate.

## TST-002 — Confirmed reading

- `tests/conftest.py` assigns tiers by path, and its docstring already promises "The tier audit (M1, TST)". A `tests/devtools/` module is `unit` by default.
- `tests/db/test_db_reachable.py` connects with `DB_DSN` and runs no migrations. The fixture needs DB-001.1's Alembic set-up.
- `scripts/gate_1.py` is a stub that exits 1 (RUN-002.4).
  - `make gate-1` runs it in the `test` container. That container has the repo and `fixtures/` but no `/source` mount (RUN-001.D6), and `db-test` (tmpfs, empty on every start).
  - `fixtures/images/` is the git-ignored set of real fixtures (DOC-003.5), and the gate tier may read it.
- **R-FOP-8:** the test parses `docker-compose.yml` instead of touching the mount, because tests may not read `source_root`.
- **TST-002.D1** — **The implementing worker writes its own task's tests** (confirmed by the human, 2026-10-06, option 1 as recommended). The rule change is DOC-004.D1, merged in PR #24: CLAUDE.md, DESIGN.md §12 and the desk briefs.
  - Each worker writes its tests in the same commit as the code, under `tests/<tier>/<package>/`.
  - QA owns the shared infrastructure (conftest, fixtures, tier audit, gate scripts, recordings) and reviews test quality. So TST-002's four tasks stay QA's: they are shared infrastructure and the gate.
  - The rejected option, QA writing every acceptance test first, would double the issues and serialise every task.
- **TST-002.D2** — **Gate 1 runs on `fixtures/images/`** (confirmed by the human, 2026-10-06). It ingests the folder twice against a fresh `db-test`, in the `test` container.
  - It measures run 2: the share of files skipped as known (target 100%), and new ledger rows (target 0).
  - The real source folder isn't mounted in the `test` profile, and `fixtures/images/` holds the same real images.

## TST-002 — Plan

1. **TST-002.1:** add a session-scoped `migrated_db` fixture and a function-scoped `db` fixture (connection plus outer transaction, rolled back) to `tests/conftest.py`, or a `tests/db/conftest.py`. Add a test that a write in one test is invisible in the next.
2. **TST-002.2:** the tier audit, by static scan plus import inspection of `unit` modules: no `psycopg`, `sqlalchemy.create_engine`, `transformers` model loads or `httpx` to Ollama. It names the conftest line to add.
3. **TST-002.3:** load `docker-compose.yml` with PyYAML and assert that `app`'s `/source` mount is `read_only: true`, and that no non-`purge` file remounts it.
4. **TST-002.4:** `gate_1.py`. Migrate a fresh database, run `classifier dry-run` (or `graph.run`) on `fixtures/images/` twice, and assert run 2 has 100% skipped-known and 0 new rows. Print aggregates only.

## TST-002 — Tasks

- [x] TST-002.1 — Db-tier fixture: one migrated database per session, a rolled-back transaction per test · #19 · acceptance: `tests/db/test_db_fixture.py`
  - [x] TST-002.1.1 — `tests/db/db_support.py` (the `DB_DSN` check) and `tests/db/conftest.py` (`db_dsn`, `migrated_db`, `db`) · b9947fb
  - [x] TST-002.1.2 — `tests/db/test_db_fixture.py`: head, rollback in one test, ordered pair, missing-DSN message · fcaceef
  - [x] TST-002.1.3 — PR #30's migration test and `test_db_reachable.py` take the shared `DB_DSN` check · 9516686
  - [x] TST-002.1.4 — Results · f49fd16
- [x] TST-002.2 — Tier audit for `unit` tests · #20 · acceptance: `tests/devtools/test_tier_audit.py`
  - [x] TST-002.2.1 — The audit and its tests, in one module (the scanner lives in the test file: `--import-mode=importlib` rules out a sibling helper import) · `0ffb5a3`
  - [x] TST-002.2.2 — Point the `tests/conftest.py` docstring at the audit · `e112d07`
  - [x] TST-002.2.3 — Record the results and the named gaps · `9ef33e4`
  - [x] TST-002.2.4 — Fix the audit after review round 1: drop the `DB_DSN` check, alias and from-import HTTP calls, dynamic imports, async fixtures, the fake-transport fix text · `f6731b7`
  - [x] TST-002.2.5 — Journal the round-1 fixes · `cb6e735`
  - [x] (human-side sync, RUN-002.D16) `main` merged into the branch, journal conflict resolved · `9e3f058`
- [x] TST-002.3 — `app` mounts the source read-only (R-FOP-8) · #21 · acceptance: `tests/unit/runtime/test_source_mount_readonly.py`
  - [x] TST-002.3.1 — `app`'s `/source` mount in `docker-compose.yml` is read-only (long and short forms) · e7747f9
  - [x] TST-002.3.2 — no other service mounts `/source` writably; the egress file doesn't touch it · 83054ce
  - [x] TST-002.3.3 — the purge file is the only read-write remount, for `app` only, with its DANGER header · 5d97934
  - [x] TST-002.3.4 — Results, self-rating and the local regression check · 401f437
  - [x] TST-002.3.5 — hardening from the round-1 review: short-form target read from the right; `read_only` true only for a real `True` or `"true"` · 4a8097d
- [x] TST-002.4 — `scripts/gate_1.py`: re-run skips 100%, with 0 new ledger rows · #22 · acceptance: `scripts/gate_1.py`
  - [x] TST-002.4.1 — `scripts/gate_1.py`: prerequisites (`DB_DSN`, `fixtures/images/`), fresh migrated schema, two dry runs, the verdict on run 2 and an aggregates-only report · 1601434
  - [x] TST-002.4.2 — `tests/unit/gate/` (verdict logic, no counts printed, named prerequisites) and `tests/integration/test_gate_1_script.py` (end to end on synthetic images) · 6e6227f
  - [x] TST-002.4.3 — Results, and the first push once RUN-009 (PR #40) is on main · 557e1f0
  - [x] TST-002.4.4 — PR #41 round 1: run 1 must have ingested an image (no vacuous pass), an error prints only its type, `check_roots` after validation · da68bcc

## TST-002 — Results

### TST-002.1 (worker: qa)

- **Status:** DONE (commits b9947fb, fcaceef, 9516686, f49fd16).
- **Triage:** medium. Db-tier test infrastructure only, no production code. Solo.
- **Design:**
  - `tests/db/db_support.py` holds `require_db_dsn()`; `tests/db/conftest.py` holds `db_dsn` (session), `migrated_db` (session) and `db` (function). It is imported as `tests.db.db_support` because the repo runs pytest in `importlib` mode, which does not put `tests/db/` on `sys.path`.
  - **`migrated_db` migrates its own schema, not `public`.** I first migrated `public`, as planned. With `search_path = <schema>, public`, PR #30's migration test then saw `public.alembic_version` (and the enum) and skipped its upgrade, so 2 tests failed whenever they ran after the fixture. They only passed in the default order by luck of alphabetical order (`ledger/` before `test_db_fixture.py`). The fix: the fixture creates the `vector` extension in `public` first, migrates a `session_<uuid>` schema through `options=-c search_path=...` in the yielded DSN, and drops it at session end. `public` keeps only the extension.
  - **The ordered pair:** `test_pair_2_does_not_see_it` asserts that `test_pair_1_writes_a_row` recorded its hash in a module-level holder before it checks the row is gone, so it fails alone. **Also proven inside one test:** `test_rollback_inside_one_test` writes, sees the row, rolls back, and a second connection sees no row.
  - Plain `rollback()`, no savepoints. A test that must commit isolates itself in its own schema, as #30 does. **A `commit()` on the `db` connection persists its rows in the session schema until session end**, when the schema is dropped: the rollback undoes only what was never committed.
- **Tests:**
  - `make test`: 201 passed (db: 12, including 5 new; unit: 189). `make lint`: clean.
  - **Coexistence with PR #30's migration test, in the same session:** `pytest tests/db/test_db_fixture.py tests/db/ledger tests/db/test_db_reachable.py` (fixture first) passed 12/12. `test_db_reachable.py` first, then the fixture, then the ledger tests, passed 12/12. The full `make test` (ledger first) passed 201/201.
  - `-k pair_2` alone fails with the message naming the pair's first test. That is intended.
  - A pre-existing polluted `db-test` (left by my own first, wrong attempt) made later runs fail until `docker compose down`. That was not a code problem. The tmpfs database does not outlive its container.
- **Self-rating:** 9/10, proud: yes. Gaps: (1) the missing-DSN test exercises `require_db_dsn`, not the `db_dsn` fixture itself, because a session fixture can't be re-run inside a test; they share the one function. (2) `db` has no savepoint support, which nothing needs yet. (3) No random-order plugin; three orders were checked by hand.
- **Review:** PR #31, merged as `6cb1279`, closing #19. Round 1: Reviewer APPROVE (full, 5 minor) and Privacy auditor PASS at `f49fd16`. The lead held the merge for minors 1–3 (a single-head check instead of a hardcoded `0001`, the `commit()` docstring, the journal hashes), fixed in `ba2a24b`. Round 2, scoped: APPROVE and PASS at `ba2a24b`. The verdict comments are on the PR.
- **Deferred:** `db` has no savepoint support for tests that need to roll back part of their work. Nothing needs it yet.

### TST-002.2 (worker: qa)

- **Status:** DONE_WITH_CONCERNS (the named gaps below)
- **Triage:** medium; unit tier plus lint; solo.
- **Tests:** `tests/devtools/test_tier_audit.py`: 36 pass (25 before round 1). Round 1 found the `DB_DSN` check red on `main`'s config tests, so it is gone: setting the variable opens no connection. The merged-tree run is done: after the human-side merge of `main` (`9e3f058`), the pre-push gate passed, and round 3's static scan found **0 violations** across all 13 unit-tier modules on `main`, including PR #38's two new ones (lead, at close-out). `make lint` is clean.
- **Self-rating:** 8/10, proud: yes. The 2 points are the named gaps below; the acceptance test and the lead's two additions are met.
- **Review:** PR #28, merged as `d0e59eb`, closing #20.
  - Round 1, at `9ef33e4`: Reviewer REQUEST_CHANGES. The blocker was the `DB_DSN` check going red on `main`, caused by the lead's own instruction. There were 2 majors (aliased HTTP calls and dynamic imports missed) and 3 minors. Privacy auditor PASS.
  - Round 2, scoped, at `cb6e735`: APPROVE, with one condition: merge `main` before landing.
  - Round 3, scoped to the merge `9e3f058`: APPROVE and PASS.
  - The verdict comments are on the PR.
- **Deferred / named gaps:**
  - The scan is static and per module. A unit test that reaches the db or a model through a `classifier.*` helper is caught only if the helper's dotted name is in `INDIRECT_DB` / `INDIRECT_MODEL`. Both lists start empty, because no helper that needs the db or a model exists yet. A task that adds one registers it there.
  - Not detected: `httpx.Client(...)` built with a real transport (module-level calls, aliases and `from httpx import post` are flagged, so a fake `MockTransport` stays legal), a db reached through an autouse fixture in a `conftest.py`, and dynamic imports whose argument is not a string constant.
  - The scanner lives in the test file, because `--import-mode=importlib` rules out importing a sibling helper.

### TST-002.3 (worker: qa)

- **Status:** DONE. Commits e7747f9 (3.1), 83054ce (3.2), the 3.3 commit and the 3.4 commit; the PR body carries the final hashes.
- **Triage:** small. One new unit test file that parses compose YAML with PyYAML; no dependency, no behavior change. Solo.
- **Tests:** `tests/unit/runtime/test_source_mount_readonly.py`: 7 tests, all pass. `make test`: 189 passed. `make lint` clean. Regression check (local, not committed): setting `read_only: false` on app's `/source` in `docker-compose.yml` fails 2 tests (`test_app_mounts_source_read_only`, `test_no_other_compose_file_mounts_source_writable`); reverted. The test globs `docker-compose*.yml` at the repo root only and never reads `source_root` or the mount.
- **Self-rating:** 9/10, proud: yes. Gap: it checks the compose files as written, not the merged result of `docker compose config` (which would need env and the Docker CLI, and would break the unit tier). The purge override is covered by its own tests instead.
- **Review:** PR #29, merged as `a5eb4e5`, closing #21. Round 1: Reviewer APPROVE (full, 4 minor) and Privacy auditor PASS at `401f437`. The lead held the merge for minors 1–2 (a drive-letter host path in the short form; a quoted `read_only: "false"`), both ways a writable mount could slip through. They were fixed in TST-002.3.5. Round 2, scoped: APPROVE with no findings, and PASS, at `4a8097d`. The verdict comments are on the PR.
- **Deferred:** a check on the merged compose config, if the lead wants one; it would belong to a non-unit tier.

### TST-002.4 (worker: qa)

- **Status:** DONE.
- **Triage:** medium; solo; unit and integration tiers plus the gate itself as the acceptance test.
- **Tests:** 13 new (10 `unit` in `tests/unit/gate/`, 3 `integration`), all green in the test container; ruff clean. `make gate-1` against the real fixtures: skipped on re-run 100.0%, new ledger rows 0, PASS, exit 0 (percentages only, DOC-005.D1). Without the fixtures it fails naming `fixtures/images/`.
- **Self-rating:** 9/10, proud: yes. Gap: it calls `run()` (the entry point `classifier dry-run` uses) rather than the CLI, so the CLI wiring is covered by CLI-002.1's own tests, not by the gate; and the private schema comes from `schema_support.py` until TST-003.
- **Review:** PR #41, merged as `537c72c`, closing #22. Round 1 at `557e1f0`: Reviewer REQUEST_CHANGES (1 major: a fixtures folder of only non-images could pass vacuously; 3 minor: an unwrapped traceback, `check_roots` not called, a missing hash), Privacy auditor PASS. Round 2, scoped, at `da68bcc`: APPROVE and PASS. The verdict comments are on the PR.
  - **Lead's G1 run** (main checkout, `537c72c`, `make gate-1`, real fixtures via the read-only mount): skipped on re-run **100.0%**, new ledger rows **0**, **PASS**, exit 0.
- **Deferred:** none.

---

## TST-003 — Requirement (lead, from PR #35's review, 2026-10-06)

- **Objective:** Make the private-schema helper for integration tests shared test infrastructure.
- **Details:**
  - `tests/integration/schema_support.py` (PR #35) creates a uuid-named schema, migrates it with Alembic, points a DSN at it through `search_path`, and drops it with `cascade`.
  - It lives next to PIPE-001.1's test because the lead kept it out of a conftest, and DOC-004.D1 gives shared infrastructure to QA. CLI-002.1 needs the same helper, and later integration tests will too.
  - Move it into QA-owned shared infrastructure: a module-scoped fixture in `tests/integration/conftest.py`, or a documented helper module. Move the existing tests onto it, unchanged in behaviour.
- **Constraint:**
  - It must coexist with the db tier's session schema (TST-002.1) and with PR #30's per-test migration schema.
  - Never truncate a shared schema.
  - Never skip: a missing `DB_DSN` fails with the TST-002.1 message.
- **Implements:** CLAUDE.md §3 (shared expensive setup), DOC-004.D1.

## TST-003 — Confirmed reading

- Not in the approved M1 plan. **Proposed for M2** at M2 G0 (lead, 2026-10-07): SAN-001.4 and CLI-003.1 add integration tests that need the same helper, so it goes first. **Confirmed into M2 by the human, 2026-10-07.**

## TST-003 — Tasks

- [x] TST-003.1 — A shared private-schema fixture for integration tests; the existing tests moved onto it · #53 · acceptance: `tests/integration/test_dry_run_graph.py` (unchanged behaviour) · PR #63 → `cf77ff3`
  - [x] TST-003.1.1 — `tests/integration/conftest.py`: module-scoped `schema_dsn`, opt-in `empty_ledger`; `schema_support.py` documented as the shared helper · `8393773`
  - [x] TST-003.1.2 — `test_dry_run_graph.py` and `test_dry_run_cli.py` take `schema_dsn` and opt in to `empty_ledger`; their local fixtures removed, test bodies untouched · `0a6a3f3`
  - [x] TST-003.1.3 — `tests/integration/test_schema_fixture.py`: private schema at the single head, `empty_ledger` ordered pair, own schema per call, dropped on exit · `5a5d881`
  - [x] TST-003.1.4 — Results

## TST-003 — Results

### TST-003.1 (worker: qa)

- **Status:** DONE.
- **What landed:** `tests/integration/conftest.py` gives every integration module a module-scoped `schema_dsn` (its own uuid-named schema at Alembic head, dropped with `cascade` at module teardown) and an opt-in `empty_ledger` that truncates `files` in that private schema only. Neither is autouse, so `test_gate_1_script.py` pays for no migration. `schema_support.py` stays as the importable helper, because `scripts/gate_1.py` calls `migrated_schema` outside pytest. The two dry-run modules opt in with `pytestmark = pytest.mark.usefixtures("empty_ledger")`; their test bodies are untouched.
- **Coexistence:** the db tier's `session_*` schema (TST-002.1) and PR #30's per-test schema are never touched: each fixture works in its own `module_*` schema, and `test_schema_fixture.py` asserts `files` resolves there.
- **Tests (`make test`, unit + db + integration):** before 442 passed; after 446 passed (+4, `test_schema_fixture.py`). Integration per module before and after: `test_dry_run_cli.py` 10, `test_dry_run_graph.py` 8 (the acceptance test, unchanged), `test_gate_1_script.py` 3. Mutation check: without `empty_ledger` on the pair's second test, the module fails (1 failed, 3 passed). `make lint` clean.
- **Self-rating:** 9/10, proud: yes. Gap: the db tier's `migrated_db` (tests/db/conftest.py) still repeats the schema-plus-upgrade steps of `migrated_schema`; folding it onto the shared helper touches the db tier's fixture, so it is left as a possible follow-up, as the lead directed on #53.
- **Review:** PR #63, merged as `cf77ff3`, closing #53. Reviewer APPROVE (full, 3 minor: the ordered pair is guarded, the lead's ticks, the branch behind `main` with no overlap) and Privacy auditor PASS, at `714c70d`. The verdict comment is on the PR. `empty_ledger` later became `truncate files cascade` in TST-006.1 (#68), when `sanitize_log` arrived.
- **Deferred:** the `migrated_db` duplication above. It is not allocated: a low-value refactor, left for a quiet moment.

---

## TST-004 — Requirement (lead, from PR #40's review, 2026-10-07)

- **Objective:** Make the tier audit enforce CLAUDE.md §3's fixtures rule: only the `gate` and `gpu` tiers read the real fixtures.
- **Details:**
  - RUN-009 (PR #40) mounts the main checkout's `fixtures/images/` read-only into every `test` container, whatever the tier.
  - Nothing stops a `unit`, `db` or `integration` module from opening it. Extend `tests/devtools/test_tier_audit.py` so a module outside `gate` and `gpu` that references `fixtures/images` (a string constant or a path join) fails, naming the module and the line.
  - Self-tests use synthetic modules only.
- **Constraint:** The audit never opens the fixtures. Synthetic images under `tmp_path` stay legal. QA owns it (DOC-004.D1).
- **Implements:** CLAUDE.md §3 (images), RUN-009, TST-002.2.

## TST-004 — Confirmed reading

- Not in M1's plan. **Proposed for M2** at M2 G0 (lead, 2026-10-07): gate 2 is the first M2 code to read the real fixtures, so the audit should guard the other tiers before it lands. **Confirmed into M2 by the human, 2026-10-07.**
- **TST-004.D1** — **A pinned exemption registry for modules that name the real fixtures without reading them** (QA, chosen by the lead on #54, 2026-10-07). Two `unit` modules name the path legitimately: `tests/unit/gate/test_gate_1_verdict.py` matches gate 1's error text, and `tests/unit/runtime/test_fixtures_mount.py` (RUN-009) asserts the compose mount and `make init`'s output and builds a tmp sandbox repo. `NAMES_FIXTURES_WITHOUT_READING` in the audit lists each such module with a one-line reason, pinned to the exact source text of every reference it may make, once per occurrence. A new reference in a listed module still fails, and so does a pin or an entry the tree no longer has. It is central and reviewed by QA; there is still no per-line escape hatch. Rejected: exempting whole modules (a later read would get through), and rewriting the two tests to dodge the literal (evasion).
- **Scope** (lead, on #54): `fixtures/labels.csv` is covered too, by the same scanner and registry, because the labels are as private as the images. The committed `fixtures/labels.example.csv` stays legal. Only `test_fixtures_mount.py` names the labels file (five references), so no follow-up is needed.

## TST-004 — Tasks

- [x] TST-004.1 — The tier audit flags references to the real fixtures outside `gate` and `gpu` · #54 · acceptance: `tests/devtools/test_tier_audit.py` · PR #67 → `01d550e`
  - [x] TST-004.1.1 — `scan_fixture_refs`: string constants (f-string parts included) and path joins naming `fixtures/images` or `fixtures/labels.csv`, with the exact source text; synthetic self-tests · `0716374`
  - [x] TST-004.1.2 — `audit()` applies it to every module outside `gate` and `gpu`, conftests and helpers included; the pinned `NAMES_FIXTURES_WITHOUT_READING` registry (TST-004.D1); audit-level tests on a synthetic tree · `a6c0859`
  - [x] TST-004.1.3 — Results
  - [x] TST-004.1.4 — A pin covers one occurrence even when an identical reference repeats on the same line (found in the self-rating: the scanner deduplicated them); regression test · `fefdc13`

## TST-004 — Results

### TST-004.1 (worker: qa)

- **Status:** DONE.
- **What landed:** `tests/devtools/test_tier_audit.py` gains `scan_fixture_refs`, a static (`ast`) scan for `fixtures/images` and `fixtures/labels.csv`. It catches string constants (f-string parts, bytes and implicit literal concatenation included; case-insensitive; either slash; whole path segments only, so `labels.example.csv` stays legal) and path joins (`/` chains, `Path(...)`, `os.path.join`, `.joinpath`). Docstrings are prose and don't count. `audit()` applies it to every module whose tier isn't `gate` or `gpu`, `conftest.py`, `__init__.py` and helper modules included. Each message names the module, line, tier and fix: synthetic data under `tmp_path` first, then the move to `tests/gpu/`. The unit-only db, model, Ollama and HTTP checks are unchanged; the real-tree test is renamed `test_every_test_module_stays_in_its_tier`.
- **TST-004.D1 registry:** two modules, ten pinned references (see Confirmed reading). A new or repeated reference in a pinned module fails, and so does a stale pin or entry.
- **Tests:** the module went from 36 to 69 tests (+33: 16 flagged forms, 10 clean forms and 1 source-text check for the scanner, 5 audit tests on synthetic `tmp_path` trees, 1 `fix_for` test). `make test` (unit + db + integration): 546 → 579 passed, 2 deselected. `make lint` clean. The audit never opens a fixture.
  - **Mutation checks on the real tree:** two references injected into an integration module are both reported; dropping one pin from the registry reports that line; with the old same-line dedup, the TST-004.1.4 regression case reports 0 instead of 1.
- **Self-rating:**
  - Pass 1: 8/10, proud: no. Gap: identical references on one line were merged, so a pin counted once covered two (against D1's "once per occurrence"). Fixed in TST-004.1.4.
  - Pass 2: 9/10, proud: yes. Gap: a static scan can't see a path built from variables, by runtime concatenation, or from an env var or config (named in the docstring). Pins are exact source text, so reformatting a pinned line makes the entry stale; it fails loudly and QA re-pins it.
- **Review:** PR #67, merged as `01d550e`, closing #54. Reviewer APPROVE (full, 2 minor: re-pinning after a reformat is accepted, the lead's ticks) and Privacy auditor PASS, at `edd2d62`. The verdict comment is on the PR.
- **Deferred:** none.

---

## TST-005 — Requirement (DESIGN.md M2, 2026-10-07)

- **Objective:** Replay recorded LLM responses outside the `gpu` tier, and measure gate 2.
- **Details:**
  - **Replay (TST-005.1):** an `httpx` transport that serves recorded Ollama responses from `tests/recordings/`, keyed by the request, plugged into MOD-001.1's transport seam through a shared fixture. Outside `gpu`, a missing recording fails, naming its key and the test. It never falls through to live Ollama. In the `gpu` tier, record mode writes new recordings.
  - **Gate 2 (TST-005.2):** `scripts/gate_2.py` measures §11's criterion:
    - **names:** 50 seeded names, deterministic (pinned seed), sanitized by the real `sanitize` path; 0 seeded values may survive;
    - **metadata:** synthetic images with seeded EXIF, XMP, IPTC and GPS tags, plus the sanitized copies of the real fixtures; every output's tags must be inside the keep list and the file-structure tags.
  - It prints percentages, counts of the synthetic seeds, and PASS or FAIL. Never a name, a value or a count about the real fixtures (DOC-005.D1).
- **Constraint:** Recordings are made from synthetic strings only (SAN-001.D10). The gate never prints or records the human's `sanitize.yaml` values. Never skip: a missing prerequisite (Ollama, the model, `sanitize.yaml`) fails with a message naming it.
- **Implements:** CLAUDE.md §3 (determinism, recordings), DESIGN.md §11 M2 gate, R-SAN-2, R-SAN-3, R-SAN-4.

## TST-005 — Confirmed reading

- `scripts/gate_2.py` is a stub that exits 1 (RUN-002.4). `make gate-2` already runs it in the `test` container, which reaches `ollama` and mounts the real fixtures read-only (RUN-009).
- `tests/recordings/` is empty and QA-owned.
- **TST-005.D1** — **The worker whose task makes a recording commits it** (confirmed by the human, 2026-10-07, as recommended; rule change DOC-007.D5, PR #60). Recordings go under `tests/recordings/<package>/`, made from synthetic strings only. QA owns the recording format and the replay fixture (TST-005.1), as DOC-004.D1 split the tests. So MOD-001.2 commits the entity recordings, and no extra QA recording task is needed.
- **TST-005.D2** — **Gate 2's seeded names come from three sources** (confirmed by the human, 2026-10-07, as recommended). The gate builds 50 names with a pinned seed from:
  1. the `literal` values in the local, git-ignored `sanitize.yaml`, read inside the `test` container and never printed, recorded or committed, so the gate measures the human's real rules;
  2. synthetic emails and phone numbers;
  3. a committed list of fictional person, organisation and place names, for the entity rule.

  The residual check is a case-insensitive search for each seeded value in the sanitized name, with SAN-001.D1's separators. The gate prints PASS or FAIL and the residual share as a percentage only (DOC-005.D1); TST-005.D4 sets how it draws.
- **TST-005.D3** — **Recording format** (lead, 2026-10-07): one JSON file per request under `tests/recordings/<package>/`, named by the SHA-256 of the canonical request (model, prompt, schema, options). It stores the request and the response, so a reviewer can read both.
- **TST-005.D4** — **Gate 2 reveals nothing about the local rules** (lead, 2026-10-07, from PR #61's privacy audit).
  - The share of names per source is fixed in the gate's code, never derived from the size of the local `literal` pool. Literal values are drawn **with replacement**, so the drawn set looks the same whatever the pool holds.
  - Output is PASS or FAIL and percentages only. Never a count, a pool size, a per-source split, or a "fewer than N" message.
  - Every error is value-free: a failing literal is reported by its rule id and a hash at most, and no traceback may echo a value. An empty or missing `literal` rule fails with a message naming `sanitize.yaml` and the rule id.
- **TST-005.D5** — **The canonical recording key** (lead, 2026-10-07, on #51 and #55; refines D3). The key is the SHA-256, in UTF-8, of `json.dumps({model, prompt, format, options, think?, raw?}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`. `think` and `raw` are present only when the `/api/generate` body carries them, because both change the answer. `raw` was added with MOD-001.D5. `keep_alive` and `stream` are excluded. Files are `tests/recordings/<package>/<key>.json`, holding `{"request": …, "response": …}`. TST-005.1 implements it, and its lint checks every committed recording.
- **TST-005.D6** — **Where gate 2's two halves run** (lead, 2026-10-07, on #58). The names half calls `sanitize_name` on string paths, so no file is ever named with the human's values. The metadata half runs ingest and the sanitize node end to end, in a temporary results tree that is removed afterwards.
- **TST-005.D7** — **A node `error` fails gate 2** (lead, 2026-10-07, on #58). Any gate input, synthetic or real, that the node sets to `error` fails the gate. Otherwise "only the allow-list" would pass by dropping files, and a real file that trips SAN-001.2's structure allow-list would stay hidden.
- **TST-005.D8** — **Shares and the per-word check** (lead, 2026-10-07, on #58). 20 literal, 10 email/phone and 20 fictional entity seeds, fixed in code. For **person** seeds only, each first or last name word of 3+ letters is also searched. Orgs and places are checked as the full value, so common words a template may contain (`Bay`, `Club`) cause no false failures. The structure-tag check imports a public predicate from `classifier/sanitize/exif.py`, which #56 exposes, never a private one.
- **TST-005.D9** — **One review push with the integration acceptance** (lead, 2026-10-07, on #58). The first real `make gate-2` failed only on the names half. That is configuration, not code: a configuration gap; the committed example is fixed in #82 (SAN-002.1). So review isn't blocked on the human's local file: TST-005.2 is pushed once with `acceptance=tests/integration/test_gate_2_script.py`, and `scripts/gate_2.py` goes back right after. The gate is neither changed nor skipped, and it must PASS at G1, after the human's local change. D2, D4 and D8 are unchanged.

## TST-005 — Tasks

- [x] TST-005.1 — The Ollama replay transport and fixture · #55 · acceptance: `tests/devtools/test_recordings.py` · PR #71 → `4835b93`
  - [x] TST-005.1.1 — `tests/recordings/replay.py`: the TST-005.D5 key, `ReplayTransport`, `RecordingTransport`, `RecordingError(BaseException)`; unit tests · `db5fc45`
  - [x] TST-005.1.2 — The shared `ollama_transport` fixture and `--record-ollama` (gpu tier only) in `tests/conftest.py`; `pytester` tests · `b2639e6`
  - [x] TST-005.1.3 — A lint test over every committed recording; the "how to record" README · `e2994d6`
  - [x] TST-005.1.4 — Results · `354324f`
  - [x] TST-005.1.5 — PR #71 privacy audit: stray file and folder names are reported by a short SHA-256 of their path, a bad package by a fixed message; record mode forwards only to `OllamaClient`'s allowed hosts (`check_host`, imported) · `91d62a0`
  - [x] TST-005.1.6 — PR #71 privacy audit, round 2: `lint_recordings` reports a non-regular file by its `describe()` label, and `load_recording` turns an `OSError` into a labelled, unchained `RecordingError` · `3442ea8`
  - [x] TST-005.1.7 — PR #71 privacy audit, round 3: every filesystem call in `replay.py` (the lint's walk and stat, replay's stat and load, record mode's stat, `mkdir` and write) turns an `OSError` into an unchained `RecordingError` with a label or a fixed message · `693f18a`
  - [x] TST-005.1.8 — PR #71 privacy audit, round 4: record mode encodes the recording to UTF-8 bytes before opening the file; a lone surrogate in Ollama's reply gives a fixed, unchained `RecordingError` and writes nothing · `456c5b7`
- [x] TST-005.2 — Gate 2 · #58 · acceptance: `scripts/gate_2.py` · PR #84 → `361ac3f`; G1 PASS on `main`, 2026-10-08
  - [x] TST-005.2.1 — The seed draw (fixed shares, one random stream per purpose, literals with replacement), the gate's own residual matcher and the names judge; `tests/unit/gate/test_gate_2_names.py` · `507212a`
  - [x] TST-005.2.2 — The synthetic seeded images (7 formats, ICC, Adobe APP14) and the metadata judge, plus the marker-bytes check; `tests/unit/gate/test_gate_2_metadata.py`. The judge takes the structure predicate as an argument. The test against #56's public `is_structure_tag` comes with TST-005.2.5. · `bdcc1ef`
  - [x] TST-005.2.3 — `measure()`/`main()` and the prerequisite checks; `tests/integration/test_gate_2_script.py`; replaces the RUN-002.4 stub. The ingest and sanitize nodes are picked by name, as TST-007.1 pins gate 1. · `1632b49`
  - [x] TST-005.2.4 — `make gate-2` on the box once #56 lands; Results. First run (2026-10-08, main `b020c31`): FAIL on the names half only. The reason class is reported on #58; the lead decides. G1 run (the lead, `main` `361ac3f`, after the configuration fix): **PASS** (names 0.0% residual; metadata ok on the synthetic set and the real fixtures).
  - [x] TST-005.2.5 — After #56: the node reads the gate's own rules file (`sanitizer.rules_file`); tests against the public `is_structure_tag`/`is_allowed`, and a metadata PASS through the real sanitize node; the repo goes on `sys.path` at import (the first `make gate-2` died with `ModuleNotFoundError`), with a regression test · `12b2038`
  - [x] TST-005.2.6 — PR #84 privacy audit, round 1: the real-fixtures metadata line prints a verdict only (a share would reveal a small set's size), with tests. The journal and the PR body drop the per-source split and the description of the human's local rules. · `2bcf6bd`
  - [x] TST-005.2.7 — PR #84 privacy audit, round 2 (text only): the recorded run block shows the real-fixtures line in its verdict-only form, the synthetic set is named where 100.0% is quoted, and the worked numbers leave `judge_metadata`'s docstring. · e04c356

## TST-005 — Results

### TST-005.1 (worker: qa)

- **Status:** DONE.
- **What landed:**
  - **`tests/recordings/replay.py`:**
    - `recording_key()` implements TST-005.D5 exactly: `model`, `prompt`, `format` and `options`, plus `think` and `raw` only when sent; `keep_alive` and `stream` excluded.
    - `ReplayTransport` serves only `POST /api/generate` and never opens a socket.
    - `RecordingTransport` (record mode) forwards to an upstream the caller builds. It writes `{"request", "response"}` without Ollama's `context`. It keeps an existing file with the same answer and refuses a different one.
    - `lint_recordings()` checks the committed tree.
    - `RecordingError` derives from `BaseException`, so neither `OllamaClient`'s `httpx` handling nor a fail-closed `except Exception` can swallow a miss. Every error names only the package, the 64-hex key and the test id, and is raised unchained.
  - **`tests/conftest.py`:**
    - `ollama_transport(package)` always replays outside `gpu`. In `gpu` it gives the real transport, or record mode with `pytest -m gpu --record-ollama`.
    - The option is a usage error when the selection, after `-m`, holds a non-gpu test.
    - A miss the code under test swallowed fails the test at teardown, once.
  - **`tests/recordings/README.md`:** usage, format and the record command. No Makefile or compose change (the lead, on #55).
- **Tests:** `tests/devtools/test_recordings.py` has 52 unit tests:
  - the key, replay and record mode through a real `OllamaClient` on synthetic `tmp_path` recordings;
  - four `pytester` runs of the real conftest in a synthetic tree;
  - the lint on the real tree and on a synthetic tree with five planted problems.

  A planted secret prompt is asserted absent from every error and from the inner pytest output. Totals: devtools 121 passed (69 audit + 52); `make test` 726 → 729 passed, 2 deselected (the 726 includes .1.1 and .1.2); `make lint` clean.
- **Mutation checks:** each mutation fails the module:
  - `RecordingError(Exception)`: 1 failed;
  - no teardown net: 1 failed;
  - teardown net without the call-failed guard (a miss reported twice): 1 failed;
  - `raw` dropped from the key: 1 failed;
  - errors chained: 9 failed.
- **Live check (gpu box, throwaway script, not committed):** record mode against the real `ollama` service (`models.text_llm`, a synthetic one-word prompt, temperature 0, seed 7) wrote one file into a temp folder. `lint_recordings` passed on it, and replay returned the identical answer. The real reply's top-level fields match what the format expects (`response` is a string).
- **Self-rating:** 9/10, proud: yes. Gaps:
  - The fixture's `gpu and` guard on record mode survives its mutation. The collection check refuses `--record-ollama` on any non-gpu selection first, so the guard is defence in depth that the CLI can't reach.
  - The MOD-001.2 recordings weren't pushed when this landed, so they haven't been run through the lint yet. It checks them on merge (the lead's rule on #55: if they fail it, that's theirs to fix).
  - A thinking model's reply keeps its `thinking` text in the recording. That's bulky but readable, and MOD-001.D5's raw mode avoids it.
- **Review:** round 1 (`354324f`): Reviewer APPROVE; Privacy auditor FAIL, low severity. Fixed in TST-005.1.5:
  - `describe()` shows only a valid `<package>/<64-hex key>.json` as it is. Any other file or folder name is reported by a 12-hex SHA-256 of its path relative to the lint root, so one stray file has one label in every message. `package_dir()` refuses a bad package with a fixed message, and an unsupported method is no longer echoed.
  - `RecordingTransport` checks each request's host with `classifier.models.ollama.check_host` before forwarding, and a refusal names no host.
  - Tests: the planted secret now sits in a stray file name, a nested folder name, an unkeyed name in a package and a bad package folder, and no lint, load or package message carries it. Seven host cases were added (four refused before any forward, three allowed). The module went from 52 to 61 tests. Mutations: dropping the host check fails 4, and echoing names in `describe()` fails 2.
- **Review, round 2** (`91d62a0`): Reviewer APPROVE; Privacy auditor FAIL, low severity, on one remaining path: `read_bytes()` raised an uncaught `OSError` whose text carries the full path (a folder named `*.json`, an unreadable file). Fixed in TST-005.1.6:
  - `lint_recordings` reports anything that isn't a regular file (a folder, a broken link) as `<label> is not a regular file`.
  - `load_recording` catches `OSError` and raises `<label> cannot be read as a file`, unchained.
  - Tests: a folder named `<secret>.json`, in the lint and loaded directly, and an unreadable file in the lint, in `load_recording` and through replay. The test container runs as root, so the unreadable case is a monkeypatched `PermissionError`. The secret appears in no problem or exception. The module went from 61 to 64 tests. Mutations: dropping the `OSError` catch fails 2, and dropping the regular-file check fails 1.
- **Review, round 3** (`3442ea8`): Reviewer APPROVE; Privacy auditor FAIL, low severity: `is_file()` in the lint can still raise an `OSError` (e.g. access denied on a stat), and the lead asked to close the class in one go. Fixed in TST-005.1.7:
  - `_is_file()` wraps every stat: `<label> cannot be read as a file`, unchained.
  - The lint's `rglob` walk is in a `try`. A failure gives one fixed problem, `the recordings tree cannot be walked; no recording was checked`.
  - Record mode's `mkdir` and `write_text` give `recording <package>/<key>.json cannot be written`, unchained.
  - `read_bytes` was already wrapped (TST-005.1.6). Every filesystem call in `replay.py` is now inside one of these.
  - Tests patch `Path.is_file` (in the lint on a stray `<secret>.json`, in replay and in record mode), `Path.mkdir`, `Path.write_text` and `Path.rglob` to raise a `PermissionError` carrying the full path. They assert that neither the secret nor the temp path appears and that no error is chained. The module went from 64 to 70 tests. Mutations: unwrapping the stat fails 3, the walk fails 1, and the write fails 2.
- **Review, round 4** (`693f18a`): Privacy auditor FAIL, low severity, one last case: `write_text` raised a `UnicodeEncodeError` (a `ValueError`, not an `OSError`) quoting the character when Ollama's reply held a lone surrogate. Fixed in TST-005.1.8:
  - The text is encoded to bytes before `mkdir` and the write, and `write_bytes` replaces `write_text`, so nothing is left half-written.
  - The encode failure gives `Ollama's reply for <package>/<key>.json is not valid UTF-8 text`, unchained. The `OSError` wrap stays.
  - Tests: a reply whose JSON decodes to a lone surrogate beside the planted secret. Neither appears in the error, nothing is written (not even the folder), and the record-mode filesystem test now patches `write_bytes`. The module went from 70 to 71 tests. Mutation: unwrapping the encode fails 1.
- **Review, round 5** (`456c5b7`): Reviewer APPROVE and Privacy auditor PASS. Merged as `4835b93` (PR #71), closing #55. The verdict comments for every round are on the PR.
- **Deferred:** none.

### TST-005.2 (worker: qa)

- **Status:** DONE_WITH_CONCERNS.
  - **Concern (medium; config, not code):** the real gate fails on the names half. That is a configuration gap, not code; the committed example is fixed in #82 (TST-005.D9). Resolved at G1. Follow-ups: the human's local `sanitize.yaml`, #82 (SAN-002.1) for the example file, and the lead's G1 re-run of `make gate-2` on `main`.
- **Tests:**
  - `tests/unit/gate/test_gate_2_names.py`: 32 tests; `tests/unit/gate/test_gate_2_metadata.py`: 28 (23 before TST-005.2.6); `tests/integration/test_gate_2_script.py`: 20. Synthetic data only: a planted-secret rules file, a fake detector over `entity_synthetic.yaml`, and seeded images.
  - The names half runs through the real `load_rules` and `sanitize_name`. The metadata half runs through SAN-001.2's real strip and through ingest plus #56's node, which gives 100.0% sanitized and clean on the synthetic set. The judge agrees with `exif.is_allowed` on every tag of the seeded set.
  - Privacy: every prerequisite fails through `main`, naming it, and the planted secret appears in no output, error or traceback. An unexpected error prints its type only.
  - Regression: `python scripts/gate_2.py` died with `ModuleNotFoundError`. The test loads the script in `python -I` from outside the repo, and it fails without the fix.
  - `make test` (default tiers): 1103 passed, 24 deselected; ruff clean.
- **`make gate-2`** (2026-10-08, on main `b020c31` plus this branch):

  ```
  names: residual seeded values 8.0% (required 0.0%): FAIL
  metadata, synthetic: 100.0% sanitized, 100.0% of outputs clean (required 100.0% and 100.0%): ok
  metadata, synthetic: seeded values in results files: ok
  metadata, real fixtures: every input sanitized and clean (required): ok
  gate 2 FAIL: 50 seeded names come out with 0 residual sensitive values; EXIF on outputs contains only the allow-list.
  ```

  The real-fixtures line is shown in the verdict-only form that TST-005.2.6 introduced; the run itself predates it.
- **Self-rating:** 8/10, proud: yes. Gaps:
  1. The acceptance gate hasn't passed for real yet: it waited on a configuration fix (above); passed at G1.
  2. No single integration test runs `main` to PASS. The names half needs the entity rule, and the node would then call live Ollama, which the integration tier forbids. So the two halves are tested separately, and `main`'s composition with a stubbed `measure`.
  3. A literal value holding `/` would become a path separator and show as a false residue. A file name can't hold `/`, so a real rule can't need it. Left as is.
- **Push (TST-005.D9):** pushed once with `acceptance=tests/integration/test_gate_2_script.py`; `.task` restored to `scripts/gate_2.py` right after.
- **Review (lead):** PR #84, merged as `361ac3f`, closing #58.
  - Round 1 at `28f075e`: Reviewer APPROVE, Privacy auditor FAIL: a per-source split and a description of the local rules in the write-ups. Fixed in TST-005.2.6, which also made the real-fixtures line verdict-only.
  - Round 2 at `2bcf6bd`: Reviewer APPROVE, Privacy auditor FAIL (text only: the recorded run block). Fixed in TST-005.2.7.
  - Round 3 at `e04c356`: Reviewer APPROVE and Privacy auditor PASS.

  The lead edited two #58 comments (its own and the desk's) to the same standard. The verdict comments are on the PR.
- **G1 (the lead, 2026-10-08, `main` `361ac3f`, after the configuration fix):** `make gate-2` **PASS**, exit 0. Names: 0.0% residual. Metadata: 100.0% sanitized and clean on the synthetic set, ok on the real fixtures. The full output is in `docs/plans/m2.md` Results.
- **Deferred:** none.

---

## TST-006 — Requirement (lead, from DB-002.1's blocker on #45, 2026-10-07)

- **Objective:** Make the integration tier's `empty_ledger` empty `files` and every table that references it.
- **Details:** DB-002.1 adds `sanitize_log` with a foreign key to `files` and no cascade on delete (DB-002.D2). Postgres then refuses `truncate files`. The fixture runs `truncate files cascade`, still only in the module's private schema.
- **Constraint:** Never truncate a shared schema. It must pass on `main` before the migration lands. QA owns the file (DOC-004.D1), so the Pipeline desk on #45 didn't edit it.
- **Implements:** CLAUDE.md §3 (shared setup), TST-003.1, DB-002.D2.

## TST-006 — Confirmed reading

- The cascade can't leave the module's schema. Every `module_*` schema is migrated with its own `search_path`, so each foreign key stays local, and no migration writes a cross-schema one (PR #69's review).
- Allocated mid-run by the lead and done by a short extra QA desk, so DB-002.1 wasn't blocked. That was one desk over the plan's limit of 4 for the length of the task.

## TST-006 — Tasks

- [x] TST-006.1 — `empty_ledger` runs `truncate files cascade`; a test with a child table that has a foreign key to `files` · #68 · acceptance: `tests/integration/test_schema_fixture.py` · PR #69 → `2716ea5`

## TST-006 — Results

### TST-006.1 (worker: qa)

- **Status:** DONE. One commit, `1a28598` (TST-006.1.1). The worker's results are in PR #69's body.
- **Tests:** the new test fails against the old fixture (`FeatureNotSupported`) and passes with the cascade. `make test` 678 passed, per the PR.
- **Review:** PR #69, merged as `2716ea5`, closing #68. Reviewer APPROVE (full, informational only) and Privacy auditor PASS, at `1a28598`. The verdict comment is on the PR.

---

## TST-007 — Requirement (lead, from SAN-001.4's blocker on #56, 2026-10-08)

- **Objective:** Keep gate 1 an ingest-only measure once the sanitize node registers.
- **Details:** `scripts/gate_1.py` ran `run(config, dry_run=True)` with the default `REGISTRY`. With `sanitize` registered, gate 1 and its integration test would sanitize with the local rules: a `SanitizeConfigError` before the entity wiring, and live entity calls from the integration tier after it, which CLAUDE.md §3 forbids. Pin it to `nodes=(ingest,)`.
- **Constraint:** Gate 1's criterion and output stay unchanged. It must pass on `main` before and after SAN-001.4.
- **Implements:** DESIGN.md §11 M1 gate, CLAUDE.md §3.

## TST-007 — Tasks

- [x] TST-007.1 — Gate 1 runs only the ingest node, with a test that fails on the old gate · #78 · acceptance: `tests/integration/test_gate_1_script.py` · `2e4a6f3`, PR #80 → `fb07cc0`

## TST-007 — Results

### TST-007.1 (worker: qa)

- **Status:** DONE. The worker's results are in PR #80's body. The new test fails on the old gate (1 failed) and passes now.
- **Review:** PR #80, merged as `fb07cc0`, closing #78. Reviewer APPROVE (2 informational minors). The Privacy auditor's first pass flagged the gate wording "100.0% skipped on re-run, 0 new ledger rows". On the lead's request it re-judged that against DOC-005.D1's established reading (gate results as percentages and a zero delta) and revised to PASS.

---

## TST-008 — Requirement (DESIGN.md M3, 2026-10-12)

- **Objective:** Let the default tiers replay the vision models, load the labelled fixtures, and measure gate 3.
- **Details:**
  - **TST-008.1:** the recording format and the replay backend for MOD-002's `VisionBackend` (image embeddings, text embeddings, NSFW scores), and a `gpu`-tier recorder, as TST-005.1 did for Ollama.
  - **TST-008.2:** `scripts/fixture_labels.py`, which loads and validates `fixtures/labels.csv`: the columns `file, format, topic, adult, reference, subject, tags` (CLS-001.D14), blank = undecided (D11), the vocabulary passed in, and topic ≠ format (D10). This is CLS-001's deferred loader.
  - **TST-008.3:** `scripts/gate_3.py` runs ingest → sanitize → classify as a dry run on the real fixtures, in a throwaway db and a temporary results tree, and measures CLS-001.D5.
- **Constraint:**
  - Only the `gpu` and `gate` tiers read the real fixtures (TST-004). QA never opens them.
  - Output follows TST-008.D1. Every label value, file name, reference and subject is `repr=False` and never printed.
  - Recordings come from synthetic images only (TST-005.D1).
- **Implements:** DESIGN §11 (M3 gate); CLS-001.D5, D11, D12, D14; CLAUDE.md §3 (replay outside `gpu`).

## TST-008 — Confirmed reading

- `scripts/gate_3.py` is RUN-002.4's stub and exits 1.
- `tests/recordings/replay.py` holds TST-005's Ollama replay (TST-005.D5 key, `RecordingError(BaseException)`). The tier audit (TST-004) already keeps `fixtures/labels.csv` out of the `unit`, `db` and `integration` tiers.
- `fixtures/labels.example.csv` shows the columns, and its `tags` hold `suggestive-negative`.
- `make gate-3` starts `ollama` (RUN-011), which the sanitize node's entity rule needs.
- **TST-008.D1** — **What gate 3 and the calibration publish** (confirmed by the human, 2026-10-12, with one change from the recommendation; rule change DOC-008.D3, PR #105, DESIGN §11 M3 row).
  - **In public** (the plan's Results, journals, PRs, issues):
    - format, topic and unrecognized: the verdict, plus the percentage rounded down to a whole percent;
    - **the adult and `suggestive-negative` criteria: the verdict only, with no percentage** (the human's change).
  - **Never anywhere public:** a per-category, per-label or per-tag breakdown, a confusion matrix, or a count.
  - **On the box:** one-decimal percentages and per-category detail print only on the console, behind `--detail`, and are never pasted.
- **TST-008.D2** — **Calibration-only rows carry the `calibration-only` tag** (confirmed by the human, 2026-10-12, as recommended). DESIGN §11 permits rows that are used for calibration and don't count toward the gate. The gate skips rows with that tag, and CLS-003.1 uses them for the NSFW sweep only.
- **TST-008.D6** — **The default output is the public form** (lead, 2026-10-12, applying D1). Without `--detail`, `scripts/gate_3.py` and `eval/classify_eval.py` print exactly what D1 allows in public:
  - format, topic and unrecognized: the verdict and a whole percent, rounded down;
  - adult and `suggestive-negative`: `ok` or `FAIL` only.

  So the G1 output can be pasted into the plan as is. `--detail` adds the one-decimal figures and the per-category detail, for the box console only.
- **TST-008.D3** — **The vision recording key** (lead, 2026-10-12; extends TST-005.D5).
  - **The key:** the SHA-256, in UTF-8, of `json.dumps({model, kind, input}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`.
    - `kind` is `image`, `text` or `nsfw`.
    - `input` is a text's string, or, for an image, the SHA-256 of `mode`, `size` and `tobytes()` of the decoded first frame.
  - **The file:** `tests/recordings/<package>/<key>.json` holds the request and `{"shape": [...], "dtype": "float32", "data": <base64 little-endian>}`, so the replay is exact.
  - **A miss:** the replay raises `RecordingError`.
  - **The lint:** TST-005.1's lint is extended to these files.
- **TST-008.D4** — **Gate 3's measures** (lead, 2026-10-12; CLS-001.D5, D11, D12).
  - **Format:** agreement on rows with a format. `unsorted` counts as a miss.
  - **Topic:** agreement on rows with a topic. No topic counts as a miss.
  - **NSFW:** every `adult = yes` row is `nsfw`, and every `adult = no` row is `safe`. The `suggestive-negative` rows are checked as their own line, all `safe`.
  - **Unrecognized:** the share of rows whose format is `unsorted`, below 10%.
  - Rows tagged `calibration-only` (D2) are left out of every measure.
  - **Any node `error` fails the gate** (as TST-005.D7). So does labels-to-images coverage that isn't exact, reported as `ok` or `FAIL` with no count.
  - Rows are matched to labels by file name **in memory only**.
- **TST-008.D5** — **Loader errors** (lead, 2026-10-12). A bad header, an unknown format or topic, topic = format, an `adult` other than `yes`/`no`, or an unknown tag stops the load. The fixed text names the line number and the column, never a value.
- **TST-008.D7** — **`logit_scale` and `logit_bias` are recorded** (lead, 2026-10-14, the #96 plan). They form a fourth kind, `param`, keyed `{model, "param", "logit_scale"|"logit_bias"}`, with shape `[]`. That way, replayed scores are what the recorded model gives.
- **TST-008.D8** — **The image digest is length-prefixed** (lead, 2026-10-14, the #113 review; it refines D3's wording). The digest hashes the mode, the `<QQ` size and the pixels, each length-prefixed, so a concatenation can't collide.
- **TST-008.D9** — **What a vision recording may hold** (lead, 2026-10-14, after #113's privacy rounds):
  - **Model ids:** only the ids in the committed `config.yaml`'s `models` section that the vision backend uses. A test-only id must be `synthetic/<[a-z0-9-]{1,40}>`.
  - **Text inputs:** ASCII letters, digits, single spaces, `,` and `'` only, with at least one letter. No `.` at all, no word with 3 or more digits, and at most 256 characters.
  - **Not provable:** the lint cannot prove a phrase is synthetic. The privacy review of each committed recording covers that.
- **TST-008.D10** — **A proposed config value may be public** (the lead's reading, 2026-10-14, PR #120; confirmed by the human through their own session: the config values may stay public, because they are standard NSFW conditions). A setting such as `nsfw.threshold` or a `min_score`, printed as a proposal, is configuration that would be committed to `config.yaml`. It is not a figure about the human's rows. D1's "verdict only" still covers the measures.

## TST-008 — Tasks

- [ ] TST-008.1 — Vision replay: the TST-008.D3 recording format, a replay `VisionBackend`, a `gpu` recorder, the lint extended · #96 · acceptance: `tests/devtools/test_vision_recordings.py`
  - [x] TST-008.1.1 — key, image digest, array codec, text rule, loader (`tests/recordings/vision.py`)
  - [x] TST-008.1.2 — lint extension in `lint_recordings`
  - [x] TST-008.1.3 — `ReplayVisionBackend`, `RecordingVisionBackend`, `--record-vision`, `vision_backend` fixture, conformance to MOD-002.D1
  - [x] TST-008.1.4 — `tests/recordings/README.md` vision section
  - [x] TST-008.1.5 — privacy fixes from PR #113: model id must be a repo id; text input is an allowlist; the auditor's probes are refused
  - [x] TST-008.1.6 — TST-008.D9 (privacy round 2): model ids only from `config.yaml` `models.classifier`/`models.nsfw` (tests register synthetic ids by fixture); text limited to ASCII letters, digits, single spaces, comma, apostrophe, no word of 3+ digits
  - [x] TST-008.1.7 — privacy round 3: a registered test model id must be `synthetic/<name>`; three missing probes added; the at-least-one-letter check documented
- [x] TST-008.2 — `scripts/fixture_labels.py`: load and validate the labels (TST-008.D2, D5) · #95 · acceptance: `tests/unit/gate/test_fixture_labels.py`
  - [x] TST-008.2.1 — parser, typed rows, fixed-text errors (a14ebe5)
  - [x] TST-008.2.2 — vocabulary, topic ≠ format, tags, duplicates, file-level read (11048a4)
- [ ] TST-008.3 — `scripts/gate_3.py`: the CLS-001.D5 measures (TST-008.D1, D4, D6; adult and `suggestive-negative` print a verdict only); the G1 run · #103 · acceptance: `scripts/gate_3.py`
  - [x] TST-008.3.1 — pure measures: `Outcome`, `Tally`, `evaluate` (exact integer ratios, calibration-only left out, coverage and error checks); unit tests (commit with .3.2)
  - [x] TST-008.3.2 — `judge`: the TST-008.D6 public form and `--detail` text; boundary tests (89.99 → `89%` FAIL, 90.0 → `90%` PASS) (commit with .3.1)
  - [x] TST-008.3.3 — runner: vocabularies from the throwaway schema, ingest → sanitize → classify through the graph registry (real `classify`, CLS-002.2), outcomes, `main`/`--detail` (32bcebe, then wired to the real node in the commit that ticks .3.6)
  - [x] TST-008.3.4 — `tests/integration/test_gate_3_script.py` on synthetic images and labels, real ingest and sanitize nodes, a classify stand-in until #99 (swap in the real node over replayed vision then; follow-up .3.6)
  - [x] TST-008.3.6 — the integration test runs the real classify node over replayed vision (the classify scenario's four synthetic pictures, an NSFW-score double), the stand-in is gone
  - [x] TST-008.3.5 — Results written; the real G1 run (`make gate-3`) is a separate step after #102 and the lead's go
  - [x] TST-008.3.7 — privacy round 1: `repr=False` on `Verdict.lines` and `Verdict.detail`, and a planted-secret test on `judge(m, detail=True)`

## TST-008 — Results

### TST-008.3 — Results (#103)

- **Built:** `scripts/gate_3.py`: pure measures (`Outcome`, `Tally`, `evaluate`), `judge` (the TST-008.D6 public form, `--detail` text kept apart), and the runner (ingest → sanitize → classify through the graph registry in a fresh migrated schema and a removed temp results tree).
- **Vocabularies:** the `categories` table of the gate's own migrated schema, so the gate measures the committed configuration, not categories added locally through the category CLI.
- **Verdicts from exact values:** integer ratios decide; only the printed figure is rounded down. Tested at 89.99% (prints `89%`, FAIL) and 90.0% (prints `90%`, PASS); unrecognized is strictly below 10%.
- **Choice beyond TST-008.D4:** a criterion with no rows to measure (no adult row, no `suggestive-negative` row, no format or topic label) fails rather than passing vacuously.
- **Tests (acceptance for this branch: `tests/integration/test_gate_3_script.py`, as TST-005.D9 in M2):** 42 passed in the three gate 3 modules: `unit` (measures, public form, repr hygiene, runner pieces with fakes) and `integration` (real ingest, sanitize and classify nodes over replayed vision on the classify scenario's synthetic pictures, an NSFW-score double with no content). A wider run over `tests/unit/gate`, `tests/devtools` and the integration module: 506 passed. `make lint` clean. No `gpu` or `gate` tier run.
- **Privacy:** default output is the public form only (no counts, denominators, splits, names or values; no digit on the adult and `suggestive-negative` lines); `--detail` is console-only and marked; every field holding label or ledger values is `repr=False` with a planted-secret test; errors are fixed text and an unexpected error prints its type only.
- **Not yet run:** the real `make gate-3` on the real fixtures is the G1 step, after CLS-003.2 (#102) merges and the lead's go. Its default output goes into the plan's Results as printed.
- **Status:** DONE_WITH_CONCERNS. Concern (low): the gate has not run on the real fixtures or real models yet, by design; follow-up is the G1 run. **Self-rating:** 8/10, proud: yes. Gaps against the acceptance test: the integration labels are derived from the node's first pass, so the wiring is proved but not the agreement itself (the unit tests prove that on plain numbers); the real-model run is G1.
- **Privacy round 1 (PR #126):** FAIL on one point, `Verdict.lines` and `Verdict.detail` lacked `repr=False` (TST-008.3.7, fixed with a planted-secret test on `judge(m, detail=True)`). Reviewer: APPROVE.

### TST-008.2 — Results (#95)

- **Tests:** `tests/unit/gate/test_fixture_labels.py`, 34 passed (tier `unit`); `make lint` clean. No db, model or `fixtures/` read.
- **Decisions applied:**
  - TST-008.D5 for every error: line, column name and a fixed reason, unchained (`__cause__` and `__context__` are both None).
  - A `suggestive-negative` row with `adult = yes` is rejected, naming the line and the `tags` column (lead's approval comment, CLS-001.D12).
  - A blank `adult` is an error; only format and topic may be blank (D11). A duplicate `file` is an error.
  - Line numbers count physical lines with the header as line 1; a multi-line quoted cell reports its record's first line.
- **Non-regular files:** refused by `lstat` + `S_ISREG`, tested with a directory (a symlink is not regular under `lstat`, so the same branch covers it). A path with a NUL is fixed text too (TST-008.2.3).
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. Gap: the loader is exercised on the real labels only in TST-008.3, which is by design.

### TST-008.1 — Results (#96)

- **Built:** `tests/recordings/vision.py` (key, image digest, float32 codec, request and text rules, loader), `tests/recordings/vision_backend.py` (`ReplayVisionBackend`, `RecordingVisionBackend`), the `vision_backend` fixture and `--record-vision` in `tests/conftest.py`, the lint dispatch in `tests/recordings/replay.py`, a README section.
- **Rulings applied:** TST-008.D7 (`param` kind for `logit_scale` and `logit_bias`), recorder tolerance `atol=1e-3`, a text rule that accepts every DESIGN §4.3 seed prompt (a test holds a copy of them).
- **Conformance:** both backends are `isinstance` of the real `VisionBackend` (MOD-002.D1), and the replay drives `score_images`.
- **Tests:** acceptance `tests/devtools/test_vision_recordings.py` (unit). `make test`: 1442 passed, 31 deselected. `make lint` clean. No `gpu` run: the recorder is tested on a fake backend, and the real recording belongs to MOD-002.D6.
- **Privacy:** the text inputs and arrays are `repr=False` (planted-secret repr test); every error is fixed text, unchained; every filesystem call is wrapped; the lint refuses links, a model that is not `models.classifier` or `models.nsfw` in `config.yaml`, text outside ASCII letters, digits, single spaces, commas and apostrophes (no `.`, no leading or trailing space, at least one letter, no word of 3 or more digits), non-hash image inputs and extra keys (TST-008.1.5, TST-008.1.6, TST-008.1.7, TST-008.D9). A test may register an extra model id only as `synthetic/<name>` (`<name>` of 1 to 40 of `a-z`, `0-9`, `-`). Every probe string of both privacy rounds is a refused test case. This task commits no recordings.
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. Gaps: the lint cannot prove a text input is synthetic, so it allows only the text characters above and the review checks the rest; the fixture's `upstream` wiring is exercised against a stub, not the ML desk's real gpu fixture.

---

## TST-009 — Requirement (human, the M3 VLM re-plan, 2026-10-18)

- **Objective:** test infrastructure for the VLM classifier (CLS-004), and gate 3 judged by NSFW level.
- **Details:**
  - **TST-009.1:** the Ollama recordings (TST-005.D5) gain image inputs. A request that carries images is keyed with each image's TST-008.D8 digest in place of its bytes, so the default tiers replay VLM calls exactly, from synthetic images only.
  - **TST-009.2:** gate 3's NSFW lines are judged by level at `nsfw.min_level` (CLS-004.D3). The loader takes an optional `nsfw_level` column (TST-009.D1). Format's target moves to 85% (CLS-004.D12, DOC-009).
- **Constraint:** TST-008.D1/D6's public form is unchanged. Recordings stay synthetic (TST-008.D9's text rule applies to prompt text in VLM recordings too).
- **Implements:** §11 M3 gate (as amended by DOC-009), CLAUDE.md §3; CLS-004.

## TST-009 — Confirmed reading

- **TST-009.D1** — **An optional `nsfw_level` column in `fixtures/labels.csv`** (the lead's recommendation from the human's write-up, item 4; **to confirm**).
  - When a row has a level, the gate expects `adult = (level >= min_level)`.
  - When it has none, the row's `adult` column stands, as today.
  - The level values are the human's. QA changes only the loader and `labels.example.csv`.
- **TST-009.D2** — **The recording key for a VLM call** (lead). It is TST-005.D5's key, with `images` replaced by the list of TST-008.D8 digests in order. No pixel or base64 data is ever written to a recording.

## TST-009 — Tasks

- [x] TST-009.1 — Image-aware Ollama recordings: key, replay and lint (TST-009.D2) · #127 · QA · acceptance: `tests/devtools/test_recordings.py`
  - [x] TST-009.1.1 — key: `image_digests` from decoded `images` (limits as module constants), prompt rule, `stored_request`
  - [x] TST-009.1.2 — replay and record: the record writes the digest form, refuses before forwarding what the lint would refuse
  - [x] TST-009.1.3 — lint: `images` refused, `image_digests` shape, stray fields, the key
  - [x] TST-009.1.4 — README and Results (.1.1 to .1.3 are commit `24f40d4`; .1.4 is `e3483d6`)
  - [x] TST-009.1.5 — review fix (PR #143): one field allowlist for every Ollama request in `canonical_request`, so record, replay and lint refuse unknown fields before forwarding or writing; README prompt-rule wording · `62c98fa`
  - [x] TST-009.1.6 — review fix (PR #143): `image_digest` raises its refusal outside the `except`, so a truncated image leaves no `__context__` · `52da42a` (PR #143, merged as `ba030a3`)
- [x] TST-009.2 — Gate 3 by level at `min_level`, the 85% format target, and the optional `nsfw_level` column (TST-009.D1); then the G1 run with TST-008.3 · #134 · QA · acceptance: `tests/unit/gate/test_gate_3_measures.py` (the G1 run is `make gate-3`)
  - [x] TST-009.2.1 — Loader: the optional trailing `nsfw_level` column, `expects_adult(min_level)`, `labels.example.csv` · `e174308`
  - [x] TST-009.2.2 — Gate: flagged/safe by branch and level at `min_level` (from the loaded config), format target 85% · `923a804`
  - [x] TST-009.2.3 — Tests for the above (synthetic ledger rows; public form unchanged)
  - [x] TST-009.2.4 — Results and self-rating · `8adc3d6` (PR #151, merged as `3a211b3`)
  - [x] TST-009.2.5 — The `make gate-3` G1 run, on the lead's go after CLS-004.5 (now after CLS-004.5.8, and judged at 80% once TST-009.3 merges) (2026-11-10, run by the human's session from the main checkout at `88e55f7`, through TST-013's rule: gate 3 PASS; the public output is in `docs/plans/m3.md` Results; no PR)
- [x] TST-009.3 — Gate 3 at format and topic ≥ 80% on a single run (CLS-004.D12 as amended by the human, 2026-10-19): `FORMAT_MIN`/`TOPIC_MIN` 80, the criterion text, the tests that pin 85 (the lead approves the pinned-value edits in `tests/unit/eval/` and `tests/gpu/models/`) · #169 · QA · acceptance: `tests/unit/gate/test_gate_3_measures.py`

## TST-009 — Results

### TST-009.2 — Results (QA)

- **Commits:** TST-009.2.1 (the loader and `labels.example.csv`), TST-009.2.2 (the gate, with its .2.3 tests).
- **Tests, by tier:**
  - unit + db + integration (`make test`): 2020 passed, 48 deselected (gpu and gate markers), 0 failed;
  - acceptance `tests/unit/gate/test_gate_3_measures.py`, with the loader and runner modules and `tests/integration/test_gate_3_script.py`: 178 passed;
  - lint: ruff check and format clean. No gpu tier: no models or prompts are touched.
- **What the gate does now:**
  - format target 85%;
  - a row is flagged or safe only when the ledger's branch and `nsfw_level` agree, judged against the label's expectation at `nsfw.min_level` (from the gate's loaded config);
  - a missing or unknown ledger level is a miss;
  - a `suggestive-negative` row at or above `min_level` stops the gate with a fixed line/column error;
  - the public form is unchanged (TST-008.D1, D6).
- **Interim shim:** the integration test fills the ledger level from the branch until CLS-004.4 writes `files.nsfw_level`. Remove it then (removed in CLS-004.4.5.3, `b8824c2`). The labels there stay 7-column, so it also covers a file without the optional column.
- **Deferred:** TST-009.2.5, the `make gate-3` G1 run, on the lead's go after CLS-004.5. The PR says "Refs #134" until then.
- **Status:** DONE for .2.1 to .2.4; the issue stays open for .2.5.
- **Self-rating:** 9/10, proud: yes. Gap: the level logic is proved on synthetic ledger rows only, because the node on main doesn't write `nsfw_level` yet; the end-to-end check comes with CLS-004.4 and the G1 run.

### TST-009.1 — Results (#127)

- **Built:** `tests/recordings/replay.py` keys, serves, records and lints requests that carry `images`; `tests/recordings/README.md` documents the key and the file format for CLS-004.2 (#132).
- **Reading of TST-009.D2 (lead-approved on #127):** the stored request holds a flat `image_digests` list (1 to 8 lowercase 64-hex TST-008.D8 digests, in order) in place of `images`. A stored `images` field is a lint error. The key adds `image_digests` only when the body carries images, so every text-only key is unchanged (pinned test).
- **Digest of the decoded image:** the digest covers the decoded first frame of what the client actually sends, so the same pixels in another encoding give the same key.
- **Prompt:** an image request's prompt must pass TST-008.D9's text rule, at replay, record and lint. The reply text can't be linted; the privacy review of each committed VLM recording covers it.
- **Limits (module constants):** 8 images, 8 MiB decoded and 16M pixels each, strict base64. Record mode refuses what the lint would refuse before it forwards.
- **Tests:** acceptance `tests/devtools/test_recordings.py` (unit tier); `tests/devtools` 399 passed; `make test` 1966 passed, 48 deselected; `make lint` clean. No `gpu` run (the recorder is tested on a fake upstream) and no `eval/` run (no prompt, threshold or model change). This task commits no recordings.
- **Privacy:** all pictures are synthetic gradients generated in code; every error is fixed text and unchained (`__cause__` and `__context__` tested); no new type holds a prompt or digests, so no `repr` test was needed; no filesystem call was added outside the wrapped ones.
- **Status:** DONE. **Self-rating:** 8/10, proud: yes. Gaps: `OllamaClient.generate_json` has no `images` argument, so the round trip is tested through a raw `httpx` post (CLS-004.2 adds the argument, then a test through the client belongs there); subtasks .1.1 to .1.3 share one commit because they edit one module and its tests together.

---

## TST-010 — Requirement (lead, from CLS-004.2's plan, 2026-10-18)

- **Objective:** let a VLM recording hold the real classify and NSFW-level requests, so the default tiers replay them (CLS-004.2.6, CLS-004.4), without weakening the synthetic-only guarantee.
- **Details:**
  - An image request's `prompt` and `system` must be either TST-008.D9 text or an exact rendering of a **committed** `prompts/` file.
  - `system` becomes an allowed request field.
  - Record, replay and the lint apply one check.
- **Implements:** CLAUDE.md §3 (determinism); TST-005.D1, TST-008.D3, TST-009.D2; CLS-004.D9, D10.

## TST-010 — Confirmed reading

- **TST-010.D1** — **The recording names its source, and the check re-renders it** (QA's design, lead-approved on #153).
  - A non-D9 text needs a `prompt_source`: the prompt name, the committed file's SHA-256 and the slot values.
  - The lint re-renders the committed file with those slots and requires an exact match.
  - An edited, renamed or missing prompt file fails the recording, naming it.
- **TST-010.D2** — **Slot rules by slot name** (lead, #153).
  - `formats` and `topics` take a `", "`-joined category list: names of `[a-z0-9]+(-[a-z0-9]+)*`, 1 to 40 characters, 1 to 64 names, no repeats. That admits DESIGN §4.3's public defaults and test coinages.
  - Every other slot, `name` included, takes D9's text rule.
- **TST-010.D3** — **`system` only on an image request** (lead, after the privacy round on PR #156). A text-only request carrying `system` is refused, because nothing would check its text.

## TST-010 — Tasks

- [x] TST-010.1 — The prompt-source check for image recordings, the `system` field, README · #153 · QA · acceptance: `tests/devtools/test_recordings.py` · PR #156, merged as `1aa1c4e`
  - [x] TST-010.1.1 — `tests/recordings/prompts.py`, wired into `replay.py` and the lint, with tests (.1.2 and .1.3 of the plan landed inside it) · `3749d76`
  - [x] TST-010.1.4 — `tests/recordings/README.md` · `4124d1b`
  - [x] TST-010.1.5 — privacy round 1: refuse `system` on a request without images (TST-010.D3) · `14d2409`

## TST-010 — Results

### TST-010.1 (#153)

- **Tests:** `tests/devtools` 460 passed (42 new), including:
  - both committed prompts and both variants round-tripping through record, replay and the lint;
  - each slot rule at its limits;
  - an edited, a renamed and a stale prompt file;
  - 12 forged `prompt_source` shapes, refused with zero upstream calls and nothing written.

  `make lint` clean.
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. Gap: a body-only prompt (no `user`) can't be inferred yet, and is refused.
- **Reviewer and Privacy auditor:** APPROVE. Privacy FAIL on round 1 (`system` unchecked on text-only requests), then PASS on round 2 after TST-010.1.5.

---

## TST-011 — Requirement (lead, from CLS-004.6's plan, 2026-10-18)

- **Objective:** the default tiers never depend on a local prompt addendum (CLS-004.D16).
- **Details:** `make init` copies `prompts/local/` into every worktree (RUN-017), and the default-tier replays are keyed on the exact prompt text (TST-010). `tests/conftest.py` sets the loader's `PROMPTS_LOCAL=off` for `unit`, `db` and `integration`. The `gpu`, `gate` and eval runs keep the addenda.
- **Order:** merges with or after CLS-004.6 (#148), and before the human writes any real addendum.
- **Implements:** CLAUDE.md §3 (determinism); CLS-004.D16.

## TST-011 — Tasks

- [x] TST-011.1 — `PROMPTS_LOCAL=off` for the default tiers, with tests · #161 · QA · acceptance: `tests/devtools/test_prompts_local_off.py`
  - [x] TST-011.1.1 — the `prompts_local_switch` fixture in `tests/conftest.py`, with the per-tier and subprocess tests (`1b89967`)
  - [x] TST-011.1.2 — a planted placeholder addendum changes nothing for a default-tier test, against the real `load_effective_prompt`, with a control that it applies once the switch is cleared (`ad9e289`)
  - [x] TST-011.1.3 — discovered: 13 tests of the addendum loader (CLS-004.6) plant addenda and expect them applied, so they opt out with `@pytest.mark.prompts_local_on` (unit tier only, registered in `pyproject.toml`); a test pins the modules that use it (`b5ef99f`; PR #165, merged as `59bad64`)

## TST-011 — Results

### TST-011.1 (QA, #161)

- **Tests:** `make test` 2373 passed, 57 deselected (default tiers); `tests/devtools/test_prompts_local_off.py` 8 passed; `make lint` clean. The tier audit passes. No `gpu`, `gate` or eval run: nothing in `models/` or `prompts/` changed.
- **Subprocess check:** every `env=` in `tests/` is built from `os.environ`, and no default-tier test starts a real compose process, so no RUN issue.
- **Found along the way (.1.3):** the autouse switch broke 13 loader tests from CLS-004.6, which set up addenda. They opt out with a marker, and a test pins which modules may.
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. Gap: a test that builds its own `env=` without `os.environ` would not see the switch, and none exists today.
- **Reviewer and Privacy auditor:** posted on PR #165 (RUN-002.D14).

---

## TST-012 — Requirement (human, the 2026-10-18 repo review)

- **Objective:** Every committed recording is still replayed by some test, and the orphans go.
- **Details:** `tests/recordings/graph/` holds the SigLIP-era classify scenario's recordings, which nothing replays since CLS-004.4. The recordings lint checks format and content only, so nothing caught them.
- **Constraint:** deterministic, never skipped; a failure names the orphans by hash. Recordings that the gpu tier records and the default tiers replay count as used.
- **Implements:** CLAUDE.md §3 (determinism, recordings); TST-005, TST-008.1, TST-009.1, TST-010.

## TST-012 — Tasks

- [x] TST-012.1 — The orphan-recording check (TST-012.1.1) and the deletion of the orphans it finds (TST-012.1.2), after CLS-006.1 and CLS-006.3 · #175 · QA · acceptance: `tests/devtools/test_recordings.py` or the file the plan names (the commits are numbered .1 to .3: .1 key log + `orphan_recordings` `9451777`; .2 the full-run gate `2d28876`; .3 the deletion `15f7b3b`; PR #184, merged as `510d7ba`; the lead corrected the hashes)

## TST-012 — Results

### TST-012.1 (QA)

- Check: `pytest_sessionfinish` in `tests/conftest.py` runs `orphan_recordings` only on a green, bare default run (the `addopts` `-m`, no path, `-k`, `--deselect`, `--ignore`, `-x`, `--lf`) with at least one item in each of unit, db and integration. The pre-push hook runs bare `pytest -q`, so it counts as full; no hook change needed.
- Found 16 orphaned Ollama recordings under `models/` (prefixes 08dc92da 0b693462 0e07cd37 10e623c2 1fa49f02 32f1eea9 387f7d34 5677f68d 73776f98 85a8a223 8fdb4999 c751668c d26ef443 d3d2f7b3 e952f99e fc488529); deleted in 15f7b3b. No vision or graph orphans.
- Tests: `tests/devtools/test_recordings.py` 184 passed (pytester gate: orphan fails and is named; every key served passes; `-k`, path, `-m`, `-x`, `--deselect`, an empty tier and a failing run don't check). `make test` 2324 passed, red before the deletion and green after. `make lint` clean.
- Status: DONE. Self-rating 9/10, proud: yes. Gap: the gate compares `-m` with the `addopts` one, so a changed `addopts` marker expression is followed automatically but a `-p` plugin that narrows selection by other means is not detected.


---

## TST-013 — Requirement (human, 2026-11-10)

**Objective:** gate 3 measures the human's own category descriptions, as it already measures the human's local prompt files.

**Details:** after CLS-008.1 (#200), the eval with the app database's descriptions passed every gate 3 criterion (CLS-004.5.10, #136). `make gate-3` failed format, because the gate's fresh schema carries only the generic seeded descriptions. A box-only gate run with the app database's categories copied in passed every criterion, with the same figures as the eval. The human chose to make the gate read them.

**Constraint:** written by the human's session at the human's request while no lead session was running. QA owns `scripts/gate_3.py`; the index row is the lead's (RUN-002.D13).

## TST-013 — Confirmed reading

- **TST-013.D1:** **`scripts/gate_3.py --categories-from-app-db`** copies the local app database's categories and descriptions into the gate's fresh schema before the run.
  - It reuses the eval's reader and copier (CLS-007.3): read-only, from `APP_DB_DSN`, with fixed-text errors.
  - A category that can't be applied fails the gate.
  - The output adds one content-free line, `category descriptions: app database | seeded`.
  - `make gate-3` from the main checkout starts the app `db` and passes the flag, with the DSN built in the recipe and handed over by name, never echoed. A worktree has no app database, so it runs seeded and says so.
  - DESIGN §11 notes that the gate measures the human's local configuration.

  (human, 2026-11-10)

## TST-013 — Tasks

- [x] TST-013.1 — `--categories-from-app-db` in `scripts/gate_3.py`, the `gate-3` Makefile rule, DESIGN §11, tests · QA · acceptance: `tests/unit/gate/test_gate_3_runner.py` (`9d43261`; PR #202, merged as `f3ac342`)

## TST-013 — Results

- **Tests:** the acceptance file passes 15, 6 of them new. They cover: the flag without a DSN; a read failure printed as fixed text only, with a planted DSN that never appears; the categories reaching the run, with the source line and no planted description in the output; no read without the flag; a skipped category failing the gate; unchained errors.
- **Real run:** `make gate-3` through the new rule (main-checkout branch) with the app database: gate 3 PASS, with the source line "category descriptions: app database"; no DSN in the output. Figures stay on the box.
- **Status:** DONE.
- **Self-rating:** 9/10, yes; the gap: the Makefile rule itself has no automated test (it needs the app database).
- **Privacy:** no description, category name, DSN or result figure in the repo or the output.

---

## TST-014 — Requirement (human's session, 2026-11-10)

**Objective:** the default tiers pass again after the app image is rebuilt with current dependency versions.

**Details:** on the human's instruction, the Docker build cache and the unused images were pruned. The rebuilt `file-sorter-app:dev` resolved `rich` 15.0.0 and `typer` 0.29.0, since `pyproject.toml` sets minimums only. Their help box wraps the `--prompt`/`--min-score` text so that a `│` border splits the phrase `test_help_marks_prompt_and_min_score_unused` looks for. The pre-push hook then blocked every push.

**Constraint:** written by the human's session while the lead was parked; the index row is the lead's (RUN-002.D13).

## TST-014 — Confirmed reading

- **TST-014.D1:** help-text tests strip Rich's box border characters before collapsing whitespace, so the check doesn't depend on how a dependency wraps the box. Pinning `rich`/`typer` is left to the lead (a RUN item), if wanted. (the human's session, 2026-11-10)

## TST-014 — Tasks

- [x] TST-014.1 — `tests/db/cli/test_categories_cli.py` drops `│` before matching · QA · acceptance: `tests/db/cli/test_categories_cli.py` (`0154e89`; PR #204, merged as `c0059b6`)

## TST-014 — Results

- **Tests:** the acceptance file passes 59; `make lint` is clean; the pre-push hook ran the default tiers.
- **Status:** DONE.
- **Self-rating:** 9/10, yes. The gap: other future help-text tests need the same care; there's only one today.

---

## TST-015 — Requirement (DESIGN.md m4, 2026-11-10)

- **Objective:** Measure gate 4 on the human's real dry run: "A dry run of the whole real folder is reviewable end to end without a terminal."
- **Details:** `scripts/gate_4.py` reads the app database read-only (`APP_DB_DSN`, as TST-013 does) and runs `create_app` in-process. It checks:
  1. every ledger row is reachable through `/api/files`, by `source_hash` set, paging to the end;
  2. `/api/status`'s counts equal the ledger's own counts per status, and per topic × format × branch;
  3. every unsorted or `needs_review` row is in the review queue;
  4. no response, fragment, SSE event or report contains any row's `source_path`, any `duplicate_paths` entry, or the raw file name taken from them (compared in memory, never printed);
  5. every adult row's thumbnail is blurred by default in the served HTML;
  6. the report is self-contained, with no external reference and no thumbnail;
  7. `docker-compose.yml` publishes only `127.0.0.1` ports.
- **Constraint:** the public output is one verdict per criterion, with no counts (TST-015.D1). `--detail` (box console only) prints short hashes and fixed codes only, never a `source_path`, a `duplicate_paths` entry, a raw name or a sanitized name; the raw-name check stays in memory (TST-015.D3). Unit tests use synthetic rows only, and one plants a path and a name in a failing row to prove `--detail` leaves them out.
- **Implements:** §11 (M4 gate); the human's G0 answer 6.

## TST-015 — Confirmed reading

- **TST-015.D1 — verdicts only** (lead, 2026-11-10, confirmed by the human, 2026-11-14). Nothing about the folder is published, in the spirit of TST-008.D1.
- **TST-015.D2 — the `make gate-4` rule is human-side**, in RUN-019 (RUN-019.D3), like TST-013's `gate-3` rule. (Confirmed by the human, 2026-11-14.)
- **TST-015.D3 — what `--detail` may print** (lead, 2026-11-10; the privacy auditor's finding on #220): short hashes and fixed codes only (DOC-007.D1, ING-001.D2). (Confirmed by the human, 2026-11-14.)
- **TST-015.D4 — the raw-name skips** (lead, on #216; confirmed by the human, 2026-11-14): the raw-name check skips a row whose raw stem, or stem plus extension, equals its `original_sanitized` (casefolded), and stems shorter than 4 characters. The path checks have no skip.
- **TST-015.D5 — the review queue's source** (lead, on #216; confirmed by the human, 2026-11-14): criterion 3 reads API-001.D9's `/ui/review` fragment.
- **TST-015.D6 — the blur marker** (lead, on #216; confirmed by the human, 2026-11-14): criterion 5 matches API-001.D8's `img.thumb` `data-blur="1"` by `data-hash`.
- **TST-015.D7 — criterion 5's two halves** (lead, 2026-11-14, confirmed by the human, 2026-11-14; on #216): the HTML half checks every adult thumbnail served on any UI fragment (`/ui/latest`, the review and errors pages), with `NO_ADULT_THUMB` as the guard when adult rows exist but none is served. "Every adult row is blurred" rests on the flag half: `/api/files`' `blurred` must equal `is_adult` for every row, and the fragments render `data-blur` from that field. This reads the criterion; it doesn't change it.

## TST-015 — Tasks

- [x] TST-015.1 — `scripts/gate_4.py` and its unit tests · #216 · QA · acceptance: `tests/unit/gate/test_gate_4_checks.py` (the real run is `make gate-4`, at G1)
  - [x] TST-015.1.1 — the pure checks 1–4 and 6, the verdict and `--detail` (short hashes and fixed codes only), with unit tests on synthetic rows; the raw-name skips of TST-015.D4
  - [x] TST-015.1.2 — check 7 on a synthetic compose text (short and long port syntax, `network_mode: host`), plus the repo's own `docker-compose.yml` · .1.1 was bff2dc3
  - [x] TST-015.1.3 — the runner (read-only ledger, `create_app`, `/api/files` paging, `/api/status`) and check 5 with `classifier.api.views.is_adult` (API-001.D8 as corrected); db-tier runner test · after #224
  - [x] TST-015.1.4 — wire `/ui/review` and the UI HTML (API-001.4, D8, D9) when #214 merges; until then `NOT_AVAILABLE` (the report moved to .1.9). The wiring landed in .1.11; with #241 on `main`, two db tests run the runner on the real UI (no stand-in) and every criterion is ok, and the missing-route negatives cover all seven UI routes · .1.12 was 1f939a9
  - [x] TST-015.1.5 — Results (final, after #241 merged) · .1.4 was 19d68d8
  - [x] TST-015.1.6 — round 1 on #230 (privacy auditor): each plant proved held before absence; an empty ledger fails criteria 1, 3 and 4 (`NOT_AVAILABLE`); any `<meta http-equiv="refresh">` fails the report; counts must be plain ints; the D4 skip covers the stem plus its extension · .1.2 was 2a7923b, .1.6 was 3e914c7; round 1 item 6: the grid matches API-001.1's `GridCell`, and each cell's `adult` must equal `is_adult(branch)`
  - [x] TST-015.1.7 — the SSE read (API-001.2: one bounded status frame through the app's `events_max_ticks` seam), `repr=False` on every `Served` content field (round 2 on #230), and a test that a write on the gate's engine fails · .1.3 was e0bc1ce
  - [x] TST-015.1.8 — criterion 5 cross-checks `/api/files`' `blurred` flag (API-001.3, the 16th field): each ledger row's flag must be a bool equal to `is_adult(branch)` (`BLUR_FLAG`), checked even while the HTML is unavailable · .1.7 was cf81eb1
  - [x] TST-015.1.9 — criterion 6 on the real report: `render_report` over the whole ledger through API-001.1's views, in one read-only snapshot with the no-call probe; its body joins the no-leak scan; a build failure reads as `NOT_AVAILABLE` · .1.8 was 0fd904a, .1.9 was 6c91469
  - [x] TST-015.1.10 — the runner tests build both UI scenarios explicitly: the UI routes taken out (criteria 3, 4 and 5 `NOT_AVAILABLE`), or a synthetic D8/D9 stand-in (every criterion ok), so they pass before and after API-001.4 merges (#214: they blocked #241's push); negatives for an unblurred adult thumbnail, a path on a fragment and a missing route · .1.11 was 43ee710
  - [x] TST-015.1.11 — criterion 5 reads `/ui/latest` and every review and errors page, not the `/` shell (the `NO_ADULT_THUMB` miss on #214); criterion 4 scans every UI route's headers and body (`/`, `/ui/app.js`, banner, grid, latest, errors and review, paged), and a route not served fails it `NOT_AVAILABLE`; TST-015.D7 (lead on #216, provisional): the HTML half checks every adult thumbnail served, and the `/api/files` flag half covers every row
  - [x] TST-015.1.12 — `repr=False` on `LedgerRow.branch` too (review note on #247), pinned in the repr test with a planted branch value · .1.10 was 3938579

## TST-015 — Results

### TST-015.1 (QA, #216, PR #230; interim, at 6c91469)

- **Wired against the real app:**
  - criterion 1, `/api/files` paged to the empty page;
  - criterion 2, the `/api/status` counts and grid, with the `adult` flag;
  - criterion 4, the no-leak scan over the status, every files page, one bounded SSE frame and the report;
  - criterion 5's `blurred` flag (API-001.3);
  - criterion 6, the real `render_report`;
  - criterion 7, the repo's `docker-compose.yml`.
- **Not wired yet:** criterion 3 (`/ui/review`, API-001.D9) and criterion 5's HTML half (`img.thumb` `data-blur`, API-001.D8) wait for API-001.4 (#214), now being reworked to plain JavaScript (DOC-016.D3; RUN-021 is cancelled).
  - Their checks are written and unit-tested against the D8 and D9 markup contract, on synthetic HTML.
  - Until #214 lands they fail as `NOT_AVAILABLE`, and so does criterion 4, which needs the UI bodies. So the gate cannot pass yet, by design.
- **Tests:**
  - `tests/unit/gate/test_gate_4_checks.py`: 98 passed (unit, the acceptance test);
  - `tests/db/gate/test_gate_4_runner.py`: 8 passed (db, synthetic rows through `create_app`);
  - pre-push: 2830 passed, 48 deselected;
  - lint: ruff clean.
  - No `gpu` run: no models or prompts were touched. The real gate (`make gate-4`) is G1, the human's, and was not run.
- **Privacy:** every plant is proved held (and served, where it applies) before its absence is asserted. `--detail` prints short hashes and fixed codes only (TST-015.D3). `repr=False` is on `LedgerRow`'s path, name and category fields (`source_path`, `duplicate_paths`, `original_sanitized`, `format`, `topic`; `branch` joined them in .1.12) and on every `Served` content field.
- **Reviews:** rounds 1–3 on #230. Round 1: the reviewer approved, and the privacy auditor failed the plant-held rule, fixed in .1.6. Rounds 2 and 3: reviewer APPROVE, privacy PASS.
- **Status (at 6c91469):** waiting on API-001.4 (#214, its DOC-016.D3 rework). #230 merged at this interim state, and #216 was reopened for the rest (the human's session, 2026-11-12). Remaining: TST-015.1.4, wiring the UI into criteria 3 and 5, then the final rating.
- **Self-rating (interim):** 8/10, proud: yes for what landed. Gaps:
  - criteria 3 and 5 haven't run against the real UI markup, only against synthetic HTML written to D8 and D9;
  - the report's own `blurred` cell isn't cross-checked, only the API's.

### TST-015.1, continued (QA, #216; interim: .1.10 and .1.11)

- **Why:** the runner tests assumed the UI was absent, so they failed the pre-push gate of API-001.4's rework (#241, diagnosis on #214). Criterion 5 also read only `/` (a shell) and the review queue, so an adult row that isn't queued was never seen (`NO_ADULT_THUMB`).
- **.1.11:** criterion 5's HTML is `/ui/latest` plus every review and errors page. Criterion 4 scans the headers and body of every UI route, and a route not served fails it `NOT_AVAILABLE`.
  - **TST-015.D7** (lead on #216, provisional): the dashboard shows only the newest rows (API-001.D1). So the HTML half checks every adult thumbnail that is served, plus at least one when adult rows exist. "Every adult row blurred" rests on the `/api/files` `blurred` flag, checked on every row.
- **.1.10:** the runner tests build each UI scenario explicitly. A fixture gives `create_app` an empty router in place of API-001.4's `ui_router`, then either serves nothing there or mounts a synthetic stand-in serving the D8/D9 markup from API-001.1's views. FastAPI wraps an included router as one route entry, so filtering routes by path afterwards doesn't work.
- **Tests:**
  - `tests/unit/gate/test_gate_4_checks.py`: 114 passed;
  - `tests/db/gate/test_gate_4_runner.py`: 19 passed.
  - These are the same 133, passing both on `main` (no UI) and with #241's `classifier/` mounted over the test container's (local check only, nothing copied into the tree).
  - With #241's real UI and no stand-in, the runner gives every criterion ok on the synthetic rows. This was a scratch check that isn't committed.
- **TST-015.1.5, final Results:** after #241 merges, the runner gets a run against the real UI on `main`, and then the final self-rating. RUN-021 (htmx) is cancelled by DOC-016, so nothing here waits on it any more.
- **Reviews:** PR #247 (.1.10, .1.11) passed the reviewer and the privacy auditor on round 1 and merged. Its review notes became .1.12 and the wording fix above.

### TST-015.1, final (QA, #216, after #241 merged)

- **On the real UI:** with API-001.4 on `main` (#241), the runner runs against its own routes and markup, with no stand-in (.1.4). On the synthetic seed, every criterion is ok:
  - more than one `/api/files` page;
  - an adult row that is the newest and isn't queued;
  - a review row, an unsorted row and an error row;
  - a row with a planted path, duplicate path and raw name.

  The adult row's real `img.thumb` on `/ui/latest` carries `data-blur="1"`, and `main --detail` exits 0 with the verdict lines only.
- **Both UI scenarios stay pinned (.1.10):** the UI absent gives criteria 3, 4 and 5 `NOT_AVAILABLE`; the synthetic D8/D9 stand-in keeps its negatives (an unblurred adult thumbnail, a path on a fragment, each of the seven UI routes missing).
- **Tests:**
  - `tests/unit/gate/test_gate_4_checks.py`: 114 passed (unit, the acceptance test);
  - `tests/db/gate/test_gate_4_runner.py`: 24 passed (db);
  - `make test`: 2912 passed, 48 deselected;
  - lint: ruff clean.
  - No `gpu` run: no models or prompts were touched. The real gate (`make gate-4`) is G1's, the human's session, and was not run.
- **Privacy:** every plant is proved held (in the ledger) and served (no `NOT_SERVED`) before its absence is asserted. `--detail` prints short hashes and fixed codes only (TST-015.D3). `repr=False` is on every `LedgerRow` path, name, category and branch field and on every `Served` content field. The stand-in is test code over synthetic rows only.
- **Status:** DONE. The gate is ready for G1's whole-folder run.
- **Self-rating:** 9/10, proud: yes. A fresh read of the final diff and the runs against the real UI. Remaining gaps:
  - criterion 5's HTML half sees only the adult rows the dashboard shows (the newest 20, plus queued and error rows). Every row is covered through the `/api/files` `blurred` flag instead (TST-015.D7, provisional, for the human);
  - the report's own adult marking isn't cross-checked against `is_adult`; the report carries no thumbnail (criterion 6), so nothing there can be unblurred.

---

## TST-016 — Requirement (DESIGN.md m5, 2026-11-15)

- **Objective:** Measure gate 5: "0 sensitive values in 500 names".
- **Details:**
  - **the 500 names are synthetic** (the human's answer 4): seeded sensitive values planted in synthetic source names and in recorded synthetic captions;
  - they are rendered through the real templates and the real name node, as gate 2 did for sanitize;
  - the check looks for every seeded value in every name;
  - **A second, box-only section** (DOC-020.D2): every name in the git-ignored `fixtures/names_local.txt` (the human's own file names, extension included; `names_local.example.txt` holds synthetic placeholders) is rendered through the sanitize rules plus the `keep-original` and `descriptive` templates, with a synthetic caption, and the check is that no `sanitize.yaml` literal or regex value survives. It runs only in the gate tier (`make gate-5` from the main checkout), so the default tiers and worktrees never read it. A missing file fails that section with a fixed message naming it, as `labels.csv` does (CLAUDE.md §3: never skip). It adds one verdict line and nothing else: no count, no name, no example. No name is ever printed, logged or repr'd. The line is **informational** (the human, TST-016.D2), read at G1 next to the readability spot-check; §11's criterion is unchanged.
- **Constraint:**
  - the public output is a verdict plus the criterion's own synthetic count (TST-016.D1);
  - `--detail` stays on the box;
  - the readability spot-check at G1 is the human's, on a real dry run, box-only;
  - the `make gate-5` rule is human-side;
  - the stub's criterion text, which still says the names come from real images, is reworded to answer 4.
- **Implements:** §11 (M5 gate); the human's answer 4.

## TST-016 — Confirmed reading

- **TST-016.D2 — the box-only real-name section is informational** (the human, 2026-11-15): one more verdict line in `make gate-5`'s output, read at G1 next to the readability spot-check. The published §11 criterion stays 0 sensitive values in 500 synthetic names, and DESIGN doesn't change.
- **TST-016.D1 — the public output** (lead, 2026-11-15, confirmed by the human, 2026-11-15): a verdict and the synthetic count, as gate 2's summary line (TST-005.D8).

## TST-016 — Tasks

- [x] TST-016.1 (PRs #272, #289; hashes per subtask) — `scripts/gate_5.py` and its unit tests · #263 · QA · acceptance: `tests/unit/gate/test_gate_5_checks.py` (the real run is `make gate-5`)
  - [x] TST-016.1.1 (8d026bf) — the 500-row draw (seeds in the synthetic path and the recorded synthetic caption, built in memory only), held-before-absent, the normalized matcher against every name (TST-016.D5), the public line (TST-016.D1), the verdict (TST-016.D3), the criterion reworded to answer 4
  - [x] TST-016.1.2 (824971a) — the box-only real-name section over `fixtures/names_local.txt` (DOC-020.D2, TST-016.D2, D4)
  - [x] TST-016.1.3 (PR #289, f497af7) — the runner: the real caption node (replayed captions) and name node on a fresh `db-test` schema (after #255 and #260; follow-up PR)
    - [x] TST-016.1.3.1 (cee269a) — #272 review findings 1 and 2: the .1.2 hash tick, the symlink test's target inside `tmp_path`
    - [x] TST-016.1.3.2 (434ef85) — the runner: `measure()` over a fresh migrated schema, synthetic working copies, one synthetic topic category per template, the replayed caption transport, the real caption and name nodes
    - [x] TST-016.1.3.3 (ce06e2d) — the db runner test (clean run, planted leak) and the unit tests (transport keying, no local value in committed replay data)
    - [x] TST-016.1.3.4 — the Results entry
    - [x] TST-016.1.3.5 (b8070f8) — #289 review finding 1: the replay routes on the presence of `images`, not on the model name
    - [x] TST-016.1.3.6 (cff81ac) — #289 review finding 2: the transport records the answered row indices, and the runner fails unless all 500 were served exactly once

## TST-016 — Results

### TST-016.1.1 and .1.2 (QA, 2026-11-15; first PR of #263)

- **Tests:** `tests/unit/gate/test_gate_5_checks.py` 44 passed; `tests/unit/gate` + `tests/devtools` 820 passed; pre-push default tiers 3076 passed, 48 deselected. No gpu tier (nothing in `models/` or `prompts/`). The real `make gate-5` was not run (G1 is the human's).
- **Decisions applied:** TST-016.D3 (the real-name line never changes the exit code), D4 (the entity rule runs in the real-name section), D5 (normalized matcher, every seed against every name). Local `literal` values are held in memory only, with a test that the draw writes nothing and that the committed replay data holds no planted value (the lead's approval).
- **Found while building:** a regex match taken on the whole raw name runs into the extension, so its probe could never match a rendering. Probes are now taken on the name with its image extension split off, as `sanitize_name` does, and a per-kind test pins it.
- **Status:** DONE for .1.1 and .1.2. `main()` fails with fixed text until .1.3 wires the runner.
- **Self-rating:** 8/10, proud: yes. Gaps: (1) the synthetic section is measured in unit tests only through a stand-in for the caption and name nodes, and the real nodes come in .1.3; (2) the matcher allows a separator to vanish, so a very short local `literal` value can false-FAIL a run (it fails safe, and `--detail` shows which seed); (3) the real-name rendering's R-SAN-7 re-run uses literal, regex and entity, and .1.3 aligns it with the callable NAME-002.1's node actually injects.

### TST-016.1.3 (QA, 2026-12-03; follow-up PR of #263)

- **Tests:** `tests/unit/gate/test_gate_5_checks.py` 50 passed (the acceptance test); `tests/db/gate/test_gate_5_runner.py` 6 passed, in this desk's own compose project. The pre-push default tiers run at push. No gpu tier (nothing in `models/` or `prompts/`). The real `make gate-5` was not run: it needs Ollama and the GPU, and the lead has not given a go.
- **What it does:** `measure()` builds a fresh migrated schema and a temp results tree, writes 500 synthetic working copies, seeds the ledger at `classified` (one synthetic topic category per template, pinned through `template_assignments`), runs the real caption node and then the real name node, and judges the proposed names. The captions come from an in-script transport that decodes the working copy's colour and answers with that row's synthetic caption, built in memory only. The entity rule goes to live Ollama, or to a test's transport.
- **Decisions applied:** the lead's answers 1 to 3 on #263 (provisional; **confirmed by the human**, 2026-12-08). The interface posted on #263 holds: `python scripts/gate_5.py [--detail]`, `db-test` only, no `APP_DB_DSN`, no Makefile change.
- **Found while building:** the draw planted four-word phone numbers in `subject`, and the caption client accepts one to three words (R-CAP-1), so 9 of 500 rows went unanswered and the run failed with "did not make 500 names". The draw now uses the one- and two-word phone forms for a subject plant. No other draw moved.
- **Review findings from #272:** 1 and 2 fixed in .1.3.1. Finding 3 (a very short local `literal` can false-FAIL through the separator-tolerant matcher) is still open for the real run at G1. Real-name rendering already matches the name node's re-run (`sanitize_text` with `FILENAME`, all rules, the same entity callable).
- **#289 review (lead):** finding 1 fixed in .1.3.5 (route on `images`); finding 2 fixed in .1.3.6 (`check_served`: all 500 captions served exactly once, else a fixed-text run error; unit 52 and db 7 passed). Finding 3 (compare the planted-value test against the real `sanitize.yaml` by hash) is left out: optional, and the real file is the lead's at G1.
- **Status:** DONE_WITH_CONCERNS. Concern: the real run is unmeasured (low, needs the lead's go for the GPU; follow-up is the lead's `make gate-5` at G1).
- **Self-rating:** 8/10, proud: yes. Gaps: (1) no real run yet, so the live entity path and the real `sanitize.yaml` are untested; (2) the replay is keyed on a colour code of the row index, not on a hash (a hash can't survive the JPEG the node sends); (3) the db tests take about 2.5 minutes, because each full run seeds 500 rows.

---

## TST-017 — Requirement (human, 2026-12-02)

- **Objective:** overlapping test runs in one compose project must not fail each other through the shared run lock.
- **Details:** the run lock (DB-007.D1) is a session-level advisory lock on one fixed key, so it is database-wide. Two `pytest` processes in one project share `db-test`, so a test that calls `run(...)` can get `RunLockedError` from the other run. Seen in the main checkout on 2026-12-02: a lead pre-push overlapped another session's run, and `main` was in fact green. Desk worktrees each have their own project (RUN-002.D2), so the exposure is any two runs in one checkout.
- **Constraint:** never skip or retry to green; changes outside QA's paths go through their owners or the human. The rule side (which agents may run tests in the main checkout) is the human's: per the human's request of 2026-12-02, every agent except the lead works on its own branch, worktree and test database (RUN-023.D1, human-side PR #286).
- **Implements:** CLAUDE.md §3, RUN-002.D2.

## TST-017 — Confirmed reading

- **TST-017.D1 — the approach is the QA desk's proposal** (lead, 2026-12-02): the plan names it before any code (per-session lock key or database in the shared fixtures, per-invocation project for main-checkout runs, or a fail-fast guard), with the lead's approval on #283.

## TST-017 — Plan

- **QA (TST-017.1):** a regression test that shows the collision on today's code, then the fix.

## TST-017 — Tasks

- [x] TST-017.1 (PR #292, 5e84255) — Stop overlapping test runs in one project from colliding on the run lock · #283 · QA · acceptance: `tests/db/test_run_lock_isolation.py` (moved from `tests/devtools/`: that directory is the `unit` tier, and the tier audit refuses a database in it)
  - [x] TST-017.1.1 — `private_database()` in `tests/db/db_support.py`; `migrated_schema`, `migrated_db` and the runs-migration lock tests build their schema inside it · 0c0f4c4
  - [x] TST-017.1.2 — the acceptance test, and Results · this commit

## TST-017 — Results

### TST-017.1 (QA, #283)

- **Cause:** the run lock is an advisory lock, and Postgres scopes those to the database, not the schema. The fixtures isolated by schema, so two pytest runs on one `db-test` shared one lock.
- **Fix (TST-017.D2):** `private_database()` (`tests/db/db_support.py`) creates `fs_<uuid>` and drops it with `force` on exit. `migrated_schema`, `migrated_db` and the lock tests in `test_runs_migration.py` build their schema inside one. Signatures and the DSN's schema layout are unchanged, so the gate scripts and other callers need no edit. `classifier/db/`, the Makefile and the hooks are untouched.
- **Acceptance path moved (TST-017.D3):** `tests/db/test_run_lock_isolation.py`, not `tests/devtools/`. `devtools/` is the `unit` tier and the tier audit refuses a database there; mapping it to `db` would reclassify the audit's own tests.
- **Acceptance test:** 4 tests, tier `db`, no skip. With the old fixtures put back, the two that run against a lock held on the shared database fail (`RunLockedError`; one database for two fixtures); with the fix all pass.
- **Tests:** `make test` 3316 passed (3312 before, plus 4 new). `make lint` clean. No gpu, gate or Ollama run.
- **Timing:** `make test` 303.3 s before, 310.8 s after (+2.5%, one `create database` per module and session).
- **Leftover databases (TST-017.D4, provisional, lead):** no sweep at startup, since it could drop a database another live run is using. After a killed run, drop one by hand with `drop database "fs_<uuid>" with (force)`, or take the project's `db-test` down (it is throwaway, on tmpfs). **Confirmed by the human** (2026-12-08).
- **Status:** DONE once the Reviewer and Privacy auditor verdicts are in.
- **Self-rating:** 9/10, proud: yes. The gap is that the other `db`-tier modules that make their own schema on the shared database (`tests/db/ledger/test_*_migration.py`, the CLI tests) still share it; none of them takes the run lock or calls `run(...)`, so they cannot collide on it.
- **Reviewer / Privacy auditor:** APPROVE (full `reviewer`) / PASS, at `5e84255` (lead, on PR #292). Merged.

### TST-016 — the lead's pre-G1 `make gate-5` run (2026-12-03)

- One run on `main` (35fd68e), in the QA desk's own project, the only gpu run on the box; about 20 minutes.
- **Result: FAIL, before the criterion was measured.** Many synthetic rows didn't reach `proposed` (`name_unstable`, and a few `sanitize_entity_unavailable`), so the runner stopped at "did not make 500 names". Nothing was changed. Filed as NAME-003 (#295) and SAN-005 (#296). The real-name line was the expected missing-file line in a worktree (TST-016.D3; it never sets the exit code).
- #272 finding 3 could not show, since no residue check ran. G1 re-runs `make gate-5` after NAME-003 (and SAN-005) merge.
- **TST-016 status:** the runner (TST-016.1) is done and its Results above stand (DONE_WITH_CONCERNS: the real run unmeasured). The requirement stays **in progress** until G1 re-runs `make gate-5` after NAME-003 and SAN-005 merge.

### TST-016 — the QA desk's pre-G1 `make gate-5` check (2026-12-04)

- One run on `main` (`bc0774a`), in the QA desk's own project, the only gpu run on the box; about 19 minutes. Nothing was changed.
- **Result: FAIL, before the criterion was measured.** NAME-003 holds live: no `name_unstable` and no `sanitize_entity_unavailable` rows. A few synthetic rows ended `sanitize_entity_cut_off` (one in the caption node, the rest in the name node), so the runner stopped at "did not make 500 names" again. The real-name line was the expected missing-file line in a worktree (TST-016.D3).
- **Cause (on #263, synthetic strings only, one short live check):** not long input. Every input was far below the SAN-005.2 bound. The entity model loops on a repeated item until it reaches `num_predict`. Filed into SAN-006 (#308, now M5); the fix is option (a), SAN-006.D2.
- **Next:** the QA desk re-runs `make gate-5` on the lead's go after SAN-006 merges. The G1 run itself is the lead's, from the main checkout, so the box-only real-name line is measured (DOC-020.D2).

### TST-016 — G1 `make gate-5` (lead, 2026-12-05, from the main checkout)

- One run on `main` (`3f0d301`), with every M5 issue closed, the only gpu run on the box. It ran long on a shared GPU; the lead's shell was stopped by low memory, but the gate's container ran to its end and its output was captured.
- **Result: PASS.** Per criterion (DESIGN §11 row 5): 0 sensitive values in 500 synthetic names with seeded sensitive values: **PASS**. The box-only real-name line (informational, DOC-020.D2): **ok**. The readability spot-check of a real dry run is the human's, at G1.
- Gate 2, re-run after SAN-006 (QA desk, 2026-12-05): **PASS** on every criterion.
- **TST-016 status:** done.

---

## TST-018 — Requirement (lead, from the pre-G1 gate-5 check, 2026-12-05)

- **Objective:** gate 5 judges the text the name node derives, not the extension it appends, so the criterion can't false-FAIL.
- **Details:** the pre-G1 check on `9134ae0` (#263) measured the criterion for the first time and FAILed. The QA desk found that `residues()` searched the whole proposed file name, extension included, with a probe that has no word boundary, so a seeded value could match inside the letters of the appended extension (#272 finding 3).
- **Constraint:** the criterion (0 sensitive values in 500 synthetic names), the seeds, the matcher, thresholds and model tags don't change. Box-only values stay off GitHub.
- **Implements:** DESIGN §11 gate 5; TST-016.D5.

## TST-018 — Confirmed reading

- **TST-018.D1 — judge the stem, minus an allow-listed extension only** (lead, 2026-12-05; a clear bug fix in the gate runner, listed for the human). `files.ext` is copied from the source suffix at ingest, but a row is only named when that suffix is one of the fixed `IMAGE_EXTENSIONS`. So the extension can't carry content. `judged_stem()` drops a final suffix only when it is in that set, and any other suffix stays judged (the check fails safe). A unit test pins the ingest side. **Confirmed by the human** (2026-12-08).

## TST-018 — Tasks

- [x] TST-018.1 — Judge gate 5's residues on the proposed stem, not the extension · #314 · QA · acceptance: `tests/unit/gate/test_gate_5_checks.py` · PR #315 (`b3f4df4`, `01bfd5d`, `ae06757`)

## TST-018 — Results

### TST-018.1 (QA, 2026-12-05; #314)

- **Cause (from #263):** the pre-G1 `make gate-5` on `9134ae0` measured the criterion and FAILed. `residues()` searched the whole proposed file name, extension included, and the probe has no word boundary, so a seeded value could match inside the letters of the extension the name node appends (#272 finding 3). A run with a perfect stand-in entity model (the real runner and nodes on `db-test`, no GPU) showed the FAIL comes from that path.
- **Where the extension comes from (checked before the fix, listed for the human):** the name node appends `files.ext` (`classifier/graph/name.py`). Ingest **copies it from the source file's suffix**, lowercased (`classifier/graph/ingest.py`, `_row`); it is not mapped from the detected format. But `discover()` queues a file only when that suffix is in the fixed allow-list `IMAGE_EXTENSIONS` (`classifier/graph/ingest_files.py`); any other is skipped and never named. So a named row's extension is one of a fixed set and carries no text. The lead's ruling on #314 (TST-018.D1): such an extension can't carry content.
- **Fix:** `judged_stem()` in `scripts/gate_5.py` drops a final suffix only when it is in `IMAGE_EXTENSIONS`, and `residues()` judges that stem. Any other suffix stays judged, so the check fails safe. The criterion, seeds, matcher, thresholds and model tags are unchanged; no word-boundary rule.
- **Tests (unit tier, `tests/unit/gate/test_gate_5_checks.py`, synthetic values only):** a coined short value inside an allow-listed extension is not a residue, the same value in the stem is, a suffix outside the allow-list stays judged, only the final allow-listed suffix is dropped, and a pinning test of ingest (read only): coined, content-bearing suffixes are skipped by `discover()`, and an allow-listed one gets `ext` from the fixed set. Two of the new cases fail on the old matcher. `tests/unit/gate/` 356 passed; `tests/devtools/` (the tier audit) 483 passed; `make lint` clean. Box-only, no GPU: the same perfect-stand-in run on `db-test` now passes gate 5 (it FAILed before the fix). No gpu or live gate run.
- **Next:** a plain `make gate-5` on the lead's go after this merges shows whether real entity misses remain behind the false FAIL.
- **Status:** DONE once the Reviewer and Privacy auditor verdicts are in.
- **Self-rating:** 9/10, proud: yes. The gap: the live run's own residues are not re-judged here (that needs the GPU), so the fix is proven on the stand-in run and the unit tests only.
- **Lead, at merge (PR #315, 2026-12-05):** pre-push default tiers 3450, acceptance 63. Reviewer / Privacy auditor: APPROVE (full `reviewer`, plus journal-only re-reviews) / PASS at `ae06757` (after FAILs at `b3f4df4` and `01bfd5d` on wording that described box-only values; the Cause line now describes the code path only). The G1 `make gate-5` that followed passed. TST-018 is done.

---

## TST-019 — Requirement (lead, from two pre-push failures, 2026-12-12)

- **Objective:** `tests/db/ledger/test_runs_migration.py::test_the_lock_drops_when_the_holder_closes` passes reliably under load.
- **Details:**
  - It failed once in the lead's docs pre-push (2026-12-10) and once in the human's session's pre-push (2026-12-12), and passed on the retry both times. Both pushes were docs-only.
  - The test closes and invalidates the holder's connection, then asserts at once that another connection gets the advisory run lock.
  - Under load, Postgres may not have ended the holder's backend yet, so the lock is still held for a moment.
- **Constraint:** don't skip the test or weaken what it proves (the lock drops when the holder's session ends). No change to the run-lock code unless the desk finds a real bug.
- **Implements:** the run lock's test (DB-007), CLAUDE.md §3 (no skip to green).

## TST-019 — Confirmed reading

- **TST-019.D1 — wait, bounded** (lead, 2026-12-12, provisional): the test retries `try_run_lock(other)` for a short, bounded time (a few seconds, polling), and fails with a fixed message if the lock never drops. It never skips. If the desk finds a cause other than backend teardown lag, it reports it on the issue first.

## TST-019 — Tasks

- [x] TST-019.1 (7406691) — Make the lock-drop test wait, bounded, for the holder's session to end (TST-019.D1) · #331 · QA · acceptance: `tests/db/ledger/test_runs_migration.py`

## TST-019 — Results

### TST-019.1 (QA, 2026-12-12; #331)

- **Cause (as the issue said):** `holder.invalidate()` ends the client side at once, but Postgres frees a session's advisory locks only when its backend process exits, a moment later. The immediate `try_run_lock(other)` raced that exit. No run-lock bug; `classifier/db/` is unchanged.
- **TST-019.D1, refined (lead's go on #331):** the test reads the holder's `pg_backend_pid()` before closing it, waits until that pid leaves `pg_stat_activity` (polled every 50 ms, up to 5 s, then a fixed failure message), and then asserts `try_run_lock(other)` **once, with no retry**. So a lock that outlives its session still fails the test, which a retried lock call could not tell apart from teardown lag.
- **Found while building:** `pg_stat_activity` is cached for the rest of a transaction, and `other` is in one, so a first look taken before the exit never changed and the first version of the wait timed out (2 of 1000 in the repeat runs). The wait now runs `pg_stat_clear_snapshot()` before every look.
- **Tests:** the one test repeated 200 times per pytest run (a scratch parametrize plugin, not committed): the old test failed 3 of 600 on an otherwise idle box, always on the final lock check; the new test passed 1000 of 1000. The acceptance module 64 passed; the pre-push default tiers 3491 passed, 69 deselected; `make lint` clean. No skip, no retry plugin, no gpu run.
- **Status:** DONE once the Reviewer and Privacy auditor verdicts are in.
- **Self-rating:** 9/10, proud: yes. The gap: the flake was reproduced on an idle box, not under the pre-push load that showed it, so the 5 s bound is a judgment, not a measurement under load.
- **Lead, at merge (PR #334, 2026-12-12):** Reviewer / Privacy auditor: APPROVE (full `reviewer`) / PASS. Merged. TST-019 is done.

## TST-020 — Requirement (lead, from DOC-027, 2026-12-15)

- **Objective:** gate 5's synthetic draw exercises the DOC-027 paths, so its 0-residual criterion still means something after them.
- **Details:** the draw adds thin names the fill completes (from the visual fields and from `original_sanitized`), cleared rows with a `{reference}`, and seeded `literal` and `regex` values placed in the reference, the visual fields and the original name.
- **Constraint:** the §11 criterion is unchanged (0 sensitive values in 500 names). Synthetic only; the public output stays TST-016.D1's verdict and synthetic count.
- **Implements:** DESIGN §11 (gate 5), R-SAN-10, R-NAME-14.

## TST-020 — Confirmed reading

- **TST-020.D2 — the draw as applied** (lead, on #356, provisional): no `entity`-class value is planted in a cleared row's reference, so every seeded value in the draw counts and nothing is excluded. Blocked rows get gate-only `sanitize_log` path redactions so `cleared()` refuses them, and a coverage proof makes a run that missed a path fail with fixed text instead of passing.
- **TST-020.D1 — what "sensitive values" covers** (lead, provisional; the reviewer's point on PR #348): every seeded `literal` and `regex` value anywhere in the name counts. An `entity`-class name in a cleared file's `{reference}` is outside the count: the human accepted that fail-open (R-SAN-10, DOC-027.D5).

## TST-020 — Tasks

- [x] TST-020.1 — Gate 5's synthetic draw covers the fill and cleared-file references · #356 · QA · acceptance: `scripts/gate_5.py` · depends on NAME-008.2
  - [x] TST-020.1.1 (7a65e1d) — The draw covers DOC-027's paths, with the coverage proof
  - [x] TST-020.1.2 (3461d9a) — Fill words that double as no given name or place
  - [x] TST-020.1.3 (892bb2b) — Thin-visual rows in five shapes, four with no seed (DOC-030); a literal seed kept beside the marker colour
  - [x] TST-020.1.4 (724d14b) — The visual fields draw only words the per-word tally never saw tagged (the human's ruling on #356, option A)
  - [x] TST-020.1.5 (a7409f5) — A missing marker is reported per shape, not failed; only "no thin row filled at all" still fails (DOC-032)
  - [x] TST-020.1.6 (5c12877) — The seeded shape's marker is its clothing word, first in the fill order (NAME-010.D1)
  - [x] TST-020.1.7 (43a7a96) — The db runner's fake detector tags a seeded name's word sent alone; a pinning test keeps DOC-030.D2's gap a gate FAIL

## TST-020 — Results

### TST-020.1 (QA, 2026-12-29; #356)

- **What changed:** gate 5's synthetic draw covers DOC-027's paths:
  - the R-NAME-14 fill from the visual fields and from `original_sanitized`;
  - cleared rows whose `{reference}` reaches the name, and blocked rows whose reference doesn't;
  - seeded `literal` and `regex` values in `reference` and in `colors`, `clothing` and `setting`.
  The criterion is unchanged: 0 sensitive values in 500 names, with every seeded value counting (TST-020.D1). No entity-class value goes in a cleared row's reference (TST-020.D2).
- **What #356's live checks found** (synthetic strings only; the per-word results are in the local job log):
  - The entity model tags plain fill words joined as one name. That led to DOC-029, the fill checked word by word.
  - At the caption node, it tags plain words standing together in a visual field. That led to DOC-030, whole field and then words.
  - The same word can be tagged in one call and not in the next, alone or beside other words. That held under the example's entity rule and under the gate's own rules (tally 2).
- **The draw:**
  - The thin-visual rows take five shapes: the seeded one, which keeps a literal beside a colour in `colors`, and four with no seed (two colours, one colour, two clothing words, two setting words).
  - The visual words are only those the per-word tally never saw tagged alone (TST-020.1.4).
  - The seeded marker is the clothing word, first in the fill order (NAME-010.D1, TST-020.1.6).
- **The coverage check (DOC-032, provisional):**
  - These still fail: a leak; a cleared row's reference missing, or shown on another row; and a fill source with no thin row filled at all.
  - A missing marker is reported per shape, split into recorded `entity` redaction and no recorded redaction, and doesn't fail (TST-020.1.5).
- **The accepted gap:**
  - The gate never draws a word the entity rule tags alone.
  - The tally is a sample of a model that varies, not a proof, so a run can lose markers. The report shows those losses, and the human's review of real names decides for now (DOC-032.D3).
- **Tests:**
  - `tests/unit/gate/` 387 passed on the merged tree, and ruff is clean.
  - `make gate-5` on `5c12877` passed: 0 residual seeded values in 500 synthetic names, and no shape without a kept marker. The losses were explained by a recorded entity redaction except two-colours, whose 4 losses had none.
  - The first pre-push on `dcb0711` failed 4 gate-5 db runner tests, which hadn't run since SAN-011.1 merged in. The trace on #356, on the db runner's synthetic draw only, showed every seed that reached its own name was a multi-word fictional name in a visual field: DOC-030's whole-field call tagged it, no word alone was tagged, and the fill (one word per call, DOC-029) carried it into the name. Their fake detector finds a name only whole, while the live model tags a name's words alone.
  - TST-020.1.7 makes the fake tag a seeded name's word sent alone, and nothing broader. A pinning test keeps the old detector and asserts the gate reports the residue and fails (DOC-030.D2). The seeds, the rows, the draw and the residue check are unchanged.
  - `tests/db/gate/` and `tests/unit/gate/` 423 passed; ruff clean. The pre-push counts go in the PR.
- **Status:** DONE_WITH_CONCERNS once the Reviewer and Privacy auditor verdicts are in. The concern is medium: the fill markers aren't a stable measure of the fill, because the live entity model varies per call. Gate 5 now reports them rather than judging them, and the human's review decides (DOC-032.D4 re-opens this after that review).
- **Self-rating:** 8/10, proud: yes.
  - The gap: the "recorded" split matches a span of the raw synthetic text. A tag across a placeholder left by a literal or regex rule isn't matched, so it counts as "no recorded redaction".
  - The name node's per-word losses aren't logged, so the report can't tell them from other losses.
- **Lead, at merge (PR #382, 2026-12-30):** pre-push on `43a7a96`: default tiers 4023 passed, 75 deselected; gate 5 as acceptance PASS. Reviewer / Privacy auditor: APPROVE_WITH_MINORS (full `reviewer`) / PASS (the first audit failed one PR-body line, a count from the synthetic trace; the lead reworded it and the re-audit passed). Merged as `2e58f51`. TST-020 is done.
