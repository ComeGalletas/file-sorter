# Ledger — journal

**ID:** DB-001 (+ DB-002, DB-003) · **Systems:** DB (+ CLS) · **Type:** feature · **Status:** done (DB-001, DB-002); DB-003 proposed · **Milestone:** m1 (DB-002: m2; DB-003: m3) ·
**Issues:** #14, #45 (DB-002.1), #87 (DB-003.1) · **Branch:** `office/pixel-7049` (DB-001.1)

<!--
Rules: CLAUDE.md §1 (DOC-001). Public repo: never write image file names, captions,
references or host paths here. Use hashes.
-->

---

## DB-001 — Requirement (DESIGN.md M1, 2026-10-06)

- **Objective:** Create the `files` ledger table through Alembic, as the pipeline's only checkpoint.
- **Details:**
  - Set up Alembic in `classifier/db/`, reading the DSN from the config loader (CFG-001) or `DB_DSN`.
  - The first migration enables the `vector` extension and creates `files` with the §5 key columns.
  - It also creates the `files.status` enum: `queued, sanitized, classified, captioned, resolved, named, proposed, filed, skipped, error, deleted`.
  - Columns later milestones fill (scores, caption, reference, template, output) are created now, nullable.
  - SQLAlchemy 2.0 models mirror the table.
- **Constraint:** Only `files` and `schema_version` in M1. The other §5 tables arrive with the milestones that use them. Alembic keeps one head (CLAUDE.md "Migrations").
- **Implements:** DESIGN.md §5 (`files`, `files.status`), P-4, R-ING-1 (`source_hash` primary key, `short_hash`), R-ING-7 (`duplicate_paths`).

## DB-001 — Confirmed reading

- The `pgvector/pgvector:0.8.7-pg16` images back both `db` and `db-test`. `tests/db/test_db_reachable.py` already proves pgvector loads in `db-test`.
- `sqlalchemy>=2.0`, `alembic>=1.13`, `psycopg[binary]>=3.2` and `pgvector>=0.3` are already dependencies.
- §5 says "Unsorted" is a format, not a status, and review is `needs_review` + `review_reason ∈ {unsorted, ambiguous_reference}`. Both go in as columns now, so M3 needs no enum change.
- `source_path` is a §5 key column. **ING-001.D2** (the human, 2026-10-06; rule change DOC-004.D3) allows it, and `duplicate_paths`, to hold the container path (`/source/...`) in the local ledger. This migration creates both columns.

## DB-001 — Plan

1. `classifier/db/`: `alembic.ini` location per Alembic convention, `env.py` reading the DSN, `models.py` with `File` and the `FileStatus` enum.
2. Migration `0001_files`: `create extension if not exists vector`, the enum and `files`, with indexes on `status` and `short_hash`.
3. A db-tier test: `alembic upgrade head` on `db-test`, then check the columns, the enum values and the primary key, and that `downgrade base` and `upgrade head` round-trip.

## DB-001 — Tasks

- [x] DB-001.1 — Alembic set-up and the `files` migration · #14 · acceptance: `tests/db/ledger/test_files_migration.py`
  - [x] DB-001.1.1 — Alembic set-up: `alembic.ini`, `env.py`, DSN through `load_config` · ac31e11
  - [x] DB-001.1.2 — SQLAlchemy `File` model and `FileStatus` enum · 34f81e8
  - [x] DB-001.1.3 — Migration `0001_files` with its db-tier test (the acceptance test) · c3a8f70
  - [x] DB-001.1.4 — Journal Results, and a db test that env.py loads the DSN through `load_config` · 9967104

## DB-001 — Results

### DB-001.1 (worker: pipeline)

- **Status:** DONE
- **Triage:** medium. Alembic set-up, models and the first migration, all inside `classifier/db/`. Tests: unit and db tiers plus lint; no gpu or eval, since no models or prompts are touched. Solo.
- **Tests:** `make test` (unit + db + integration): 168 passed. Acceptance `tests/db/ledger/test_files_migration.py`: 6 passed. It covers the columns and their nullability, the primary key, the enum order, the indexes, the defaults and checks, the downgrade round trip, a single head, no model/migration drift, and that `env.py` takes the DSN from `load_config`. Unit: `tests/unit/db/` has 8 tests, for the URL helper and the model. `make lint` is clean.
- **Self-rating:** 9/10, proud: yes. Pass 1: rated 8, because `env.py`'s `load_config` path was untested. Pass 2: added that test. The remaining point is that `reference_id` is a bigint with no FK, and its final type is decided when `references` arrives (R-RAG), which is a deferral, not a defect.
- **Review:** PR #30, merged as `72a24e0`, closing #14. Reviewer APPROVE (full, 3 minor), Privacy auditor PASS, at `9967104`; the verdict comment is on the PR. Minor 1, the bare `KeyError` on a missing `DB_DSN`, was fixed by TST-002.1 (PR #31). Minor 2 is closed here. Minor 3 (the `vector` extension stays after downgrade) is intended.
- **Deferred:**
  - `reference_id` type and FK, until the `references` table lands (a later migration).
  - `updated_at` refreshes only through the ORM (`onupdate`, per the lead's note). Raw SQL updates must set it.
  - `status` is a native Postgres enum. Adding a value later needs `alter type ... add value` in its own migration.
  - Test isolation: the tests run in a throwaway schema dropped with `cascade`, so the shared `db-test` is left as found (see the test docstring).

---

## DB-002 — Requirement (DESIGN.md M2, 2026-10-07)

- **Objective:** Add the `sanitize_log` table and the column that holds a file's sanitized name.
- **Details:**
  - Migration `0002`: `sanitize_log` with `id` (bigserial), `source_hash` (FK to `files`), `rule_id`, `field`, `before_hash` (64 hex), `after_value` (nullable), `created_at`; an index on `source_hash` (R-SAN-6).
  - `files.original_sanitized` (text, nullable): the sanitized stem (SAN-001.D8).
  - SQLAlchemy models mirror both.
- **Constraint:** Alembic keeps one head: `down_revision` is `0001`. `after_value` holds only the replacement token, never an original value. No other §5 table yet.
- **Implements:** DESIGN.md §5 (`sanitize_log`), R-SAN-6, SAN-001.D8.

## DB-002 — Confirmed reading

- `0001_files.py` is the only migration, so `0002` is the head after it.
- **DB-002.D1** — **`field` values** (lead, 2026-10-07): `filename`, `path_segment`, or `exif:<tag name>` (SAN-001.D3, D8), enforced by a check constraint on the prefix. Tag names aren't sensitive; their values are only ever hashed.
- **DB-002.D2** — **No cascade** (lead, 2026-10-07): a `files` row is never deleted (`deleted` is a status), so the FK has no `on delete cascade`.
- `before_hash` is HMAC-SHA256 keyed with `SANITIZE_LOG_KEY` (SAN-001.D5, confirmed by the human, 2026-10-07; DOC-007.D2): 64 hex characters. The migration only stores it; computing it is SAN-001.1's.

## DB-002 — Tasks

- [x] DB-002.1 — Migration `0002`: `sanitize_log` and `files.original_sanitized` · #45 · acceptance: `tests/db/ledger/test_sanitize_log_migration.py`
  - [x] DB-002.1.1 — Migration `0002_sanitize_log`, the `SanitizeLog` model and `File.original_sanitized`, with the acceptance test; DB-001.1's test pins its `0001` shape checks to `0001`. The model and migration land together, because the drift test at head fails if either comes first. · 3cf7679
  - [x] DB-002.1.2 — Journal Results · 3fdc143
  - [x] DB-002.1.3 — Post-rebase hashes and the integration result, after TST-006.1 (#68) · 8278320

## DB-002 — Results

### DB-002.1 (worker: pipeline)

- **Status:** DONE
- **Triage:** large: a DB schema change (CLAUDE.md §2.1, the lead on #45), confined to `classifier/db/`. Tests: all default tiers, plus lint; no gpu or eval, since no models or prompts are touched. Solo.
- **Plan change:** the plan had the migration (DB-002.1.1) and the models (DB-002.1.2) as separate commits. They landed as one, because the drift test at head (`test_models_match_the_migration`) fails whichever comes first. DB-002.1.2 is the journal.
- **Tests:** unit + db before the rebase: 540 passed. Acceptance `tests/db/ledger/test_sanitize_log_migration.py` plus DB-001.1's ledger test: 33 passed. It covers the single head and its parent, the columns and their nullability, the primary key, the named FK and its no-action delete, the three checks and the index, valid rows (including `exif-strip-all`, SAN-001.D12), each check rejecting bad values, the length bounds, not-null, the FK refusing an unknown hash and a delete of a referenced `files` row, `original_sanitized`, and a downgrade to `0001` (with `files` and its rows untouched) and back. `make lint` is clean. Integration: 20 setup errors before #68, because `empty_ledger` truncated `files` alone; after rebasing onto #68 (`truncate files cascade`), `make test` (unit + db + integration): 706 passed, 2 deselected.
- **Self-rating:** 10/10, proud: yes. Pass 1: 9, because the integration tier wasn't green on this branch until TST-006.1 (#68, QA) landed. Pass 2: rebased onto it, all default tiers pass. `after_value` holding only a token is the writer's contract (SAN-001.1, .4); the database can't tell a token from a value, so it isn't checked here.
- **Review:** PR #70, merged as `6203400`, closing #45. Reviewer APPROVE (full, large; 1 optional minor: no group-qualified D14 field among the valid cases, which SAN-001.2 pins from its side) and Privacy auditor PASS, at `8278320`. The verdict comment is on the PR. Privacy notes: `after_value`, `original_sanitized` and generic rule ids are writer contracts.
- **Deferred:**
  - The check constraints are mirrored in the models for the reader, but Alembic's autogenerate doesn't compare them; the db-tier test checks them against the database instead.

---

## DB-003 — Requirement (DESIGN.md M3, 2026-10-12)

- **Objective:** Add the category tables for both axes, seeded with DESIGN.md's default vocabularies and prompts.
- **Details:**
  - Migration `0003`. `categories` holds `id`, `axis` (check `format|topic`), `name`, `folder`, `min_score` (real, nullable), `branch` (check `any|safe|nsfw`, default `any`), `parent_id` (FK to `categories`, nullable) and `created_at`. It is unique on (`axis`, `name`), and unique on (`axis`, parent, `lower(folder)`) among siblings.
  - `category_prompts` holds `id`, `category_id` (FK, `on delete cascade`), `position` and `prompt`, unique on (`category_id`, `position`).
  - The seed is DESIGN §4.3's six formats and twelve topics with their folders and prompts, plus the fallback format `unsorted`.
  - `files.image_vec vector(1152)`, nullable (CLS-002.D10, confirmed by the human; DOC-008.D1 adds it to DESIGN §5).
  - SQLAlchemy models in `classifier/db/models.py`, matching the migration.
- **Constraint:** One Alembic head: `0003` follows `0002`. `files` rows and `sanitize_log` are untouched. The downgrade drops only what `0003` adds.
- **Implements:** DESIGN §5 (`categories`, `category_prompts`), R-CLS-0, R-CLS-4, R-CLS-6, R-CLS-8; CLS-001.D1, D6, D9, D10.

## DB-003 — Confirmed reading

- `0002_sanitize_log.py` is the head. `0001` already created the `vector` extension, so no new extension is needed for `image_vec`.
- `files.format` and `files.topic` are `Text`, nullable (DB-001).
- **DB-003.D1** — **`files.format` and `files.topic` stay names, with no FK** (lead, 2026-10-12). Removing a category never touches a file (R-CLS-7, CLI-004.D1), and the ledger's history stays readable.
- **DB-003.D2** — **`unsorted` is a seeded format row with no prompts** (lead, 2026-10-12; DESIGN §4.3). Its folder is `Unsorted`, and its `min_score` is null. The scorer skips any category without prompts, and CLI-004 protects `unsorted`.
- **DB-003.D3** — **Every seeded `min_score` is null** until CLS-003.2 (lead, 2026-10-12), so the axis default applies (CLS-002.D4).
- **DB-003.D4** — **The seed is DESIGN §4.3, verbatim** (lead, 2026-10-12). Names, folders and prompts are copied exactly, in table order (`position` follows the order of the prompts). Prompts are hand-tuned values (CLAUDE.md §1.7): later changes go through a `balance` task (CLS-003.D1).

## DB-003 — Tasks

- [x] DB-003.1 — Migration `0003`: `categories` and `category_prompts` seeded from DESIGN §4.3, and `files.image_vec`, with the models · #87 · acceptance: `tests/db/ledger/test_categories_migration.py`
  - [x] DB-003.1.1 — Schema: `categories`, `category_prompts`, `files.image_vec`, the models and their tests (the 0002 tests made head-agnostic; `Category`/`CategoryPrompt` reprs hide names, folders and prompts) · `9c93f41`
  - [x] DB-003.1.2 — The seed: DESIGN §4.3's six formats, twelve topics and `unsorted`, verbatim, with a test against its own copy of the table · `9412503`

## DB-003 — Results

### DB-003.1 (#87)

- **Tests:** default tiers (`make test`: unit, db, integration) 1134 passed; `make lint` clean. The acceptance test is `tests/db/ledger/test_categories_migration.py` (db tier). No `gpu` or eval run: no model, prompt or threshold code changed.
- **Alembic:** one head, `0003`, revising `0002`; `origin/main` has no other `0003`.
- **Reading call (for the lead):** DESIGN §4.3's screenshots row ends "a snippet of a webpage, chat or app". The seed keeps it as one prompt, because splitting it at the comma would leave "chat or app". If the human meant two prompts, a `balance` task changes it (CLS-003.D1).
- **Existing tests touched:** `test_sanitize_log_migration.py` no longer pins the head to `0002`, and `tests/unit/db/test_models.py` lists `image_vec`.
- **Status:** DONE.
- **Self-rating:** 9/10, proud: yes. The gap is that the downgrade test covers `0003` to `0002` only, not a populated `image_vec`; a downgrade drops the column, so I judged that low risk.
- **Reviewer and Privacy auditor:** pending (lead).

---

## DB-004 — Requirement (human, the M3 VLM re-plan, 2026-10-18)

- **Objective:** store the NSFW level on the ledger (CLS-004.D3), so a later change of `nsfw.min_level` can re-file through `reclassify` without re-running the model.
- **Details:** migration `0004` adds `files.nsfw_level text null`, checked against `safe | suggestive | nudity | explicit`. `files.nsfw_score` stays: it now holds the Falconsai cross-check score (CLS-004.D5).
- **Implements:** DESIGN §5 (as amended by DOC-009); CLS-004.D3.

## DB-004 — Confirmed reading

- `0003` is the head on `main`, so `0004` follows it. CLS-003.2's `0004` is dropped, so the number is free.
- **DB-004.D1** — **no backfill** (lead). In M3, rows stop at `classified` in dry runs, so there are no real rows to backfill. A row classified before `0004` reads null, and the next `reclassify` (M7) fills it.

## DB-004 — Tasks

- [x] DB-004.1 — Migration `0004`: `files.nsfw_level` with its check constraint, the ORM field, and the one-head and downgrade tests · #129 · Pipeline · acceptance: `tests/db/ledger/test_nsfw_level_migration.py`
  - [x] DB-004.1.1 — Migration `0004`, the `File.nsfw_level` field with its check constraint, and the model test · `afc3afc`
  - [x] DB-004.1.2 — The acceptance test `test_nsfw_level_migration.py` · `c96acf0` (PR #145, merged as `863affd`)

## DB-004 — Results

### DB-004.1 (#129)

- **Tests:** default tiers (`make test`: unit, db, integration) 1942 passed; `make lint` clean. The acceptance test is `tests/db/ledger/test_nsfw_level_migration.py` (db tier). No `gpu` or eval run: no model, prompt or threshold code changed.
- **Alembic:** one head, `0004`, revising `0003`; the `0003` and `0002` tests assert a single head and needed no edits.
- **Existing tests touched:** `tests/unit/db/test_models.py` lists `nsfw_level` and checks the mirrored constraint.
- **Status:** DONE.
- **Self-rating:** 9/10, proud: yes. The gap is that the check's refused values cover case and whitespace variants and `nsfw`, not every possible string; the constraint is a closed `in` list, so I judged that low risk.
- **Reviewer and Privacy auditor:** APPROVE and PASS (PR #145, lead's verdict comment).

---

## DB-005 — Requirement (lead, from CLS-004.4's review of the ledger, 2026-10-18)

- **Objective:** the ledger accepts `review_reason = nsfw_disagreement`, which DESIGN §5 and `classify_rules.decide` already use (CLS-004.D5, D13).
- **Details:** the `files_review_reason` check (migration `0001`) allowed only `unsorted` and `ambiguous_reference`. So the first Falconsai disagreement on the real ledger would have failed the write and sent the file to `error` instead of review. Migration `0005` widens it.
- **Implements:** DESIGN §5; CLS-004.D5, D13.

## DB-005 — Confirmed reading

- `0004` (DB-004.1) is the head on `main`, so `0005` follows it.
- **DB-005.D1** — **The downgrade refuses while any row holds `nsfw_disagreement`** (lead, 2026-10-18, reversible; **for the human to confirm**). It raises fixed text and never rewrites a row's `review_reason`. With no such row, it restores the `0001` constraint.

## DB-005 — Tasks

- [x] DB-005.1 — Migration `0005`, the ORM `CheckConstraint` and `REVIEW_REASONS`, and the db-tier migration tests · #157 · Pipeline · acceptance: `tests/db/ledger/test_review_reason_migration.py` · `53a0459` (PR #159, merged as `6a6bb60`)

## DB-005 — Results

### DB-005.1 (#157)

- **Tests:** the acceptance test, 11 db tests:
  - a single head, with `0005` extending `0004`;
  - each reason, and null, accepted;
  - unknown reasons still refused;
  - the downgrade refused while a row holds the reason (revision, constraint and row checked on a fresh connection);
  - a downgrade on an empty table restores the old check, and re-upgrading works.

  `make test` 2264 passed, 52 deselected. `make lint` clean.
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. Gap: "unchained" is asserted at the root of what Alembic surfaces, not on the migration's own exception object.
- **Reviewer and Privacy auditor:** APPROVE and PASS (PR #159). An optional follow-up for the G1 list is calling `downgrade()` directly with a mocked bind.

---

## DB-006 — Requirement (human, the M3 dynamic-categories follow-up, 2026-11-10)

- **Objective:** Give every category a short description the classify prompt can show, and keep the NSFW `traces` answer on the ledger.
- **Details:**
  - `categories.description`: one line, at most 200 characters, seeded for the defaults with DESIGN §4.3's generic text;
  - `files.nsfw_traces`: a boolean, null when the image hasn't been rated.
- **Constraint:** the human's own descriptions are set locally through the CLI (CLI-007) and live only in the local database, never in the repo.
- **Implements:** DESIGN §4.3, §5; serves CLS-007.

## DB-006 — Confirmed reading

- **DB-006.D1 — the description rule** (lead, 2026-11-10, matching the human's "one line, at most 200 characters"): nullable `text`, with a CHECK that a value is non-blank, at most 200 characters and without a line break. The CLI checks the same rule (CLI-007.D1). User-added categories stay null until described.
- **DB-006.D2 — the downgrade** (lead; confirmed by the human at G1, 2026-11-10): a plain drop of both columns. This is development tooling, and the description values live only in a local database.

## DB-006 — Tasks

- [x] DB-006.1 — (3a82752, 7db6682, 7ae9f6f) Migration `0006`: `categories.description` (CHECK, seeded from DESIGN §4.3) and `files.nsfw_traces`; the ORM fields (`description` with `repr=False`) · #186 · Pipeline · acceptance: `tests/db/ledger/test_category_description_migration.py`

## DB-006 — Results

### DB-006.1 (Pipeline)

- Migration `0006` (down_revision `0005`, one head): `categories.description` (text, null) with the CHECK `categories_description`, the 18 defaults seeded by (axis, name) from DESIGN §4.3, and `files.nsfw_traces` (boolean, null). Downgrade drops both columns and the constraint.
- The CHECK covers non-blank, at most 200 characters, and **no control character** (`\x01`–`\x1f` and `\x7f`: line breaks and tabs included), matching the CLI rule exactly (lead's go-ahead). NUL can't be stored in `text`.
- A refused downgrade (0005's `nsfw_disagreement` guard) now rolls back the whole run, 0006's step included, so the revision stays at head. `test_review_reason_migration.py` expects `0006` accordingly.
- ORM: `Category.description` and `File.nsfw_traces`; `Category.__repr__` already omitted user text, and a planted-secret repr test covers it.
- Tests: acceptance file 20 cases (head, upgrade, seeds, nulls, CHECK accepts/refuses, traces, repr, downgrade and back). Three older tests updated for the new column and constraint.
- `make test`: 2344 passed, 48 deselected. `make lint`: clean. No gpu or eval tier (no models or prompts touched).
- Completion: DONE. Self-rating: 9/10, proud: yes. The gap is a seed text check that only spot-checks DESIGN §4.3 verbatim, because DESIGN.md isn't mounted in the test container.

---

## DB-007 — Requirement (DESIGN.md m4, 2026-11-10)

- **Objective:** Record runs in a `runs` table, and give the commands one advisory lock.
- **Details:**
  - migration `0007` adds `runs`: `id` (bigint identity), `kind` (`dry_run | sort | watch | reclassify`), `state` (`running | finished | failed`), `started_at`, `finished_at` (null while running), `counts` (jsonb, per node), `error` (a fixed code or null), all with CHECKs;
  - the ORM model;
  - `classifier/db/runlock.py` with `try_run_lock(conn) -> bool` and `release_run_lock(conn)` on one fixed key (`pg_try_advisory_lock`).
- **Constraint:** no path or name in any column. The downgrade drops the table.
- **Implements:** R-API-6, C-11, §5.

## DB-007 — Confirmed reading

- §5 lists `runs`, and C-11 accepted it. No migration has it yet (the head is `0006`).
- **DB-007.D1 — a session-level lock with one fixed key** (lead, 2026-11-10, confirmed by the human, 2026-11-14). The key is a module constant, which the tests pin. A transaction-level lock would drop at each per-node commit (PIPE-001.D3).

## DB-007 — Tasks

- [x] DB-007.1 — Migration `0007` `runs`, the ORM model, `runlock.py` · #207 · Pipeline · acceptance: `tests/db/ledger/test_runs_migration.py`
  - [x] DB-007.1.1 — Migration `0007` and the ORM `Run`, with the DB-007.D2 CHECKs · c88bda6
  - [x] DB-007.1.2 — `classifier/db/runlock.py` (DB-007.D1) · ed74763
  - [x] DB-007.1.3 — The DB-007.D3 CHECKs: `counts` is `{node: {field: number}}`, `error` is a closed set (round 1 privacy audit on PR #226)

## DB-007 — Results

### DB-007.1 (#207, Pipeline)

- **DB-007.D2 — the consistency CHECKs** (worker's plan, approved by the lead on #207, 2026-11-10). Beyond the per-column CHECKs, `runs` requires: `(state = 'running') = (finished_at is null)` (`runs_finished_iff_done`); `error is null or state = 'failed'` (`runs_error_only_failed`); `finished_at is null or finished_at >= started_at` (`runs_finished_after_start`). A failed run may have a null error. (D2 first also gave `error` a shape-only regex; D3 replaced that with a closed set, since a shape alone admits any well-formed word.) (Confirmed by the human, 2026-11-14.)
- **DB-007.D3 — `counts` and `error` are closed** (lead, round 1 on PR #226, 2026-11-10; the error set amended to PIPE-002.1's map). Confirmed by the human, 2026-11-14. `runs.counts` is `{node: {field: number}}`:
  - `runs_counts_object`: the top level is an object;
  - `runs_counts_nodes`: its keys are a subset of `ingest`, `sanitize`, `classify`, `caption`, `retrieve`, `name`, `fileops` (`RUN_NODES`);
  - `runs_counts_node_objects`: each node's value is an object;
  - `runs_counts_fields`: inner keys match `^[a-z][a-z_]{0,31}$`;
  - `runs_counts_numbers`: inner values are JSON numbers. This check uses strict jsonpath, because lax mode unwraps an array value and would pass `[1]`.

  The jsonpath checks run inside `case when jsonb_typeof(counts) = 'object'`, because `keyvalue()` errors on a non-object and CHECKs run in name order; a non-object top level is refused by `runs_counts_object` instead. `runs_error_code` is `error in (…)` over `RUN_ERRORS`: `sanitize_config`, `work_dir`, `classify_config`, `classify_rules`, `vision`, `ollama`, `database`, `interrupted`, `internal`. PIPE-002.1 flattens nested reason maps to `<field>_<reason>` number keys.
- **The lock (DB-007.D1):** `RUN_LOCK_KEY = 0x667372756E6C636B`, pinned by the test. `try_run_lock` and `release_run_lock` take a SQLAlchemy `Connection`; the lock is session-level, so it survives commits and rollbacks on the holding connection and drops when that connection closes (all three tested).
- **Also changed:** `test_review_reason_migration.py` compared the revision after a refused downgrade with a literal `0006`; it now compares with the current head.
- **Tests (after DB-007.1.3):**
  - acceptance `tests/db/ledger/test_runs_migration.py`: 64 passed. Each bad `counts` or `error` case asserts its named constraint, a good nested row round-trips through SQL and the ORM, and the ORM's CHECKs render the same in Postgres as the migration's;
  - `tests/db/ledger`: 156 passed;
  - `make test` (unit + db + integration): 2490 passed, 48 deselected;
  - `make lint`: clean.
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. Gap: `release_run_lock` returns `None`, as the contract says, so a caller can't tell whether it held the lock.
- **Reviewer:** round 1 approved. **Privacy auditor:** round 1 FAIL (counts and error were open); addressed by DB-007.1.3.

---

## DB-008 — Requirement (M3 G1 hardening, 2026-11-10)

- **Objective:** Pin all 18 seeded category descriptions in DB-006.1's test.
- **Details:** a golden dict of `(axis, name) -> description` that matches DESIGN §4.3's generic text exactly, so a changed seed fails the test.
- **Constraint:** the test only; the seeds are unchanged.
- **Implements:** DB-006.D1, §4.3.

## DB-008 — Tasks

- [x] DB-008.1 — The golden dict in `tests/db/ledger/test_category_description_migration.py` · #217 · Pipeline · acceptance: that file

## DB-008 — Results

### DB-008.1 (Pipeline)

- `GOLDEN` holds all 18 `(axis, name) -> description` pairs, typed out from DESIGN §4.3's tables (bold markers dropped, DB-006.D1), not imported from migration `0006`. `test_every_default_category_is_seeded` asserts that the non-null seeded descriptions equal `GOLDEN` exactly: no seed missing, none changed, nothing extra described. The old name tuples and spot checks are gone. The seeds and the migration are unchanged.
- Drift check: changing one golden value by one character made the test fail; the value was then restored.
- The DB-006.1 Results' raw control bytes were already fixed in #206; nothing further needed.
- Tests: acceptance file 20 passed (db tier). `make lint`: clean. No gpu or eval tier (no models or prompts touched).
- Completion: DONE. Self-rating: 10/10, proud: yes. This closes DB-006.1's stated gap (seeds only spot-checked).

---

## DB-009 — Requirement (DESIGN.md m5, 2026-11-15)

- **Objective:** Store user templates and their assignments (§5's `naming_templates`, `template_assignments`).
- **Details:**
  - migration `0008`;
  - `naming_templates`: `id`, `name` (unique, `^[a-z][a-z0-9-]{0,31}$`), `template` (one line, at most 200 characters), `builtin`;
  - `template_assignments`: `scope` (`global` or `category`), `category_id` (null for `global`), `template_id`, with at most one global assignment and at most one per category;
  - the six built-ins seeded from NAME-001.D2.
- **Constraint:** CHECKs enforce the shapes, and the downgrade drops both tables.
- **Implements:** §5, R-NAME-1.

## DB-009 — Tasks

- [x] DB-009.1 — Migration `0008`, the ORM models, the seeded built-ins · #257 · Pipeline · acceptance: `tests/db/ledger/test_templates_migration.py`

## DB-009 — Results

### DB-009.1 (Pipeline)

- Migration `0008` (revises `0007`, the single head) adds the two tables:
  - `naming_templates`: the name CHECK (`^[a-z][a-z0-9-]{0,31}$`), a unique name, and the template CHECK (1–200 characters, not blank, one line: no C0 control, DEL, NEL, LS or PS);
  - `template_assignments`: the scope CHECK, `(scope = 'global') = (category_id is null)`, a unique `category_id`, and a partial unique index for at most one global row. Its FKs cascade from `categories` and restrict on `naming_templates`.
- Seeds: the six built-ins (`builtin = true`), frozen in the file from NAME-001.D1/D2, plus one global assignment to `descriptive`, as the lead approved on #257 (DB-009.D1, provisional; **confirmed by the human**, 2026-12-08). Built-ins stay mutable in the schema; CLI-010 refuses changes to them (DB-009.D2, provisional; **confirmed by the human**, 2026-12-08).
- The downgrade drops both tables.
- ORM: `NamingTemplate` and `TemplateAssignment`. Neither `__repr__` shows a template's name or text.
- `test_runs_migration.py` now checks for a single head, not head = `0007`. It also dropped its `alembic_version` row check at head (it pinned `0007`). That check now lives in `test_templates_migration.py` (`0008`). Its downgrade test still checks the row at `0006` (#268 review).
- Tests: the acceptance file passed 55, the whole `tests/db/ledger` 211, and `make test` 2967 (48 deselected). `make lint` was clean. No gpu or eval tier: no models or prompts were touched.
- The acceptance file covers:
  - a golden seed typed out in the test;
  - every CHECK and unique refusal, asserted by constraint name;
  - the FK cascade and restrict;
  - the ORM's constraints and indexes, compared with the migration's in Postgres's own rendering;
  - repr tests with planted synthetic values, each held first;
  - the downgrade, then re-upgrade.
- Completion: DONE. Self-rating: 9/10, proud: yes. The gap: the seed's templates aren't yet cross-checked against NAME-001.1's engine (it isn't merged). NAME-002.1 can assert that every seeded template renders.
