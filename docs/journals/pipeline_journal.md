# Pipeline and dry run — journal

**ID:** PIPE-001 (+ CLI-002, CLI-003, CLI-005) · **Systems:** PIPE, CLI (+ FOP, CLS) · **Type:** feature · **Status:** done (PIPE-001, CLI-002, CLI-003); CLI-005 proposed · **Milestone:** m1 (CLI-003: m2; CLI-005: m3) ·
**Issues:** #17 (PR #35), #18 (PR #38), #57 (CLI-003.1, PR #83), #100 (CLI-005.1) · **Branch:** `office/pixel-3a83` (PIPE-001.1), `office/pixel-9618` (CLI-002.1)

<!--
Rules: CLAUDE.md §1 (DOC-001). Public repo: never write image file names, captions,
references or host paths here. Use hashes.
-->

---

## PIPE-001 — Requirement (DESIGN.md M1, 2026-10-06)

- **Objective:** Build the batch graph skeleton that runs the pipeline's nodes in order over the ledger, with the ingest node wired in.
- **Details:**
  - A LangGraph graph of batch nodes (R-PIPE-1). Each node selects its files by ledger `status`, so a crashed run resumes where it stopped (P-4).
  - In M1 the only node is `ingest`. Later milestones add `sanitize → classify → caption → retrieve → name → fileops` in that order (DESIGN.md §3, C-7).
  - A `dry_run` flag runs every node except `fileops` (R-PIPE-2). In M1, `fileops` doesn't exist yet.
  - Each run returns summary counts per node.
- **Constraint:**
  - Nodes are idempotent: re-running a node on a file already past it is a no-op.
  - No model is loaded in M1.
- **Implements:** R-PIPE-1, R-PIPE-2 (partly, see PIPE-001.D1), P-4, DESIGN.md §3.

## PIPE-001 — Confirmed reading

- `langgraph>=0.6` is already a dependency. The CLI is a Typer app in `classifier/cli/__init__.py`, with `version` and `--version` (CLI-001).
- C-8 settles the conflict between per-file flow and per-stage batching: batch nodes with the ledger as checkpoint, and `fileops` per file.
- **PIPE-001.D1** — **In M1, a dry run ends at the last status a node set** (confirmed by the human, 2026-10-06, option 1 as recommended).
  - Rows stay at `queued` or `skipped`, and the CSV's proposed-output column stays empty. `proposed` starts once `name` exists (M5).
  - R-PIPE-2's "ends at status `proposed`" applies once there is an output to propose.
  - The rejected option, marking every ingested row `proposed` now, would make later nodes skip those rows, because nodes select by status.
- **PIPE-001.D2** — **On an `error` retry, each node overwrites its own columns (and nulls the ones it doesn't produce); the graph clears nothing downstream** (lead decision, 2026-10-06).
  - Selection is by status, so no node reads a downstream column before its owner has rewritten it. `ingest.py`'s `_RETRY` stays as it is.
  - Proof: a row seeded with downstream values, retried, then rewritten by a stand-in node.
- **PIPE-001.D3** — **`run` commits once per node; ingest never commits itself; a raising node rolls back only its own work** (lead decision, 2026-10-06).
  - A crash in node N+1 keeps node N's status checkpoint, and a resumed run selects by status (P-4).
  - Proof: a second node that raises, then a re-run that resumes from the ledger.

## PIPE-001 — Plan

1. `classifier/graph/`: the state type (run id, batch of hashes, counts), node registration in §3 order, a status-driven batch selector, and `run(config, dry_run)`.
2. Integration test: a folder of synthetic images. Run it twice. The second run selects nothing new and reports every file as skipped-known. The ledger row count is unchanged.

## PIPE-001 — Tasks

- [x] PIPE-001.1 — Batch graph skeleton with the ingest node and dry-run mode · #17 · acceptance: `tests/integration/test_dry_run_graph.py`
  - [x] PIPE-001.1.1 — Graph state, node registry in §3 order, dry-run plan and the status selector (unit tests) · c8f2be7
  - [x] PIPE-001.1.2 — `run`: the LangGraph graph, one commit per node (integration tests, own-schema fixture) · 550ed5f
  - [x] PIPE-001.1.3 — Results, self-rating and journal close-out · 4adcd46

## PIPE-001 — Results

### PIPE-001.1 (worker: pipeline)

- **Status:** DONE (commits c8f2be7, 550ed5f; this close-out follows).
- **Triage:** medium, solo, `classifier/graph/`: no schema, config or contract change.
- **Tests:**
  - unit: `tests/unit/graph/test_nodes.py`, 5 passed (registry, §3 order, dry-run plan, unknown node).
  - integration (acceptance): `tests/integration/test_dry_run_graph.py`, 8 passed. Covers the second run selecting nothing new, a dry run ending at `queued`/`skipped` (D1), no write under the source or results, the seeded-row retry (D2), the raising node and the resume (D3), and `select_by_status`.
  - `make test` (unit + db + integration): 258 passed. `make lint`: clean. No gpu tier: no model is loaded.
- **Self-rating:** 9/10, proud: yes. Gaps against the issue: `run` has no test for an empty node list, and `_build` returns an untyped compiled graph (`noqa: ANN202`). Neither affects the acceptance test or R-PIPE-1/2.
- **Review:** PR #35, merged as `9a2c8b1`, closing #17. Reviewer APPROVE (full, 4 minor), Privacy auditor PASS, at `4adcd46`; the verdict comment is on the PR. The minors were handled as follows:
  - the parent tick and hashes are filled in here;
  - `schema_support.py` becoming shared infrastructure is **TST-003**;
  - the bare `assert` and the `_build` annotation were carried to CLI-002.1 (#18);
  - the `nodes=` test seam and the `limit` parameter name were also carried to CLI-002.1 for the journal.
- **Deferred:**
  - A shared integration fixture for a private migrated schema is worth having: CLI-002.1 needs the same. It is kept in `tests/integration/schema_support.py` (not a conftest, per the lead). The lead may open a QA follow-up to move it into shared infrastructure.
  - R-PIPE-2's `proposed` status and the CSV's proposed-output column wait for `name` (M5), per PIPE-001.D1.
- **Notes (added by CLI-002.1.4):**
  - `run(config, *, dry_run, nodes=...)`: the `nodes=` parameter is a **test seam** (and a hook for later milestones). It defaults to `REGISTRY`; tests pass stand-in nodes through it.
  - `select_by_status(conn, status, limit=None)`: the selector's batch-size parameter is named `limit`.
  - The `_build` annotation gap in the self-rating above was closed by CLI-002.1.1.

---

## CLI-002 — Requirement (DESIGN.md M1, 2026-10-06)

- **Objective:** Add `classifier dry-run [--csv]`, which runs the pipeline over `source_root` without filing anything and reports what it saw.
- **Details:**
  - It loads the config (CFG-001), runs the root check (R-FOP-9), then runs the graph with `dry_run=True` (PIPE-001).
  - It prints counts: new, skipped-known, skipped (by reason), duplicates.
  - `--csv` writes `results_root/reports/dry-run-<run timestamp>.csv`. The columns are `source_hash`, `short_hash`, `source_path` (the container path; ING-001.D2, DOC-004.D3), `status`, `reason` and `proposed_output` (empty in M1, PIPE-001.D1).
  - The exit code is 0 on success, and non-zero on a config or root-check failure.
- **Constraint:**
  - Nothing is written under `source_root`. Under `results_root` it writes only `reports/`; the category folders don't exist before M7 (CLAUDE.md "Milestone gates").
  - Console output and logs carry hashes, not names.
- **Implements:** R-PIPE-2, DESIGN.md §7 (`dry-run [--csv]`), R-FOP-9.

## CLI-002 — Confirmed reading

- DESIGN.md §7 lists `dry-run [--csv]`.
- The `app` service runs `sleep infinity` "until M1 adds real commands" (RUN-001.D11). The command runs with `docker compose run --rm app classifier dry-run`. Changing the service's default command isn't needed in M1.
- The `test` profile has no `/source` mount (RUN-001.D6), so tests point the command at a temporary folder through the config.
- **CLI-002.D1** (lead decision, 2026-10-06): the CSV lists ledger rows, not per-run outcomes. Rows are every `files` row whose `source_path` lies under the scanned root, one per `source_hash`, ordered by `source_path`. `status` is the ledger status, `reason` is `files.error`, `proposed_output` is empty (PIPE-001.D1). Per-run outcomes go to the console counts only, from `IngestResult`, which stays unchanged because gate 1 depends on it. Files with no row (symlinks, unreadable files, ING-001.D6) are not in the CSV, and extra paths in `duplicate_paths` are not listed as separate rows.

## CLI-002 — Plan

1. Add the `dry-run` command to `classifier/cli/__init__.py`, calling `graph.run(config, dry_run=True)`, with a CSV writer.
2. Integration test: invoke it through Typer's `CliRunner` on a temporary folder of synthetic images, with a temporary `results_root`. Check the counts, the CSV header and rows, that nothing exists in `results_root` except `reports/`, and that a second invocation reports every file as skipped-known.

## CLI-002 — Tasks

- [x] CLI-002.1 — `classifier dry-run [--csv]` · #18 · acceptance: `tests/integration/test_dry_run_cli.py`
  - [x] CLI-002.1.1 — `RunResult.ingest` raises `TypeError` instead of `assert`; annotate `run._build` (PR #35 follow-up) · unit test `tests/unit/graph/test_state.py` · commit: 0ee1b3f
  - [x] CLI-002.1.2 — the `dry-run` command, the CSV writer and the integration test (.3 folded in) · `tests/integration/test_dry_run_cli.py` (7 tests) · commit: b79971c
  - ~~CLI-002.1.3~~ folded into CLI-002.1.2 (tests ship with their code, DOC-004.D1)
  - [x] CLI-002.1.4 — journal notes (`nodes=` seam, `limit`) and Results · commit: 58bbf27
  - [x] CLI-002.1.5 — PR #38 round 1: test the under-root filter and `prefix_for`, exclusive CSV open with a numeric suffix, `ValidationError` and `psycopg.Error` handled with fixed messages · commit: cbeaacf

## CLI-002 — Results

### CLI-002.1 (worker: pipeline)

- **Status:** DONE (commits 0ee1b3f, b79971c; round 1 fixes in CLI-002.1.5).
- **Triage:** medium, solo, `classifier/cli/` plus two small fixes in `classifier/graph/`: no schema, config or contract change (`IngestResult` unchanged).
- **Tests:**
  - unit: `tests/unit/graph/test_state.py`, 2 passed (the `TypeError` and the happy path).
  - integration (acceptance): `tests/integration/test_dry_run_cli.py`, 7 passed. Covers the console counts with no names or paths, the CSV header, rows, ordering and empty `proposed_output`, only `reports/` under `results_root` and nothing under the source, no `results_root` without `--csv`, a second run with every file skipped-known and no new ledger rows, a nested-roots failure (R-FOP-9) with a non-zero exit, and a missing config.
  - Round 1 (CLI-002.1.5): integration 10 passed (adds the sibling-prefix and unrelated-root exclusion, the validation error and the database error without echoed values); unit `tests/unit/cli/test_dry_run_report.py`, 7 passed (`prefix_for`, same-second CSV suffix).
  - `make test` (unit + db + integration): 286 passed. `make lint`: clean. No gpu tier or eval: no model or prompt is touched.
- **Self-rating:** 9/10, proud: yes. Remaining gap: no test for an unwritable `reports/`, which raises a plain OSError rather than a clean message. It doesn't affect the acceptance criteria.
- **Review:** PR #38, merged as `492e0c2`, closing #18. Round 1 at `58bbf27`: Reviewer REQUEST_CHANGES (1 major: no test of the under-root filter; 3 minor: same-second CSV overwrite, `ValidationError`/`psycopg.Error` tracebacks, and config errors printing the container roots, which was accepted under DOC-004.D3), Privacy auditor PASS. Round 2, scoped, at `cbeaacf`: APPROVE and PASS. The verdict comments are on the PR.
- **Deferred:**
  - A clean message for an unwritable `reports/`, as a follow-up if the lead wants it.
  - Per CLI-002.D1, the CSV omits symlinks and unreadable files (no ledger row) and extra `duplicate_paths`; the console counts cover them.

---

## CLI-003 — Requirement (DESIGN.md M2, 2026-10-07)

- **Objective:** Make `classifier dry-run` report the sanitize node.
- **Details:**
  - The console adds the sanitize counts (sanitized, errored by reason), with no names.
  - The CSV adds a `sanitized_name` column from `files.original_sanitized`.
  - The `source_path` column follows the human's answer to ING-001.D2.
- **Constraint:** Console output carries counts only. The CSV stays under `results_root/reports/` (DOC-004.D3).
- **Implements:** R-PIPE-2, §7, ING-001.D2.

## CLI-003 — Confirmed reading

- `classifier/cli/dry_run_report.py` writes the CLI-002 CSV, and `RunResult.counts` already holds each node's result by name.
- ING-001.D2 is answered (the human, 2026-10-07, option A; DOC-007.D1): the CSV keeps `source_path` beside the new `sanitized_name`. The console still prints counts only.

## CLI-003 — Tasks

- [x] CLI-003.1 — The sanitize counts and the sanitized name in the dry-run report · #57 · acceptance: `tests/integration/test_dry_run_cli.py`
  - [x] CLI-003.1.1 — the console prints `sanitized`, `sanitize errors` and one line per SAN-001.D17 reason, from `RunResult.sanitize` · `tests/integration/test_dry_run_cli.py` · commit: 723da8f
  - [x] CLI-003.1.2 — `sanitized_name` (`files.original_sanitized`) beside `source_path` in the CSV (ING-001.D2 option A, DOC-007.D1); the planted-name test · `tests/integration/test_dry_run_cli.py`, `tests/unit/cli/test_dry_run_report.py` · commit: 04d51c8
  - [x] CLI-003.1.3 — `SanitizeConfigError`, `WorkDirError` and the client's `OllamaError` exit 2 with fixed text, unchained (deferred from #56) · `tests/integration/test_dry_run_cli.py` (5 pre-flight cases and the linked `.work/`) · commit: adbfcea
  - [x] CLI-003.1.4 — Results · commit: 82de25a

## CLI-003 — Results

### CLI-003.1 (worker: pipeline)

- **Status:** DONE (commits 723da8f, 04d51c8, adbfcea).
- **Triage:** medium, solo, `classifier/cli/` only: no schema, config or graph-state change (`RunResult.sanitize` and `SanitizeResult` came with SAN-001.4, #81).
- **What changed:**
  - Console: `sanitized: n`, `sanitize errors: n`, then one `sanitize error, <reason>: n` line per SAN-001.D17 reason, sorted. Counts and fixed reasons only.
  - CSV: `sanitized_name` (`files.original_sanitized`) right after `source_path`, empty until the sanitize node sets it (ING-001.D2 option A, DOC-007.D1). It stays under `results_root/reports/` (DOC-004.D3).
  - Errors: `SanitizeConfigError` and `WorkDirError` print `error: <message>` (fixed text naming the key; the rules-file path at most, approved on #57 like the config path in CFG-002), and the pre-flight `OllamaError` prints fixed text. All exit 2, `from None`, with no traceback.
- **Tests:**
  - integration (acceptance): `tests/integration/test_dry_run_cli.py`, 18 passed: the sanitize counts; a failed thumbnail printing only `sanitize_thumbnail_failed` while its exception's made-up secret stays out of stdout and stderr; a made-up name planted in a folder and a file name, which reaches only the CSV's `source_path` column (never `sanitized_name`, which shows the literal rule's replacement), with the report under `reports/`; five pre-flight cases (missing rules file, missing `SANITIZE_LOG_KEY`, `ocr: true`, `backend: claude`, an entity rule without `OLLAMA_HOST`), each exit 2 with only `error:` on stderr, nothing under `results_root` and no row left `sanitized`; and a `.work/` linked elsewhere exits 2 with nothing written there.
  - unit: `tests/unit/cli/test_dry_run_report.py` and the rest of `tests/unit/cli/`, 15 passed (adds the column's position and its empty value for a null name).
  - `make test` (unit + db + integration): 1037 passed, 24 deselected. `make lint`: clean. No gpu tier or eval: no model, prompt or threshold is touched.
  - The commit bodies overstate the per-file counts by one or two (they read 13/12, 14/13 and 20). The counts measured per stage are 11 integration and 14 unit (CLI-003.1.1), 12 and 15 (CLI-003.1.2), and 18 integration (CLI-003.1.3). The commits weren't reworded, because the task lines above cite their hashes.
- **Self-rating:** 9/10, proud: yes. Gap: the tests check that a failure exits 2 through `SystemExit` with no traceback in the output, but not the exception's suppressed context itself; the code raises `from None` like CFG-002. Any `OllamaError` that reached the CLI would get the pre-flight message, but per-file Ollama failures become `sanitize_entity_unavailable` inside the node (SAN-001.D17), so only `from_env` can reach the CLI.
- **Review (lead):** PR #83, merged as `b7a7d37`, closing #57. Reviewer APPROVE (3 minor: commit-body counts, this hash, one fixed `OllamaError` message) and Privacy auditor PASS (exhaustive), at `82de25a`. The verdict comment is on the PR. The auditor's leftover `OSError` tracebacks (paths of results or rules only) are item 7 of SAN-003.
- **Deferred:** none.

---

## CLI-005 — Requirement (DESIGN.md M3, 2026-10-12)

- **Objective:** Make `classifier dry-run` report the classify node.
- **Details:**
  - **Console:** the classify counts (classified, unsorted, no topic, adult, errors), after ingest's and sanitize's. These are local only.
  - **CSV:** new columns `format`, `topic`, `branch`, `needs_review`, `review_reason` and `proposed_folder` (FOP-002.1's layout), beside the existing ones.
- **Constraint:**
  - The CSV stays under `results_root/reports/`, on the box (ING-001.D2).
  - The console never prints `source_path` or a name; it keeps hashes and counts.
  - Errors are fixed text and exit 2 (CLI-003).
- **Implements:** R-PIPE-2, R-CLS-5, DESIGN §7.

## CLI-005 — Confirmed reading

- `classifier/cli/dry_run_report.py` writes the console summary and the CSV (CLI-002, CLI-003).
- **CLI-005.D1** — **`proposed_folder` is computed, not stored** (lead, 2026-10-12). The CLI derives it from the row with FOP-002.1's function. `files.proposed_path` stays the `name` node's to write (M5), since it holds the full path including the name.

## CLI-005 — Tasks

- [x] CLI-005.1 — `dry-run` reports classify: console counts and the CSV's classify columns · #100 · acceptance: `tests/integration/test_dry_run_cli.py`
  - [x] CLI-005.1.1 — the report module: `LedgerRow` as a frozen dataclass with `repr=False`, the classify columns, `folder_resolver` (FOP-002.1's `result_folder`), `surrogateescape` CSV; `topic_chain` made public in `fileops/folders.py`
  - [x] CLI-005.1.2 — the console counts and the M3 dry run in the CLI; the console contract pinned in a test
  - [x] CLI-005.1.3 — Results
  - [x] CLI-005.1.4 — review fixes: the report is encoded in memory before the file is created (a raw write failure leaves the partial file, see CLI-005.1.5); a CLI-level lone-surrogate test; the unknown-format/removed-topic folder test
  - [x] CLI-005.1.5 — lead's ask: `write_csv` no longer unlinks a half-written report (deleting is `fileops/delete.py`'s alone); encode-first stays; a partial file may remain and a re-run writes a new one

## CLI-005 — Results

### CLI-005.1 (Pipeline, branch `office/byte-72ab`, #100)

- **Done:** `7a38dad` (CLI-005.1.1), `6732cdb` (CLI-005.1.2), this commit (Results); CLI-005.1.4 fixes the review findings (no partial report on an encoding or write failure, CLI-level surrogate test, counts).
- **Console contract (gate 3 may parse it).** Documented in the `classifier/cli/__init__.py` docstring and pinned line by line in `test_console_lines_are_pinned_on_a_known_run`. After sanitize's lines: `classified`, `unsorted`, `no topic`, `adult`, `classify errors` (each `label: N`), then one `classify error, <fixed reason>: N` per reason, sorted. `unsorted`, `no topic` and `adult` are subsets of `classified`. Then `report: <file name> (<n> rows)` with `--csv`. Counts and fixed reason codes only.
- **CSV.** New columns after `proposed_output`: `format`, `topic`, `branch`, `needs_review` (`true`/`false`), `review_reason`, `proposed_folder`; all blank until a row is classified. `proposed_folder` is computed with FOP-002.1's `result_folder` (CLI-005.D1) and never stored; `files.proposed_path` stays untouched. The file is written with `surrogateescape` (the lead's decision on #100): a non-UTF-8 name round-trips as its bytes, and any other lone surrogate gives the fixed `ReportWriteError`. This closes the SAN-003.3 G1 follow-up about the CSV `UnicodeEncodeError`.
- **Errors.** `ClassifyConfigError`, `ClassifyRulesError` and `VisionError` exit 2 with fixed text; the failing node rolls back and earlier nodes' commits stay. A folder that cannot be built after the run exits 2 with fixed text and writes no report; the ledger is already written, so a re-run regenerates the report (tested).
- **Privacy.** `LedgerRow` is a frozen dataclass with `repr=False` on the path, name, format and topic (planted-value repr/str test); new errors are unchained (tested); tests are synthetic, in `tmp_path`, with a deterministic fake `VisionBackend` and no fixtures.
- **Tests (default tiers, `make test`):** 1825 passed, 39 deselected; `make lint` clean. Tiers: unit (10 new report tests), integration (the acceptance file, now on the M3 nodes, 7 new tests). No `gpu` tier: `models/` and `prompts/` are untouched.
- **Side effects:** `topic_chain` is public in `fileops/folders.py` (was `_topic_path`, no behavior change). `test_dry_run_cli.py` no longer pins the M2 nodes.
- **Completion status:** DONE.
- **Self-rating:** 9/10, proud: yes. Gaps against the acceptance test and R-IDs: (1) the integration tests use a fake backend with arbitrary hashed scores, so they prove the wiring, folders and contract, not classification quality (CLS-003); (2) a lone surrogate cannot come back from Postgres, so that case is covered at CLI level with a faked row (`CliRunner`, no database) rather than in the integration tier.
- **Deferred:** none.

---

## PIPE-002 — Requirement (DESIGN.md m4, 2026-11-10)

- **Objective:** Make `dry-run` record its run in `runs` and hold the run lock for its whole length.
- **Details:**
  - the run takes the lock first (DB-007.1), then inserts a `running` row;
  - it updates the row's `counts` after each node;
  - it ends `finished`, or `failed` with a fixed error code;
  - the lock is released in a `finally`.
  - A second `dry-run` while the lock is held exits non-zero with a fixed message and writes no row.
- **Constraint:** the node logic and the dry-run CSV are unchanged, and no path or name goes in `runs`.
- **Implements:** R-API-6, R-PIPE-2.

## PIPE-002 — Confirmed reading

- **PIPE-002.D1 — `dry-run` records a run and takes the lock** (lead, 2026-11-10, confirmed by the human, 2026-11-14; `docs/plans/m4.md`). R-API-6 names `sort`, `watch` and `reclassify`, but `dry-run` writes the ledger too, and the run banner needs a run.

## PIPE-002 — Tasks

- [x] PIPE-002.1 — `run()` and `dry-run` record the run and hold the lock · #208 · Pipeline · acceptance: `tests/db/graph/test_run_record.py`
  - [x] PIPE-002.1.1 — `run()` takes the lock and records `running` → counts per node → `finished`, or `failed` with a fixed code (`classifier/graph/run_record.py`) · 3cd109f
  - [x] PIPE-002.1.2 — `dry-run` exits 3 with fixed text on a held lock (PIPE-002.D2) · c9e34ea
- [x] PIPE-002.2 — The next run marks orphaned `running` rows `failed`/`interrupted` (PIPE-002.D3) · #232 · Pipeline · acceptance: `tests/db/graph/test_run_record.py`

## PIPE-002 — Results

### PIPE-002.1 (#208, Pipeline)

- **PIPE-002.D2 — exit 3 on a held lock** (lead, on #208, 2026-11-10). `dry-run` prints `error: another run holds the run lock; wait for it to finish` and exits 3, distinct from config (2) and database (1) errors. Nothing runs and no `runs` row is written. (Confirmed by the human, 2026-11-14.)
- **The record connection.** `run()` opens its own SQLAlchemy connection (NullPool) for the lock and the `runs` row, held for the whole run. The nodes keep their psycopg connection and per-node commits (PIPE-001.D3). The order is:
  1. take the lock, or raise `RunLockedError`;
  2. insert the `running` row (`dry_run`, or `sort` when not a dry run);
  3. write the counts after each node's commit;
  4. end `finished`, or `failed` with the code, re-raising the node's exception unchanged;
  5. release the lock in a `finally`.
- **Counts (DB-007.D3).** `run_record.flatten` gives `{field: number}` per node: dataclass fields; `None` as `{}`; a bare number as `{"count": n}`, since a node's result is typed `object` and stand-ins return ints. A `by_reason` map becomes `errored_<reason>`, with the node's own prefix dropped (`classify_vlm_unanswered` → `errored_vlm_unanswered`). The lead said `<field>_<reason>`. The literal `by_reason_working_copy_unreadable` is 33 characters, over `runs_counts_fields`' 32, so the field is named after the count the reasons break down, `errored`. A unit test checks that every registered sanitize and classify reason gives a key the CHECK accepts. A result that doesn't fit raises `CountsShapeError` (fixed text, names the node only), and the run ends `failed`/`internal`.
- **Error codes.** `run_record.error_code` maps:
  - `KeyboardInterrupt` → `interrupted`;
  - the five pre-flight errors → `sanitize_config`, `work_dir`, `classify_config`, `classify_rules`, `vision`;
  - `OllamaError` → `ollama`;
  - psycopg and SQLAlchemy errors → `database`;
  - anything else → `internal`.

  A test pins the codes to `RUN_ERRORS`.
- **Also changed:** the dry-run CLI's fixed-text database handler also catches `sqlalchemy.exc.SQLAlchemyError`. The record connection wraps the driver's error, and without this the dead-DSN test would show a traceback.
- **Tests:**
  - acceptance `tests/db/graph/test_run_record.py`: 9 passed. It covers:
    - finished with nested counts;
    - mid-run, the row is `running` with the earlier node's counts and the lock is held;
    - failed with `internal` / `interrupted` / `database`, re-raised unchanged, lock freed;
    - a held lock writes no row and runs no node, with fixed, unchained text;
    - consecutive runs;
    - a bad count fails the run with fixed text;
    - a planted name, proved held in `files.source_path`, then absent from every `runs` column and from the log;
  - `tests/unit/graph/test_run_record.py`;
  - in `tests/integration/test_dry_run_cli.py`, exit 3 with the fixed message, no row, no ledger write and no report, then a normal run once the lock is free;
  - `make test`: 2570 passed, 48 deselected;
  - `make lint`: clean.
- **Status:** DONE_WITH_CONCERNS.
  - **Concern (low):** if the process is killed or the record connection dies, the lock drops with the session but the row stays `running`, so the run banner could show a run that isn't happening. Proposed follow-up, the lead's call:
    - either the next run, once it holds the lock, marks leftover `running` rows `failed`/`interrupted` (any such row is an orphan);
    - or API-001 treats `running` as live only while the lock shows in `pg_locks`.

    The lead chose the first, as PIPE-002.2 (#232; see below).
- **Self-rating:** 8/10, proud: yes. Gaps:
  - the orphaned `running` row above;
  - `errored_<reason>` is a reading of the lead's `<field>_<reason>`, forced by the 32-character limit; flagged on the PR.

### PIPE-002.2 (#232, Pipeline)

- **PIPE-002.D3, implemented** (confirmed by the human, 2026-11-14). Right after `run()` holds the lock, and before it inserts its own row, one update in the record connection marks every `running` row `failed`, with `error = 'interrupted'` and `finished_at = clock_timestamp()`. It commits together with the new run's row. A row's `counts` are kept as they were. The log line carries the count only (`marked <n> orphaned run(s) interrupted`). With the lock held elsewhere, `RunLockedError` is raised first, so nothing is written.
- **PIPE-002.D4, confirmed** (lead, on #232): reason maps flatten to `errored_<reason>` (PIPE-002.1 above). (Confirmed by the human, 2026-11-14.)
- **Tests:**
  - acceptance `tests/db/graph/test_run_record.py`: 12 passed (3 new):
    - two orphans both end `failed`/`interrupted`, with their counts kept, `finished_at >= started_at`, and the count-only log line;
    - an earlier `finished` row and a `failed`/`database` row are byte-for-byte untouched;
    - with the lock held elsewhere, the orphan stays `running` and no row is added.

    The first test fails on the code before this change.
  - `make test`: 2655 passed, 48 deselected; `make lint`: clean.
- **Status:** DONE. **Self-rating (small):** 9/10, yes.

---

## PIPE-003 — Requirement (lead, from PR #290's testing, 2026-12-03)

- **Objective:** a node that fails a row with a reason borrowed from another node must not fail the run record. Every registered reason, for every node that can report it, flattens to a `runs.counts` field.
- **Details:** `run_record.flatten` drops only the reporting node's own prefix (PIPE-002.D4), and fields are at most 32 characters (`RUN_COUNT_FIELD`). The caption node reports `classify_working_copy_unreadable` (40 characters as `errored_classify_working_copy_unreadable`) and `sanitize_entity_unavailable` (35); the name node reports `sanitize_entity_unavailable` (35). Each raises `CountsShapeError`, so the run ends `failed`/`internal`.
- **Constraint:** fixed text only; `files.error` values already in the ledger and the `runs.counts` shape (DB-007.D3) stay readable; no skip or retry to green.
- **Implements:** R-API-6, R-PIPE-2.

## PIPE-003 — Confirmed reading

- **PIPE-003.D1 — the desk proposes the fix** (lead, 2026-12-03): either `flatten` strips any registered node's prefix, or caption and name get node-specific reasons. The plan on #291 says which, and why.
- PIPE-002.1's unit test covers only sanitize and classify reasons, which is why the caption and name cases slipped through. The new test covers every node in `REGISTRY`.

## PIPE-003 — Tasks

- [x] PIPE-003.1 — Count reasons a node borrows from another node in the run record · #291 · Pipeline · acceptance: `tests/unit/graph/test_run_record.py`

## PIPE-003 — Results

### PIPE-003.1 — Pipeline (#291)

- **Built:** `run_record._strip` drops the reporting node's prefix or any other pipeline node's (PIPE-003.D1), so a borrowed reason fits under the reporting node's own key (`errored_working_copy_unreadable` is 31 characters). A field that two prefixes strip to the same name is summed, not overwritten. A reason with no node prefix still fails the fit check with the fixed `CountsShapeError`. No `files.error` value changes.
- **Why this fix:** one change in the one place that has the 32-character limit, where node-specific reasons would fix three cases and change what caption and name write to `files.error`.
- **Tests:** `tests/unit/graph/test_run_record.py` checks every registered reason against sanitize, classify, caption and name: it **failed on the code before the fix** (6 failures: the four node cases, the borrowed-prefix case and the collision sum) and passes after. Extra cases the cross product found beyond the three in the issue, all theoretical today (no node reports them): caption with the other sanitize reasons (metadata residual, metadata unavailable, thumbnail failed, working copy failed); name with classify's two reasons, the other sanitize reasons and caption's empty-after-sanitize; sanitize and classify reporting each other's longer reasons. `tests/db/graph/test_run_record.py` gains a run where caption reports both borrowed reasons and ends `finished` with the counts recorded. `tests/unit/graph` 74 passed; the two run-record files 48 passed; lint clean. No gpu tier, gate or Ollama.
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. Gap: the db test was not run against the pre-fix code, only the unit test was (-1).
- **Reviewer / Privacy auditor:** APPROVE (full `reviewer`) / PASS, at `feea2d8` (lead, on PR #294). Merged.
