# Naming — journal

**ID:** NAME-001 (+ NAME-002, CLI-010) · **Systems:** NAME (+ PIPE, CLI, SAN, FOP, DB) · **Type:** feature ·
**Status:** done (M5: NAME-001 to NAME-010) · **Milestone:** m5 ·
**Issues:** see each Tasks section · **Branch:** per task (`office/*`)

<!--
Rules: CLAUDE.md §1 (DOC-001). Public repo: never write image file names, real proposed names, captions or host paths here. Use hashes.
-->

---

## NAME-001 — Requirement (DESIGN.md m5, 2026-11-15)

- **Objective:** Render a safe, readable file name from a template and a row's tokens.
- **Details:**
  - R-NAME-2's tokens and filters (`|title`, `|max=N`, `|or=<fallback>`);
  - R-NAME-1's six built-ins;
  - R-NAME-3's dates;
  - R-NAME-5's normalization, then the sanitize rules re-run (R-SAN-7);
  - R-NAME-8's `nsfw_` prefix inside the 120-character cap;
  - R-NAME-6's collisions;
  - R-NAME-7's `{reference}`, empty until M6.
- **Constraint:** pure functions (the sanitize re-run is injected). The text token fields are `repr=False`, and no real name is ever logged.
- **Implements:** R-NAME-1 to R-NAME-8, R-SAN-7.

## NAME-001 — Confirmed reading

- `classifier/naming/` is empty. `config.yaml` has `naming.default_template`, `nsfw_template` (null, R-NAME-4), `nsfw_prefix` and `max_len`.
- **NAME-001.D1 — the `descriptive` template** (lead, 2026-11-15, confirmed by the human, 2026-11-15; answer 9): `{subject}_{detail|max=40}_{seq:3}`.
- **NAME-001.D2 — the other built-ins** (lead, confirmed by the human, 2026-11-15): `reference` = `{reference|or={subject}}_{seq:3}` (`|or=` takes a token as its fallback; the tests pin it), `dated` = `{date}_{subject}_{seq:3}`, `category-seq` = `{category}_{seq:4}`, `keep-original` = `{original_sanitized}`, `hash` = `{short_hash}`.
- **NAME-001.D3 — collisions** (lead, confirmed by the human, 2026-11-15; answer 13): casefolded, across the run's proposed set plus the existing names under the target folder in `results/`. In a dry run nothing is written.

## NAME-001 — Tasks

- [x] NAME-001.1 — `render()`: tokens, filters, built-ins, dates, normalization, the injected sanitize re-run, the prefix and the cap · #258 · Pipeline · a test pins the `|or=` token fallback (NAME-001.D2) · acceptance: `tests/unit/naming/test_templates.py`
  - [x] NAME-001.1.1 — the parser, `Tokens` (`repr=False` text and date fields) and the six built-ins · 8a58362
  - [x] NAME-001.1.2 — `render()`: tokens, filters, dates, normalization, the injected sanitize re-run, the empty-stem fallback (NAME-001.D4), the prefix and the head-keeping cap (NAME-001.D5)
- [x] NAME-001.2 — `unique()`: R-NAME-6 collisions, casefolded · #259 · Pipeline · acceptance: `tests/unit/naming/test_collisions.py` · merged in PR #343
  - [x] NAME-001.2.1 — `unique(stem, ext, taken, *, has_seq, max_len=None)`: seq increment, `_NNN` from `_001` (NAME-001.D6), the optional head-keeping trim (NAME-001.D7) · 857924e
  - [x] NAME-001.2.2 — #269 round 1:
    - every error row carries the plant;
    - `max_len` below 4 is refused;
    - a free name comes back unchanged;
    - the rendered separator before `{seq}` is kept.

## NAME-001 — Results

### NAME-001.1 (#258, Pipeline)

- **Tests:**
  - `tests/unit/naming/test_templates.py`: 65 passed (unit). Synthetic coinages only; no file read and no model call.
  - The pre-push default tiers passed on NAME-001.1.1.
  - ruff check and format are clean.
- **Approved on the issue:** NAME-001.D4 (an empty stem falls back to `short_hash`, and the prefix still applies) and NAME-001.D5 (the cap keeps the head). A test pins a cap that cuts `{seq}`.
- **Order inside `render`:**
  1. substitute;
  2. normalize;
  3. sanitize, injected (R-SAN-7);
  4. normalize again;
  5. the D4 fallback;
  6. the prefix (R-NAME-8);
  7. the cap, prefix included, with any dangling `_` stripped.
- **Privacy:**
  - no I/O and no logging, with a test showing nothing printed or logged;
  - `TemplateError` is fixed text, with `__cause__` and `__context__` both None, and never echoes the template;
  - `Tokens` shows only `short_hash`, `branch`, `animated` and `seq` in repr, with planted-secret tests that prove each plant is held first;
  - normalization drops lone surrogates instead of raising.
- **Status:** DONE.
- **Self-rating:** 9/10, proud: yes. The one gap: `|or=` checks for an empty value before normalization, so a value made only of symbols doesn't trigger the fallback. It normalizes to nothing, and D4's `short_hash` fallback still applies when the whole stem comes out empty. It's a small, safe edge; changing it would be a new decision, not a bug fix.

### NAME-001.2 (#259, Pipeline)

- **Tests:**
  - `tests/unit/naming/test_collisions.py`: 31 passed (unit), after round 1;
  - `tests/unit/naming/` as a whole: 96 passed;
  - ruff check and format are clean.
- **Behaviour:**
  - the comparison is casefolded over `stem + ext` (NAME-001.D3), and `taken` is never mutated: the caller adds each result;
  - `has_seq` with a trailing digit run increments it, keeping the width and growing past it (`999` → `1000`);
  - otherwise `_001`, `_002`, and so on are appended (NAME-001.D6), which includes a `{seq}` the cap cut;
  - `max_len` trims the stem's tail so stem plus suffix fit, strips a dangling `_`, and re-checks the trimmed name (NAME-001.D7).
- **Privacy:**
  - pure, with no I/O and no logging (tested);
  - `CollisionError` is fixed text, unchained, and never quotes the stem or the extension (planted-value tests);
  - the extension is checked against `\.[A-Za-z0-9]{1,15}` or empty, so a surrogate is rejected without being quoted.
- **Status:** DONE.
- **Self-rating:** 9/10, proud: yes. The gap: in a stem whose seq has no `_` before it, trimming could expose digits in the body. It still never returns a taken name, and no built-in renders that shape.

---

## NAME-002 — Requirement (DESIGN.md m5, 2026-11-15)

- **Objective:** Give every captioned row a proposed name and path, so the dry run ends at `proposed`.
- **Details:**
  - the `name` node picks each row's template: its category's assignment, else the global one, else `naming.default_template`; adult rows use the same template, or the `naming.nsfw_template` override (R-NAME-4);
  - it renders, re-runs the sanitize rules, and makes the name unique;
  - it writes `template`, `proposed_path` and status `proposed`;
  - the dry-run CSV carries the proposed name.
- **Constraint:** no file is written to `results/` (dry run, M3–M6). No log line carries a name.
- **Implements:** R-NAME-1, R-NAME-4, R-PIPE-2; closes C-22.

## NAME-002 — Confirmed reading

- **NAME-002.D1 — the input status** (lead, 2026-11-15, confirmed by the human, 2026-11-15): `captioned`. M6 inserts `resolved` between them.
- **NAME-002.D2 — `proposed_path`** (lead, confirmed by the human, 2026-11-15): relative to `results_root`, `[Adult/]<Topic|General>/<Format>[/Animated]/<name>` or `[Adult/]Unsorted/<name>`, with nested topics, built by FOP-002's `result_folder`.
- **NAME-002.D3 — template precedence** (lead, 2026-11-15, confirmed by the human, 2026-12-02; on #260): the topic's assignment, then the format's, then the global row, then `naming.default_template` in code. DB-009 seeds the global row to `descriptive` (DB-009.D1). Adult rows use `naming.nsfw_template` when it is set (R-NAME-4).
- **NAME-002.D4 — re-sanitize after a suffix** (lead, 2026-11-15, confirmed by the human, 2026-12-02; on #260): after `unique()` adds a suffix, the node re-runs the sanitize rules on the final name (R-SAN-7). `unique()` doesn't take the sanitize callable, and it gets `max_len=config.naming.max_len` (NAME-001.D7).
- **NAME-002.D5 — building ahead of the caption node** (lead, 2026-12-02, confirmed by the human, 2026-12-02; on #260): the node is built against DESIGN §5's `caption` shape (`subject`, `detail`, `caption`, `tags`, and `prompt_version` per CAP-001.D3), with rows seeded in the unit and db tests. The PR opens only after CAP-001.2 (#255) merges, because the full-dry-run integration test needs the real caption node.
- **NAME-002.D6 — a `captioned` row with no caption** (lead, 2026-12-02, confirmed by the human, 2026-12-02): `error`, with the fixed reason `name_caption_missing`. It never gets a fallback name, because CAP-001.2 sends caption failures to `error`, so such a row is a contract bug, not a normal case.
- **NAME-002.D7 — a stored template that fails `parse()`** (lead, 2026-12-02, confirmed by the human, 2026-12-02): the row falls back to the default template, with one fixed-text warning carrying the `short_hash` and the template's name, never its text. There is no new `review_reason` value (DESIGN §5's enum) and no `needs_review`.
- **NAME-002.D8 — `{topic}` and `{category}` on Unsorted rows** (lead, 2026-12-02, confirmed by the human, 2026-12-02): an unsorted row keeps its recorded topic (R-CLS-3). `{format}` is `unsorted`, and `{category}` follows R-NAME-2. The folder is still `[Adult/]Unsorted/` (R-CLS-5).
- **NAME-002.D9 — every rule, entity included** (lead, 2026-12-02, confirmed by the human, 2026-12-02): both the render and the D4 re-sanitize run all the sanitize rules, the entity rule included (R-SAN-7: "all rules"). The entity detector is built once per node run. An entity outage fails the row with `ENTITY_UNAVAILABLE`, with no literal-and-regex-only fallback.
- **NAME-002.D10 — names already taken** (lead, 2026-12-02, confirmed by the human, 2026-12-02): `unique()` also treats as taken the `proposed_path` of rows at `proposed` or `filed`, besides the run's set and the target folder on disk, so a second dry-run batch can't reuse a first batch's name.
- **NAME-002.D11 — `files.template`** (lead, 2026-12-02, confirmed by the human, 2026-12-02): holds the template's name, not its text, so the name stays traceable after the text is edited.
- **NAME-002.D12 — `{date}`** (lead, 2026-12-02, confirmed by the human, 2026-12-02): the sanitized working copy's `DateTimeOriginal`, read only when it is in the configured EXIF `keep` list (R-SAN-2), else the ingest mtime (R-NAME-3). The original is never read, and the value is never logged.

## NAME-002 — Tasks

- [x] NAME-002.1 — The name node, the template resolution, `proposed`, and the dry-run CSV's proposed name · #260 · PR #281, 457327b · Pipeline · acceptance: `tests/db/graph/test_name_node.py`
  - [x] NAME-002.1.1 — Template resolution: topic, format, global, `naming.default_template`; the adult override; a broken stored template falls back to the default (D3, D7)
  - [x] NAME-002.1.2 — The `name` node: tokens, render, unique, re-sanitize, `proposed_path`, status `proposed`
  - [x] NAME-002.1.3 — The dry-run CSV carries the proposed name
  - [x] NAME-002.1.4 — Integration: a full dry run reaches `proposed`, nothing under `results_root` changes; the four CSV tests that pinned `captioned` now pin `proposed`
  - [x] NAME-002.1.5 — Results
  - [x] NAME-002.1.6 — The lead's answers on #260: entity rules in the render and the D4 re-sanitize, `ENTITY_UNAVAILABLE` on an outage (D9); `{date}` from the working copy's kept `DateTimeOriginal`, else the mtime (D12)

## NAME-002 — Results

### NAME-002.1 (#260, Pipeline)

- **Tests:**
  - `tests/db/graph/test_name_node.py` (the acceptance test): 27 passed (db);
  - `tests/unit/naming/test_resolve.py`: 12 passed (unit);
  - `tests/integration/test_dry_run_cli.py`: 27 passed (integration), one new test for the full dry run;
  - default tiers (`unit`, `db`, `integration`): 3312 passed, 60 deselected, on the branch after `origin/main` was merged. One earlier full run showed 9 failures in `tests/db/graph/test_run_record.py`, `test_classify_node.py` and an eval collection test. All pass alone and in the next full run, and I could not reproduce them. I treat them as an unexplained one-off and name it as a concern below;
  - ruff check and format are clean. No `gpu` tier or gate was run: `models/` and `prompts/` are untouched.
- **Behaviour:**
  - the node takes `captioned` rows (D1) and writes `status = proposed`, `template` (the template's name, D11) and `proposed_path` relative to `results_root` (D2);
  - template precedence follows D3, a broken stored template falls back to the default (D7), and a row without a usable caption goes to `error` with `name_caption_missing` (D6);
  - every sanitize rule runs in the render and the re-sanitize after a suffix, with one entity detector per node run (D9); an outage gives `ENTITY_UNAVAILABLE`;
  - names already taken come from the run, the ledger (`proposed` and `filed` rows, D10) and the target folder on disk, which is only listed, never written;
  - `{date}` is the working copy's kept `DateTimeOriginal` when `exif.keep` allows it, else the ingest mtime (D12).
- **Caption contract:** `_caption()` was checked against the shape `write_caption` stores (`subject`, `detail`, `caption`, `tags`, `prompt_version`); the node reads the first four.
- **Dry-run CSV:** `proposed_output` carries `proposed_path`, and `proposed_folder` is its parent for `proposed` rows. Four CLI tests that pinned `captioned` now pin `proposed`; the bad-layout test changed meaning: the name node errors each row with `name_folder_failed`, and a re-run after fixing the layout proposes them.
- **Privacy:** logs carry short hashes, counts and fixed reasons only; the planted-secret tests hold the plant first and then check it is absent from logs, errors and the CSV's other columns; errors are fixed text, unchained.
- **Reviewer and Privacy auditor verdicts:** pending, at the PR.
- **Deferred:**
  - the console report of a dry run prints no name-node counts (`proposed`, `adult`, `fell back`); the CLI pins its lines for gate 3, so adding them is a CLI task for the lead to allocate;
  - the entity text is not sent again when `unique()` leaves the stem unchanged, because `render()` just sanitized that exact text.
- **Status:** DONE_WITH_CONCERNS.
  - Concern 1 (low): the unexplained one-off failure in the first full run above. Follow-up: if it shows again, open an issue with the failing test names (QA owns the shared db setup).
  - Concern 2 (low): the console report has no name counts (see Deferred).
- **Self-rating:** 8/10, proud: yes. Gaps: the one-off full-run failure is not explained (−1), and the console report does not show the name counts (−1). The acceptance test and the cited R-IDs (R-NAME-1, 4, 5, 6, 8, R-SAN-7, R-PIPE-2) are covered.

---

## CLI-010 — Requirement (DESIGN.md m5, 2026-11-15)

- **Objective:** Manage templates from the CLI: `classifier templates list|add|set-default|assign|preview --sample N` (`list` extends DESIGN §7's set).
- **Constraint:**
  - a template is validated by NAME-001's parser before it's stored;
  - errors are fixed text, unchained;
  - preview prints synthetic names only (CLI-010.D1).
- **Implements:** §7, R-NAME-1.

## CLI-010 — Confirmed reading

- **CLI-010.D1 — the preview's rows** (lead, 2026-11-15, confirmed by the human, 2026-11-15): synthetic sample rows with a pinned seed, so the console never prints a real image's name (privacy item 2). Real names are reviewed in the dashboard (API-002).
- **CLI-010.D2 — `assign ... --clear`** (lead, 2026-11-15, confirmed by the human, 2026-12-02; on #261): yes. It deletes that category's row, so the category falls back to its other axis, then to global. Fixed text if there is no row.
- **CLI-010.D3 — `preview --template`** (lead, 2026-11-15, confirmed by the human, 2026-12-02): left out.
- **CLI-010.D4 — `list` prints user template text** (lead, 2026-11-15, confirmed by the human, 2026-12-02): yes. It is configuration on the local console, like category descriptions, and it never prints a file name.

## CLI-010 — Tasks

- [x] CLI-010.1 — `templates list|add|set-default|assign|preview` (`list` extends DESIGN §7) · #261 · Pipeline · acceptance: `tests/db/cli/test_templates_cli.py`
  - [x] CLI-010.1.1 — `list`, `add`, `set-default` and `assign` (with `--clear`), with fixed-text refusals and no driver message ever printed (#268's audit) · 65ae615
  - [x] CLI-010.1.2 — `preview --sample N --seed S` on synthetic rows only (CLI-010.D1), through `render()` and `unique()` · 3aedd5b

## CLI-010 — Results

### CLI-010.1 (#261, Pipeline)

- **Tests** (at 3aedd5b, no gpu tier or gate involved):
  - acceptance `tests/db/cli/test_templates_cli.py`: 51 passed (db tier), re-run on this branch;
  - the pre-push default tiers (unit, db, integration): 3114 passed, 48 deselected;
  - ruff check and format are clean.
- **Behaviour:**
  - `list`, `add`, `set-default`, `assign` and `preview` are in `classifier/cli/templates.py`;
  - `assign --clear` deletes the category's row so it falls back to global (CLI-010.D2, provisional; **confirmed by the human**, 2026-12-08), and `list` prints user template text (CLI-010.D4, provisional; **confirmed by the human**, 2026-12-08);
  - `preview --template` was left out (CLI-010.D3, provisional; **confirmed by the human**, 2026-12-08);
  - `preview --sample N --seed S` renders N synthetic rows (1 to 100, seed 0 by default) through `render()` and `unique()`, and some rows are adult so `nsfw_` shows (CLI-010.D1).
- **Privacy:**
  - every `psycopg.Error` becomes fixed text, unchained, so Postgres's `Key (name)=(...)` DETAIL is never printed;
  - the duplicate-add and the missing-category `assign` tests hold a planted coined value first, then assert it is absent from stdout, stderr, the exit message, `result.exception`, `__cause__`, `__context__` and `caplog`;
  - `preview` reads only the template text from the database, and its rows are coinages.
- **Status:** DONE.
- **Self-rating:** 9/10, proud: yes. The gap: `preview` doesn't re-run the R-SAN-7 rules, because its inputs are coinages (identity step, by design). That check on real names belongs to the name node (NAME-002).
- **Deferred:** nothing.

---

## NAME-003 — Requirement (lead, from the pre-G1 `make gate-5` run, 2026-12-03)

- **Objective:** a sanitized name that `unique()` suffixes must settle under the live entity rule, so every captioned row can reach `proposed`.
- **Details:** in the lead's one pre-G1 gate-5 run (synthetic draw only, reported on #263), many synthetic rows ended in `error` with `name_unstable`: `_final_name`'s re-sanitize loop (NAME-002.D4, `_STABLE_PASSES` = 4) never settled on the live entity model. The db tests' fake entity transport never changes a name twice, so they couldn't show it. The cause is not verified.
- **Constraint:** R-SAN-7 holds (the final name passes the rules); no rule is weakened, `_STABLE_PASSES` isn't raised to hide it, and no gate criterion or threshold changes. A live-model diagnosis is a gpu run on the lead's go, synthetic strings only.
- **Implements:** R-NAME-4, R-SAN-7; DESIGN §11 gate 5.

## NAME-003 — Confirmed reading

- **NAME-003.D1 — diagnose first** (lead, 2026-12-03): the desk states the cause in its plan before the fix. Candidates: the entity rule redacting the `seq` suffix or another numeric part, so each pass changes the name; the live model not being deterministic across passes; the second pass re-checking text the first pass already accepted. A fix that needs a decision (e.g. exempting the `seq` suffix from the entity rule) is asked on #295.
- **NAME-003.D2 — the cause, from two live checks on made-up strings (lead, 2026-12-03; on #295):** the live entity model is deterministic and leaves its own labels alone. But it turns coined words into label words (`person`, `org`, `location`), so many rows render to the same label-only name. Once a name is all labels, the model also turns a trailing numeric suffix into one more label word. So each later row of such a group collides again on every pass, and from the fifth row on (`_STABLE_PASSES` = 4) the row ends `name_unstable`. The desk's reproduction test fails exactly so on today's code. It's held locally, red, and not pushed.
- **NAME-003.D3 — the fix: option (a), decided by the human** (2026-12-03; on #295; the spec change is DOC-023.D1, PR #301). After the name node appends a collision suffix it generated itself, the final name is re-checked with the `literal` and `regex` rules only, not the entity model; everything derived from the file still goes through every rule when the name is rendered. The options as the lead held them (lead, 2026-12-03): (a) after a node-generated suffix, re-check the final name with the deterministic rules only (literal and regex), which needs R-SAN-7 and R-NAME-5 reworded; (b) keep R-SAN-7, try further free suffixes without adopting the model's rewrite, and fail with a fixed reason when every suffix is rewritten, so those rows still don't reach `proposed`; (c) a suffix form the model doesn't flag, which changes R-NAME-6 and NAME-001.D6. Lead's recommendation: (a). A "placeholders are never a match" fix was refuted: the model doesn't re-redact its own labels.
- **NAME-003.D4 — which suffix counts as generated: both, confirmed by the human** (2026-12-03: "yes, both count as the app's suffix"; first a lead provisional default from PR #301's review): the appended `_NNN` and an incremented `{seq}` are both a node-generated collision suffix under DOC-023.D1, so both are re-checked by the literal and regex rules only. NAME-003.1 (PR #304) tests each form.

## NAME-003 — Tasks

- [x] NAME-003.1 — Make a suffixed name settle under the live entity rule · #295 · Pipeline · acceptance: `tests/db/graph/test_name_node.py` (reproduction `a6eb9dc`, fix `a12a6cb`)

## NAME-003 — Results

### NAME-003.1 — Pipeline (#295)

- **Status:** **DONE_WITH_CONCERNS.** The fix is built under option (a) (DOC-023, PR #301) and the reproduction is green. **Self-rating: 8/10, proud: yes.** Gaps: the fix is checked against a scripted model, not the live one (-1; no gpu run was approved for it); the suffix is no longer entity-checked, which is the spec's choice, so a model-flagged value that only appears through the suffix form (none seen) would pass (-1). Concern (low): a long caption still sends the entity model a long text at render time, which is SAN-005 (#296), not this task. Reviewer and Privacy auditor verdicts: the lead's, on the PR.
- **Diagnosis (NAME-003.D1), two live runs in the `test` profile, made-up strings only, the committed example rules, the real entity detector, Ollama stopped after each, nothing committed from them:**
  - The model is deterministic (the same input three times gave the same output) and idempotent on its own placeholders (a redacted name stays itself). So a non-deterministic model and a re-redacted placeholder are both ruled out.
  - On ordinary words the model leaves a generated suffix alone, so the first hypothesis (the suffix is redacted and stripped back to a taken stem) is refuted for that case.
  - The cause: the model turns coined words into labels, so many rows render to the same label-only name. After label words it redacts a numeric suffix into one more label word. Each row that collides gets a suffix, which is redacted into a longer name that the row before may already hold, so row k of a group needs about k passes. With `_STABLE_PASSES` = 4 the fifth and later rows of a group end `name_unstable`.
- **Reproduction (NAME-003.1.1, local commit):** `test_many_rows_that_redact_to_one_name_all_settle_under_a_live_like_model` in `tests/db/graph/test_name_node.py`. A scripted text model with that behaviour and five rows of one caption: rows 1 to 4 are proposed and row 5 ends `name_unstable` on the code as it is. The other 27 tests in the file pass; lint is clean.
- **Fix (NAME-003.1.3, `a12a6cb`; NAME-003.D2 under DOC-023, D4 confirmed by the human):** `_final_name` in `classifier/graph/name.py` now takes the literal and regex rules only (`sanitize_text` with no entity model) for the re-check after a suffix `unique()` generated. Both forms count as generated: an appended `_NNN` and an incremented `{seq}`. `render()` still applies every rule, entity model included, to everything derived from the file. The reproduction passes: all five rows are proposed and unique (row 5 ended `name_unstable` before).
- **Tests added or changed** (`tests/db/graph/test_name_node.py`): one test per suffix form that the entity model is never asked about the suffixed name (incremented `{seq}`; appended `_NNN` from a template with no `{seq}`); a literal rule still applies to an appended suffix; the old test that expected the model to run on a suffixed name is replaced; the reproduction's last assertion now checks the file-derived part of each name (the suffix is the node's own). The file, `tests/unit/graph` and `tests/unit/naming`: 213 passed. The full default tiers and the acceptance test run at pre-push, on the lead's go.
- **Not changed:** no rule for file-derived text, `_STABLE_PASSES` (still 4), prompt, gate or threshold. No gpu run for the fix; the live model was only used for the diagnosis.

---

## NAME-004 — Requirement (lead, from the human's failed G1 readability check, 2026-12-10)

- **Objective:** a `|max=N` filter never cuts a word in half.
- **Details:** M5's readability spot-check failed (2026-12-09). One mechanism behind it: `{detail|max=40}` in the `descriptive` template cuts inside a word, because `_field()` in `classifier/naming/templates.py` slices the value at N characters.
- **Constraint:** no change to the built-in templates' text, to `naming.max_len` or to any threshold. Synthetic strings only in tests.
- **Implements:** R-NAME-1, R-NAME-5.

## NAME-004 — Confirmed reading

- **NAME-004.D1 — cut at the last word boundary within the limit** (lead, 2026-12-10, provisional, listed for the human): `|max=N` keeps the longest head of at most N characters that ends at a word boundary (a character that normalization turns into `_`: anything outside `[A-Za-z0-9]` after ASCII-folding), and drops the trailing separators. A value whose first word is longer than N is cut at N, as now, since there is no boundary to use. A value of at most N characters is unchanged.
- **NAME-004.D2 — the stem cap is out of scope:** the `max_len` cap (NAME-001.D5) keeps the head and was not named by the human. It stays as it is. The desk reports on the issue whether the built-in templates can still reach it.

## NAME-004 — Tasks

- [x] NAME-004.1 — `|max=N` cuts at the last word boundary within N (NAME-004.D1) · #318 · Pipeline · acceptance: `tests/unit/naming/test_templates.py` · `e5bad4a`, PR #322

## NAME-004 — Results

### NAME-004.1 — Pipeline (#318, PR #322)

Branch: `name-004.1-max-word-boundary` (commit `e5bad4a`).

- **Change:** `_field()` in `classifier/naming/templates.py` runs `|max=N` through a new pure helper, `_cut()` (NAME-004.D1).
  - A value of at most N characters is unchanged.
  - A longer value keeps its longest head of at most N characters that ends at a word boundary, then drops trailing separators. A word boundary is a character `normalize()` turns into `_`.
  - A first word longer than N is still cut at N.
  - Letters that fold to a letter or fold away entirely are not boundaries.

  N still counts raw characters, and filters still apply left to right. No template text, `max_len` or threshold change.
- **Acceptance:** `tests/unit/naming/test_templates.py`. 14 new cases, synthetic coinages only. Run on the desk (2026-12-10): the final test file against the `templates.py` from before the change (`a082d0c`) gives 7 failed, 72 passed.
- **Tests run:** `tests/unit` 2185 passed. Pre-push gate: default tiers 3464 passed, 69 deselected; acceptance 79 passed. Lint clean. No gpu or eval tier: nothing under `models/` or `prompts/` changed.
- **NAME-004.D2 report** (on #318): with a long detail, `descriptive` reaches `max_len` (120) only if the subject is over about 70 characters. R-CAP-1 limits the subject to three words, with no character limit. `keep-original` can reach the cap with a long original name, but has no `{seq}` to lose. The cap is unchanged. #319's diagnosis checked it: it can truncate `{seq}`, but it isn't the NAME-005 cause.
- **Review** (PR #322, at `e5bad4a`): Reviewer: APPROVE (full `reviewer`). Privacy auditor: PASS. Two minor, non-blocking notes:
  1. `_is_boundary` folds one character at a time, so a character that folds to a mix of letters and symbols isn't a boundary. It's rare and errs toward not splitting a word. Not followed up.
  2. The reviewer traced the "7 fail on the old slice" claim by hand instead of running it. The desk has since run it (Acceptance above).
- **Status:** DONE. **Self-rating:** 9/10, proud: yes (small task). The gap is review note (1).

---

## NAME-005 — Requirement (lead, from the human's failed G1 readability check, 2026-12-10)

- **Objective:** every name rendered from a template that has `{seq}` carries its sequence number.
- **Details:** a name rendered from a `{seq}` template can lack its number, although `descriptive` ends in `{seq:3}`: one mechanism behind the failed readability spot-check (2026-12-09). Some path renders it without the number.
- **Constraint:** synthetic strings and the scripted text model only. No change to a sanitize rule for file-derived text, a threshold, a prompt or a gate. A change to what the entity rule sees changes R-SAN-7 / R-NAME-5, which is the human's call (DESIGN.md, CLAUDE.md "Sources of truth" 4).
- **Implements:** R-NAME-5, R-NAME-6, R-SAN-7.

## NAME-005 — Confirmed reading

- **NAME-005.D1 — diagnose first** (lead, 2026-12-10). The desk reproduces the missing number with synthetic rows before any fix, and posts the path on the issue. The candidates in the code:
  - `render()` runs the whole rendered stem, `{seq}` digits included, through every rule (step 3), and NAME-003's diagnosis found that the live entity model rewrites a numeric suffix after label words into one more label word;
  - an empty stem falls back to `short_hash` (NAME-001.D4), which has no `{seq}`;
  - the `max_len` cap (NAME-001.D5) can cut a trailing `{seq}`.
- **NAME-005.D2 — the fix, if the cause is the entity rule** (lead, 2026-12-10, provisional; **the human decides**): the rendered `{seq}` is generated by the node, like a collision suffix (DOC-023.D1), so it would be held out of the entity rule and checked by the deterministic rules only. That changes R-SAN-7 and R-NAME-5, so it needs the human's word and a human-side DESIGN PR first. If the cause is another path, the fix is a clear bug fix through review.
  - **Cause (diagnosed on #319, synthetic rows and the scripted text model only):** the entity rule, as above. The model reads the trailing `{seq}` digits after a label word as one more entity, the digits are replaced, and `unique()` then sees a free stem with no number.
  - **Decided: option A, by the human** (2026-12-12: "go with A", relayed by the human's session). Every number the name node generates, a template's `{seq}` and a collision suffix alike, is kept out of the entity model and checked by the literal and regex rules only. The DESIGN change is DOC-024 (PR #326, R-SAN-7 and R-NAME-5). Option B, re-appending a number the entity rule dropped, was not chosen.

## NAME-005 — Tasks

- [x] NAME-005.1 — Find the path that renders a `{seq}` template without its number, and fix it (NAME-005.D1, D2) · #319 · Pipeline · acceptance: `tests/db/graph/test_name_node.py` · NAME-005.1.1 `f71576c`, NAME-005.1.2 `de008e3` (the privacy fix from PR #329's review), PR #329, branch `name-005.1-missing-seq`

## NAME-005 — Results

### NAME-005.1 — Pipeline (#319)

- **Diagnosis (NAME-005.D1, on #319):** a throwaway db-tier module with synthetic placeholder-only rows and the scripted text model (`FakeEntityOllama`), with no live Ollama, reproduced candidate 1.
  1. `render()` ran every rule, the entity rule included, over the whole stem, `{seq}` digits included.
  2. A scripted answer that calls `…_location_001` (or `001`) an entity replaced the digits with a label word.
  3. `unique()` then found no trailing number. A free stem kept no number, and a colliding one got `_001` appended.

  The other two candidates:
  - The empty-stem fallback isn't reached with a `[{label}]` replacement.
  - The `max_len` cap only truncates `{seq}`, and only with a subject of about 70+ characters.

  The diagnosis module now lives outside the repo, in the desk's agent-logs folder; its cases are the regression tests below.
- **Change (NAME-005.D2 option A, DOC-024):**
  - `render()` in `classifier/naming/templates.py` takes `sanitize_generated`, the literal and regex rules only.
  - `_field()` reports whether a value is generated: a `{seq}`, used directly or as the `or=` fallback that was taken.
  - With `sanitize_generated`, when every generated number **trails** all the file-derived text (every built-in), all that text goes through every rule whole, in one call. The call is skipped when the text normalizes to nothing. The numbers are put back after it, with the separator the text had there, and the whole stem is re-checked with the deterministic rules. So a literal or regex value spanning text and number still goes.
  - A generated number **before** file-derived text (a `{seq}` in the middle of a user template, or literal text after it) takes the full path: every rule over the whole stem, numbers included. It fails closed (NAME-005.1.2, the lead's provisional call on PR #329, listed for the human).
  - Without a generated number, or without the callable, `sanitize` runs over the whole stem as before.
  - The name node passes `sanitize_generated=clean_rules`; `_final_name()` is unchanged (NAME-003.D2 already covers suffixes). The CLI preview passes its identity function for both.
- **Plan deviation (reported on #319 and in the PR):** `sanitize_generated` is optional, not required as planned. `scripts/gate_5.py` and `tests/unit/gate/test_gate_5_checks.py` (QA's) call `render()` with `sanitize` only, so a required argument would break them. Left out, they keep the old behavior: every rule over the whole stem, which is stricter for gate 5's leak checks.
- **Review of NAME-005.1.1** (PR #329, at `f71576c`): Reviewer: APPROVE (full `reviewer`, four minor findings). Privacy auditor: **FAIL** (one medium finding).
  - The finding: `f71576c` sent each file-derived run to the entity model alone, so with `{seq}` between two file-derived fields a name split across them was never seen whole, and only the deterministic rules checked the final stem. That fails open.
  - Fixed in NAME-005.1.2 (`de008e3`): only a trailing number is kept out of the model, and anything else takes the full path.
  - Reviewer minor 1 (skip the entity call for text that normalizes to nothing): fixed, with a test.
  - Reviewer minor 4 (the hash in the tick and Results): fixed.
  - Reviewer minor 3 (`sanitize_generated` is optional, so a caller that omits it fails closed): noted. The lead may open a QA follow-up for `scripts/gate_5.py`.
- **Acceptance:** `tests/db/graph/test_name_node.py`, 35 passed.
  - New: the placeholder-only regression (two scripted spans) keeps `_001` and `_002`, and the model is never asked about a generated number. A name split by a middle `{seq}` reaches the scripted model whole and is redacted. A literal rule over a rendered `{seq}` still applies.
  - Changed pin, the intended DOC-024 change: `test_the_render_runs_the_entity_rule_on_the_stem_only` now expects the model to be asked about the stem without `_001`.
  - On the code before the change, 13 tests fail. These are the 3 db regression cases (by behavior) and the 10 new render unit tests (the old `render()` has no `sanitize_generated` argument).
  - NAME-005.1.2: against `f71576c`'s `render()`, 5 unit cases and 1 db case fail: the middle-`{seq}` full path (three shapes), the split name (unit and db), and the skipped empty call.
- **Unit tests:** 12 new test functions (14 cases) in `tests/unit/naming/test_templates.py`, with recording fakes for both callables:
  - the number is kept from the full rules for a trailing `{seq}`, with or without a separator;
  - a `{seq}` before file-derived text takes the full path, in three shapes, and a name split by it reaches the model whole;
  - an empty file-derived run makes no full-rules call;
  - an `or=` fallback to `{seq}` versus a token's own digits, and an `or=` literal;
  - a deterministic rule across the join;
  - text that sanitizes to nothing keeps its number;
  - the old path without a `{seq}` or without the callable;
  - the prefix and the cap.
- **Tests run (desk):** NAME-005.1.1: `tests/unit` plus `tests/db/graph`, 2358 passed (the diagnosis module's 5 included); pre-push default tiers 3504 passed, 69 deselected; acceptance 34 passed. NAME-005.1.2: `tests/unit/{naming,cli,gate}` plus the acceptance file, 565 passed; acceptance 35 passed. `make lint` clean. No gpu, eval or live check (lead on #319: gate 5 covers it after the merge).
- **Status:** DONE_WITH_CONCERNS.
  - Concern (low): gate 5's own name rendering (`scripts/gate_5.py`, QA's) still runs every rule over `{seq}`, so it doesn't mirror the node on that point. It doesn't weaken the gate's leak checks, since the numbers carry nothing from the file. Proposed follow-up: a QA issue to pass the deterministic rules as `sanitize_generated` there.
  - Concern (low): a user template with `{seq}` before file-derived text still runs every rule over the number, so it can still lose it to the entity model, the original NAME-005 bug. It can't leak. No built-in has that shape.
- **Self-rating:** 8/10, proud: yes. Gaps:
  - the gate-5 mirror above (−1);
  - checked against a scripted model only; the live model is gate 5's to check (−1).
  - Re-rated after NAME-005.1.2: the privacy failure is fixed. The middle-`{seq}` limit is a chosen trade-off (fail closed), not a gap in the acceptance test. Still 8/10, proud: yes.
- **Superseded in part (lead, 2026-12-14):** DOC-026.D2 (R-NAME-1, R-NAME-6) drops `{seq}` from `descriptive`, `reference` and `dated`, so those three no longer number every file; the build is NAME-006. DOC-024's rule that a generated number never reaches the entity model is unchanged, and so is NAME-005.1's code for templates that keep `{seq}`.
- **Lead, at merge (PR #329, 2026-12-12):** Reviewer / Privacy auditor: APPROVE (full `reviewer`, at `f71576c`, then re-reviews to `9a7671c`) / PASS at `9a7671c` (after a FAIL at `f71576c` on the fail-open path, fixed in `de008e3`, and a FAIL at `91e3836` on journal wording, cleared by PR #332). Merged. NAME-005 is done.

## NAME-006 — Requirement (lead, from DOC-026, 2026-12-14)

- **Objective:** a name carries no number unless it is taken (R-NAME-1, R-NAME-6). The first file keeps the bare name, and the next ones get `_002`, `_003`, … in arrival order.
- **Details:** the human's naming rules after the second failed readability check (DOC-026.D2, PR #337). `descriptive`, `reference` and `dated` lose their `{seq}`; `category-seq` keeps it, and so does any user template that writes `{seq}`, which increments as before. Collisions are still checked against the names already in `results/` plus the run's earlier proposals, casefolded (NAME-001.D3). The built-in seeds live in two places: `BUILTINS` in `classifier/naming/templates.py` and the seeded `naming_templates` rows (migration `0008`).
- **Constraint:** synthetic strings and the scripted text model only. A generated number never reaches the entity model (R-SAN-7, DOC-024), and an appended `_002` is checked by the deterministic rules only, as a collision suffix is today (NAME-003.D2). A migration never edits `0008`; it adds a new revision. No prompt, model tag, threshold or gate change.
- **Implements:** R-NAME-1, R-NAME-6, R-NAME-5, R-SAN-7.

## NAME-006 — Confirmed reading

- **NAME-006.D1 — the appended suffix starts at `_002`** (DOC-026.D2): `unique()`'s appended suffix (no `{seq}` in the template, or a `{seq}` the cap cut) starts at `_002`, three digits, so the first taken name keeps the bare stem and the second is `name_002`. A template's own `{seq}` increments from its rendered value as before (NAME-001.D6).
- **NAME-006.D2 — the seeded rows** (lead, provisional, listed for the human): a new migration sets the three built-in rows' `template` to the new text, matched by `name` and `builtin = true`. Its downgrade restores the `0008` text. A built-in row can't be edited from the CLI (DB-009.D2), so no human edit is overwritten. Assignments are untouched.
- **NAME-006.D3 — a re-run doesn't collide with itself** (R-NAME-6 as amended in PR #337): a re-run or `reclassify` drops the file's own earlier proposal from the taken names before naming it again, so a file whose earlier proposal is the bare name keeps it. The desk confirms how `taken` is built today, fixes it if needed, and pins it with a test.
- **NAME-006.D4 — what doesn't change:** `keep-original` and `hash` render as before and take `_002` on a collision. `category-seq` still numbers from `0001`. The `nsfw_` prefix and the 120-character cap apply as before (R-NAME-8, NAME-001.D7).

## NAME-006 — Tasks

- [x] NAME-006.1 — `unique()`'s appended suffix starts at `_002`; `BUILTINS` drop `{seq}` from `descriptive`, `reference` and `dated` (NAME-006.D1, D4) · #338 · Pipeline · acceptance: `tests/unit/naming/test_collisions.py`
  - [x] NAME-006.1.1 — `unique()`'s appended suffix starts at `_002`; the db pins on an appended `_001` follow (NAME-006.D1) · `d8f1235`
  - [x] NAME-006.1.2 — `BUILTINS`: `descriptive`, `reference` and `dated` drop `{seq}`; the DOC-024 split tests keep a trailing-`{seq}` template (NAME-006.D4) · `42dd446`
- [x] NAME-006.2 — Migration `0010`: the seeded built-in rows follow `BUILTINS`; the name node's tests pin the bare first name, `_002`, and a re-run that keeps its own name (NAME-006.D2, D3) · #339 · Pipeline · acceptance: `tests/db/ledger/test_templates_migration.py` · depends on NAME-006.1 · merged in PR #346
  - [x] NAME-006.2.1 — migration `0010`; the seed-driven pins move to the bare first name, then `_002`; the `{seq}` tests assign an explicit trailing-`{seq}` template (NAME-006.D2) · `3ed8dc1`
  - [x] NAME-006.2.2 — the name node pins a run of one name (bare, `_002`, `_003`) and a re-run that keeps its own bare name, with its control; no node change needed (NAME-006.D3) · `b98a555`
  - [x] NAME-006.2.3 — after merging NAME-007.1 (#344): its three name-node asserts that allowed a number on a first name now pin the bare name · `121e564`

## NAME-006 — Results

### NAME-006.1 (#338, branch `name-006.1-bare-first-name`)

- **What changed:**
  - `unique()`'s appended suffix starts at `_002`, so the first file keeps the bare name (`d8f1235`, NAME-006.D1).
  - `BUILTINS` `descriptive`, `reference` and `dated` carry no `{seq}` (`42dd446`, NAME-006.D4).
  - An appended suffix is still re-checked by the deterministic rules only (R-SAN-7, NAME-003.D2). That path is unchanged and its db test now pins `_002`.
- **Tests:**
  - unit tier: 2268 passed;
  - db + integration: 801 passed;
  - acceptance `tests/unit/naming/test_collisions.py`: in the unit run.
  - New tests:
    - a three-file run gives the bare name, then `_002` and `_003`;
    - a taken `_001` is skipped;
    - `hash` and `keep-original` stems take `_002`;
    - only `category-seq` has a `{seq}`.
  - The DOC-024 split tests now use the old `descriptive` text as a user template, so the trailing-`{seq}` path keeps its coverage.
  - Three db pins that this task breaks (an appended `_001`) moved to `_002`, as the lead agreed on #338. The seed-driven `_001` pins stay for NAME-006.2.
  - No gpu tier: nothing under `models/` or `prompts/` changed.
- **Status:** DONE.
- **Self-rating:** 9/10, proud: yes. Gap (−1): the name node still reads the `0008` seeded rows, so a dry run keeps `_001` on the three built-ins until NAME-006.2 lands. The end-to-end bare first name is pinned there, by design of the split.

### NAME-006.2 (#339, branch `name-006.2-seed-rows`)

- **What changed:**
  - Migration `0010` sets the `descriptive`, `reference` and `dated` built-in rows to the `BUILTINS` text, matched by `name` and `builtin = true`. The downgrade restores `0008`'s text. User rows and assignments are untouched, and a built-in deleted while unassigned is not recreated (`3ed8dc1`, NAME-006.D2).
  - The seed-driven pins in `tests/db/graph/test_name_node.py` and `tests/db/cli/test_templates_cli.py` now expect the bare first name, then `_002`. The tests about a rendered or incremented `{seq}` assign an explicit trailing-`{seq}` user template (`3ed8dc1`).
  - NAME-006.D3 needed no node change. The node names only `captioned` rows, and the ledger's taken names come from `proposed` and `filed` rows only. Two new tests pin this: a re-run that keeps its own bare name, and its control (`b98a555`). The pin fails when the query also reads `captioned` rows (checked by hand, not committed).
  - After NAME-007.1 (#344) came in from `origin/main`, its three name-node asserts that allowed a number on a first name now pin the bare name (`121e564`).
  - `tests/db/ledger/test_sanitize_log_caption_migration.py`: the refused-downgrade case pinned the head as `0009`. It now upgrades to `0009`, the revision it tests.
- **Tests:**
  - `tests/db/ledger`: 231 passed;
  - `tests/db/graph/test_name_node.py`: 42 passed (with #344 in);
  - the default tiers and the acceptance test run at pre-push, with the counts in the PR;
  - no gpu tier: nothing under `models/` or `prompts/` changed.
- **Status:** DONE_WITH_CONCERNS.
  - Concern (low): from M7, a filed file that gets renamed finds its own file in the target folder's disk listing, which the dry run never writes. So `reclassify` would give it `_002`. Proposed follow-up: the M7 `reclassify` work (FOP) drops the file's own result path from the listed names (lead carries it in the plan).
- **Self-rating:** 9/10, proud: yes. Gap (−1): the M7 disk case above is untested here, by agreement.

- **Lead, at merge:** NAME-006.1: Reviewer APPROVE (full `reviewer`, at `8266b7a`), Privacy auditor PASS. Merged in PR #343 (2026-12-15). NAME-006.2: Reviewer APPROVE (full `reviewer`, at `3d84227`), Privacy auditor PASS. Merged in PR #346 (2026-12-15). The M7 disk concern is carried in `docs/plans/m5.md`. NAME-006 is done.

## NAME-007 — Requirement (lead, from DOC-026, 2026-12-14)

- **Objective:** a generic word appears at most once per name (R-NAME-9).
- **Details:** DOC-026.D1. Generic words are the placeholder words the sanitize rules write in place of a redaction, read from the loaded rules, plus the human's `naming.generic_words` in `config.yaml` (empty by default). After the R-NAME-5 re-check, every later occurrence is dropped and the first kept, and the separators collapse again. Only whole `_`-separated words match. Dropping removes text and adds none, so no new sanitize pass is needed; the collision check (R-NAME-6) runs on the deduplicated name.
- **Constraint:** synthetic coinages only; the desk never reads `sanitize.yaml`. The list's entries are the human's (`config.yaml` is committed, so the default stays empty there). No prompt, model tag, threshold or gate change.
- **Implements:** R-NAME-9, R-NAME-5, R-NAME-6, R-CFG.

## NAME-007 — Confirmed reading

- **NAME-007.D1 — the placeholder words** (lead, provisional, listed for the human): the words a rule's `replace` value writes, after `normalize()`: for the entity rule, `{label}` expanded over each label it can write (PERSON, ORG, LOCATION, …, so `person`, `org`, `location`); for a `literal` or `regex` rule, its replacement's own words. A replacement that normalizes to nothing adds no word.
- **NAME-007.D2 — what is deduplicated** (lead, provisional): the file-derived words of the stem only. The `nsfw_` prefix and a generated number (`{seq}` or a collision suffix) are never dropped or counted. The first occurrence is kept wherever it falls.
- **NAME-007.D3 — the key:** `naming.generic_words: list[str]` in `classifier/config.py`, empty by default. Each entry is folded with `normalize()`, and an entry that folds to empty or to more than one word fails the load with a fixed message that names no entry.
- **NAME-007.D4 — an all-generic name:** if dropping repeats leaves only generic words, the name keeps them once (for example `person`), and the empty-stem fallback (NAME-001.D4) still applies only to an empty stem.
- **NAME-007.D5 — numbers are never generic** (lead, on #340, provisional, listed for the human): an all-digit word is never generic in any path, so a generated number is never dropped or counted. An all-digit `generic_words` entry fails the load with the same fixed message, and an all-digit placeholder word is ignored.
- **NAME-007.D6 — a deterministic re-check after a drop** (lead, on #340, provisional, listed for the human): dropping a word can join two words that a literal value spans, so after a drop the deterministic rules (literal and regex, no model call) run once more, then `dedupe` once more. R-NAME-9 needs no new sanitize pass; this one fails closed and costs no model call.

## NAME-007 — Tasks

- [x] NAME-007.1 — Generic words at most once per name (R-NAME-9; NAME-007.D1 to D4) · #340 · Pipeline · acceptance: `tests/unit/naming/test_templates.py` · `b7974fd` (NAME-007.1.1 config key), `5fb94f4` (NAME-007.1.2 placeholder words), `ea42693` (NAME-007.1.3 dedupe in `render`), `4df2a11` (NAME-007.1.4 name node), `b32576c` (NAME-007.1.5, the suffix re-check's dedupe, after the review on PR #344) · merged in PR #344

## NAME-007 — Results

### NAME-007.1 (Pipeline desk, Widget)

- **Built:**
  - `naming.generic_words` (`classifier/config.py`, empty in `config.yaml`, `repr=False`). An entry that folds to empty, to more than one word or to all digits fails the load. The loader names the key and type only, nothing chained (D3, D5).
  - `Rules.placeholder_words()`: the entity rule's `replace` over its labels, plus each literal or regex `replace`, folded and split into words. A replacement of nothing or of digits adds no word (D1, D5).
  - The new pure module `classifier/naming/generic.py`:
    - `dedupe` keeps the first occurrence of each generic word and collapses the separators. An all-digit word is never generic (D2, D5). An all-generic stem keeps each word once (D4).
    - `dedupe_checked` runs the deterministic rules once after a drop, then `dedupe` again (D6).
  - `render()` runs it after the R-SAN-7 step, in both paths, before the empty-stem fallback, the `nsfw_` prefix and `unique()`.
  - The name node passes the rules' placeholder words once per batch. The CLI preview gets the config list through `config.naming`.
  - #338's `BUILTINS` and `unique()` are untouched.
- **Decisions the lead recorded on #340** (provisional, for the human):
  - **NAME-007.D5:** an all-digit word is never generic, in any path. An all-digit entry fails the load.
  - **NAME-007.D6:** one deterministic re-check (literal and regex, no model call) after a drop, then `dedupe` once more.
- **Tests (synthetic coinages only):**
  - Acceptance `tests/unit/naming/test_templates.py`: 20 new. They include the issue's example, the D6 `zorp quib` adjacency regression and a collision suffix added after the dedupe.
  - 9 new in `tests/unit/config`, 9 in `tests/unit/sanitize/test_rules.py`, and 2 new name-node db tests.
  - The NAME-005 placeholder test now expects the proposed stem with `person` once. The entity model still sees the full stem.
  - Unit (naming, config, sanitize, cli): 573 passed. `tests/db` with `tests/integration`: 803 passed. Lint: clean.
  - No gpu, gate or eval: no model, prompt or threshold changed.
- **After the review on PR #344 (APPROVE / PASS at `639bbb5`):**
  - `origin/main` with NAME-006.1 (#343) came in. The reviewer's possible clash doesn't bite: `test_the_issue_example` uses its own template with no `{seq}`, and the NAME-005 placeholder test assigns its own `{seq}` template. The db names still carry `_001` because the seeded `descriptive` row keeps its `{seq}` until NAME-006.2.
  - **NAME-007.1.5 (optional item a):** `_final_name` now deduplicates the result of the suffix re-check. A drop changes the stem, so the loop runs `unique()` and the deterministic rules on it again, until stable or `_STABLE_PASSES`. Regression db test: two rows named `hushed glorm`, where the literal fixture writes `[HUSHED]` for `glorm_002`. The second row is `hushed`. Without the fix it was `hushed_hushed`, checked by removing the call: the test failed.
  - **Optional item b:** the `placeholder_words()` docstring now says it reads `replace` only, never `values`, `pattern` or an EXIF field.
- **Status:** DONE.
- **Self-rating:** 9/10, proud: yes. Remaining gap, in `render()` only: D6 re-checks once there. If a placeholder written by that re-check repeats an earlier one, the second `dedupe` drops it, which could in theory join two more words that another literal value spans, unchecked. That needs two of the human's literal values chained around a placeholder. It fails closed toward fewer words and follows D6 as approved. The suffix path in `_final_name` re-checks until stable.
- **Reviewer / Privacy auditor:** APPROVE / PASS at `639bbb5`. The re-review of the diff since then is pending (lead).

- **Lead, at merge (PR #344, 2026-12-15):** Reviewer / Privacy auditor: APPROVE (full `reviewer`, at `639bbb5`; the lead's re-review of the diff to `b32576c`) / PASS. Merged. NAME-007.D5 and D6 are on the human's confirmation list. NAME-007 is done.

## NAME-008 — Requirement (lead, from DOC-027, 2026-12-15)

- **Objective:** no name is a bare placeholder, every name carries at least 3 informative words, and a cleared file's fictional reference leads the default name (R-NAME-1, R-NAME-7, R-NAME-9, R-NAME-14).
- **Details:** DOC-027.D2 to D4, D7. Placeholder words are dropped entirely; `naming.generic_words` still appear once. New tokens `{colors}`, `{clothing}`, `{setting}`. A name under `naming.min_informative_words` (3) is filled from the visual fields, then from the first `naming.original_fallback_chars` (15) normalized characters of `original_sanitized`'s stem; the fill passes the full re-check, `entity` included; a name still thin is flagged `needs_review` / `thin_name`. Not for `category-seq`, `keep-original` or `hash`. `descriptive` becomes `{reference}_{subject}_{detail|max=40}` (migration `0012`); `{reference}` is the stored caption reference on a cleared file, empty otherwise, and only the deterministic rules check its words (R-SAN-7).
- **Constraint:** fill words never get the `entity` exception (DOC-027.D7). Synthetic coinages only. No threshold or model tag change.
- **Implements:** R-NAME-1, R-NAME-2, R-NAME-5, R-NAME-7, R-NAME-9, R-NAME-14, R-SAN-7, R-SAN-10.

## NAME-008 — Confirmed reading

- **NAME-008.D1 — where the fill goes** (lead, provisional): appended at the end of the stem, before the `nsfw_` prefix and the 120-character cap (R-NAME-8).
- **NAME-008.D2 — `thin_name` never overrides** (lead, provisional): it is set only when `review_reason` is empty; an existing reason (`unsorted`, `nsfw_disagreement`, …) wins, and `needs_review` is true either way.
- **NAME-008.D3 — `naming.camera_words`:** the default list is DESIGN §6's; the human can edit it in `config.yaml`.
- **NAME-008.D4 — migration `0012`:** updates the builtin `descriptive` row by name, as `0010` did (NAME-006.D2); the downgrade restores `0010`'s text; assignments untouched.
- **NAME-007.D5, D6 still hold:** numbers are never generic, and a drop gets one more deterministic re-check.
- **NAME-008.D5 — the fill's unit** (lead, on #354, provisional): the fill appends each whole visual field minus the words the name already holds, then counts, so a field such as `white_kimono` stays together; the original-name fallback also skips held words, after the cut.
- **NAME-008.D7 — `fictional_names: false`** (lead, on #355, provisional): every row is treated as not cleared, so `{reference}` renders empty.
- **NAME-008.D8 — a mid-text `{reference}`** (lead, on #355, provisional): takes the full path with no exception, failing closed like a mid-name `{seq}` (PR #329).
- **NAME-008.D9 — `|or=` fallbacks** (lead, on #355, provisional): the exception follows the value, not the field.
- **NAME-008.D10 — the thin recount** (lead, on #355, provisional): informative words are recounted on the final stem (after the cap and the suffix re-check, without `nsfw_` and the extension), replacing the render's flag, for filled templates only.
- **NAME-008.D6 — the no-fill exemption** (lead, on #354, provisional): keyed by the resolved template name (`category-seq`, `keep-original`, `hash`), so an edit to those rows' stored text doesn't turn the fill on.
- **Config keys:** CAP-005.2 adds `naming.fictional_names`; NAME-008.1 adds `min_informative_words`, `original_fallback_chars` and `camera_words`.

## NAME-008 — Tasks

- [x] NAME-008.1 — Placeholders dropped (R-NAME-9 as amended); the R-NAME-14 fill with `{colors}`, `{clothing}`, `{setting}`, the config keys and `thin_name` · #354 · Pipeline · acceptance: `tests/unit/naming/test_templates.py` · needs SAN-010.2 for `thin_name`; the fill works end to end once CAP-005.2 stores the visual fields · `3833282`, `04ad178`, `31a7a74`, NAME-008.1.4 · merged in PR #360 (head `7eb334d`)
- [x] NAME-008.2 — `{reference}` in names: `BUILTINS` and migration `0012` for `descriptive`, `{reference}` from a cleared file's caption, the R-SAN-7 exception, `naming.fictional_names` · #355 · Pipeline · acceptance: `tests/db/ledger/test_templates_migration.py` · depends on NAME-008.1, SAN-010.3, CAP-005.2 · plus the thin recount on the final stem (reviewer on #360) · NAME-008.2.1 to .4, head `c3fb211` · merged in PR #365

## NAME-008 — Results

- **Lead, at merge (NAME-008.1, PR #360, 2026-12-15):** Reviewer APPROVE (full, at `7eb334d`), Privacy PASS. DONE_WITH_CONCERNS (low): `thin` is counted before the 120-character cap and the suffix re-check, so a name can be thinner than flagged, never unsafe; the recount on the final stem is added to NAME-008.2 (#355). The fill reads only `original_sanitized`, with the full `entity` re-check (DOC-027.D7). An emptied stem now falls back to the short hash instead of the unchecked text.

- **Lead, at merge (NAME-008.2, PR #365, 2026-12-17):** Reviewer APPROVE (full, at `c3fb211`), Privacy PASS. Migration `0012` sets the builtin `descriptive` to `{reference}_{subject}_{detail|max=40}`; a new "kept" run kind carries a cleared file's reference past the `entity` model while the deterministic rules still run over the whole stem; fill words stay file-derived (DOC-027.D7); `thin` is recounted on the final stem. Follow-up proposed by the desk: `templates preview` never shows `{reference}` (a CLI item, for later). NAME-008 is done.

## NAME-009 — Requirement (lead, from the human's ruling on #356, 2026-12-18)

- **Objective:** the words the R-NAME-14 fill appends survive the `entity` re-check unless each one is an entity on its own, so a thin name can be filled from its visual fields (R-NAME-14).
- **Details:** the fill joins the file-derived block, and the re-check sends that whole block to the `entity` model in one call. A live check of the model on synthetic strings only (method and table on #356) shows the mechanism: a block such as `zorp_quib_teal` can be tagged as one span, so the fill word `teal` is removed with it. The human chose to check each fill word alone, with the full `entity` rule, one word per detector call; a tagged word is dropped and the others stay (DOC-029).
- **Constraint:** no exception for fill words (R-NAME-14.3, DOC-027.D7). Only the call granularity changes. `literal` and `regex` still run first, R-NAME-9 runs again, and a name still short keeps `thin_name`. No threshold, label or model tag changes. Synthetic strings only in tests and recordings.
- **Implements:** R-NAME-5, R-NAME-9, R-NAME-14, R-SAN-7.

## NAME-009 — Confirmed reading

- **NAME-009.D1 — the fill is checked one word per call** (the human, 2026-12-18, relayed by the human's session; DOC-029; the method is on #356). Every word R-NAME-14 appends gets its own `entity` call, with the labels as configured and no exception. A tagged word is dropped and the others stay. The rest of the stem is checked as before. DOC-027.D7 still holds: only the call granularity changes. The known cost: a fill word the model tags on its own is still dropped. The second known cost, accepted by the human (2026-12-18; DOC-029.D2, DESIGN §13 C-36): a multi-word name split across fill words, or across the join with the name's own words, is checked only word by word. The original-name words come from `original_sanitized` and the visual words from sanitized caption fields, both already checked in full context.
- **NAME-009.D2 — the deterministic rules still see the whole stem** (lead, provisional): after the per-word `entity` pass, `literal` and `regex` run over the final stem as one string, fill included, so no value the human listed can be assembled across the join.
- **NAME-009.D3 — a visual field is split into words for the check** (lead, provisional): NAME-008.D5's whole-field unit still decides what is appended, but each of its words is checked alone. `white_kimono` can therefore become `white` if `kimono` is tagged.
- **NAME-009.D4 — the extra calls** (lead, provisional): at most one call per fill word, on thin rows only, through the existing detector and its batching, if any. Nothing else changes.

## NAME-009 — Tasks

- [x] NAME-009.1 — Check the R-NAME-14 fill one word per `entity` call · #367 · Pipeline · acceptance: `tests/unit/naming/test_templates.py`, with a regression test that fails under the joined-span behaviour (a fake detector that tags any multi-word span, as in case (b) of the table on #356) · then TST-020.1's gate re-run (#356) · NAME-009.1.1 `17d58c8` · merged in PR #369

## NAME-009 — Results

- **Lead, at merge (NAME-009.1, PR #369, 2026-12-18):** Reviewer APPROVE (full, at `17d58c8`), Privacy PASS. Pre-push: 3965 passed, 75 deselected; acceptance `test_templates.py` 173 passed. Each fill word goes to the full sanitize alone, the file-derived block keeps its check, `literal`/`regex` run over the joined final stem, and R-NAME-9 and the thin count follow as before. With no deterministic rules passed, the fill keeps the joined check, which fails closed (Q1). `sanitize` answers are cached by exact text within one `render_name` call only (Q2). The regression test uses a fake that tags any multi-word span and fails on the joined code. Status DONE. NAME-009 is done.

## NAME-010 — Requirement (lead, from DOC-031, 2026-12-22)

- **Objective:** a thin name is filled with what the picture shows before its colors, and no name starts or ends with a joining word (R-NAME-9, R-NAME-14).
- **Details:** R-NAME-14's fill appends `{clothing}`, then `{setting}`, then `{colors}` (DOC-031.D1, replacing DOC-027.D3's colors first). R-NAME-9 gains a last step that drops the words on `naming.joining_words` from both ends of the name's own text, repeatedly, so long as they are file-derived (DOC-031.D2).
- **Constraint:** no change to the `entity` check, its labels or its call granularity. The name's own words keep the joined check (DOC-031.D4), and the fill keeps one word per call (NAME-009.D1). No colour list is exempt (DOC-031.D3). No threshold or model tag changes. Synthetic strings only in tests.
- **Implements:** R-NAME-9, R-NAME-14, R-CFG-2.

## NAME-010 — Confirmed reading

- **NAME-010.D1 — only the order changes in the fill** (DOC-031.D1). The stop rule, the skipping of words the name already holds, the whole-field unit (NAME-008.D5) and the per-word check (NAME-009.D1) stay as they are.
- **NAME-010.D2 — the trim is R-NAME-9's last step** (DOC-031.D2; the human's session confirmed on 2026-12-22). It runs after the placeholder and generic-word drops, so it runs before the informative count and again on the filled name. After a drop, the deterministic rules run once more, as for the other R-NAME-9 drops (NAME-007.D6, now in R-NAME-9).
- **NAME-010.D3 — what the trim passes over and what stops it** (DOC-031.D2):
  - passed over and kept: the `nsfw_` prefix and generated numbers (`{seq}`, a collision suffix);
  - kept, and they stop the trim: `{reference}` words (and from M6 `{author}`, `{source}` and `{title}`) and a template's fixed text;
  - an empty `naming.joining_words` turns the trim off.
- **NAME-010.D4 — a name the trim empties** (lead, from the existing rules; the human's session's reading, 2026-12-22, not a new ruling):
  - The trim runs to the end and may leave nothing. It doesn't keep a last joining word.
  - An empty stem has 0 informative words, so R-NAME-14 fills it where the fill applies.
  - If the name is still empty after the fill and the second trim, or the template takes no fill, NAME-001.D4 applies: `short_hash`, with the `nsfw_` prefix still added, and R-NAME-14's `thin_name` flag as usual.
- **NAME-010.D5 — one desk, one after the other.** Both tasks change `classifier/naming/templates.py`, so NAME-010.2 starts from `main` after NAME-010.1 merges. TST-020.1's gate re-run (#356) follows NAME-010.2, with its draw moved to the new first fill field.

## NAME-010 — Tasks

- [x] NAME-010.1 (ffb62cf) — The R-NAME-14 fill order: clothing, then setting, then colors · #376 · Pipeline · acceptance: `tests/unit/naming/test_templates.py`, with a regression test that fails under the old order (a thin name with all three fields: clothing is appended first, and colors only if still short) · NAME-010.1.1
- [x] NAME-010.2 (bc7209a) — Trim joining words at the name's edges (`naming.joining_words`) · #377 · Pipeline · acceptance: `tests/unit/naming/test_templates.py` · after NAME-010.1 merges · tests (DOC-031's Plan plus NAME-010.D4): a joining word at each end, several in a row, one inside the name, a `{reference}` title that starts with one, a template's fixed text, a trailing `{seq}`, the `nsfw_` prefix, a dropped placeholder that leaves a joining word at the end, a name of only joining words that is then filled, the same with nothing to fill from (→ `short_hash`), and an empty list · NAME-010.2.1

## NAME-010 — Results

### NAME-010.1 — Pipeline desk, Widget (#376, branch `name-010.1-fill-order`)

- **NAME-010.1.1:** `_fill_words` appends `{clothing}`, then `{setting}`, then `{colors}` (NAME-010.D1). The stop rule, the skipping of held words, the whole-field unit (NAME-008.D5) and the one-word-per-call check (NAME-009.D1) are unchanged. The docstring is updated.
- **Tests:**
  - new regression test, `test_clothing_comes_first_and_colors_only_if_still_short`: with all three fields, clothing and setting fill the name and colors are never reached; with a higher minimum, colors come last, one word per call in that order. It fails on the old order (checked).
  - updated for the order: the in-order test in `test_templates.py`, the all-placeholder test (`kimono_teal_gold`), the full re-check test (fields swapped, so its point and call list are kept), and `test_name_node.py::test_the_visual_fields_fill_a_thin_name` (`zorp_kimono_teal_gold`).
  - light runs: naming unit 221 passed; `test_name_node.py` 68 passed; lint clean. The pre-push counts are in the PR body.
- **Status:** DONE. **Self-rating:** 9/10, proud yes. The point off: the regression test pins the order through the fill's words and calls, and the name-node db test covers clothing and colors only, not setting.
- **Lead, at merge (PR #380, 2026-12-29):** pre-push: default tiers 3987 passed; acceptance 174 passed. Reviewer / Privacy auditor: APPROVE (full `reviewer`) / PASS. Merged as `6282f02`.

### NAME-010.2 — Pipeline desk, Widget (#377, branch `name-010.2-joining-words`)

- **NAME-010.2.1:**
  - `naming.joining_words` is added to `NamingConfig` and `config.yaml`. Its default is DESIGN §6's list, and `[]` turns the trim off. Entries are checked like `generic_words`: one word each, not all digits.
  - `generic.trim_edges` is R-NAME-9's last step. In `prune_checked`, the drop runs first, then the trim. If either removed a word, the deterministic rules run once, then the drop and the trim run again (NAME-010.D2). This happens on the first pass and on the filled name, so a name the trim empties is filled, or else becomes `short_hash` (NAME-010.D4).
- **How the trim knows a word's source (Q1):**
  - `templates._segments` builds the template's protected pieces beside `_runs`, which the sanitize split depends on and which stays unchanged. Fixed text and `{reference}` stop the trim. A `{seq}` with no file-derived text before it, on the side being trimmed, is passed over and kept.
  - The trim drops only words outside those pieces. When a piece that stops the trim can't be found in the stem, because the rules rewrote or dropped it, the trim doesn't run, so a kept word is never removed.
  - The `nsfw_` prefix and the collision suffix are added after the render, so the trim never sees them.
- **Known limit (Q2, agreed on #377):**
  - `graph/name.py`'s `_final_name` doesn't trim after its suffix re-check, because it can't tell a kept word from a file-derived one.
  - A joining word can reach an end there only when a literal or regex value spans the suffix and its placeholder is dropped.
  - Joining words inside a name still count as informative (Q3).
- **Tests:**
  - unit `test_templates.py`, every case on #377:
    - a joining word at each end;
    - several in a row;
    - one inside the name;
    - a `{reference}` title that starts with one;
    - the template's fixed text;
    - a `{seq}` at either end;
    - the `nsfw_` prefix;
    - a dropped placeholder leaving a joining word at the end;
    - a name of only joining words, then filled;
    - the same with nothing to fill from (`short_hash`, `thin`);
    - an empty list.

    Plus the one deterministic re-check after a drop by the trim, and a rewritten reference that turns the trim off.
  - The existing `max=` cut test now ends a word earlier, and its old stem is pinned with `[]`.
  - unit `test_config.py`: the default list, both in `config.yaml` and left out; `[]`; folding; refused entries.
  - db `test_name_node.py`: two existing rows now lose an edge joining word in the proposed path (the generic-word row, and the placeholder rows with a `{seq}`).
- **Light runs:** naming and config unit 385 passed; `test_name_node.py` 68 passed; lint clean. The first unit run (the Stop hook's) failed the config tests because YAML reads a bare `on` as `true`; `config.yaml` now quotes it, and `test_joining_words_default_as_designed` pins it.
- **Status:** DONE. **Self-rating:** 9/10, proud yes. The point off: where a stopping piece was rewritten, or a file word repeats a protected piece exactly, the trim is conservative and keeps a joining word. That case is tested.
- **Lead, at merge (PR #381, 2026-12-29):** pre-push: default tiers 4006 passed; acceptance 187 passed. Reviewer / Privacy auditor: APPROVE (full `reviewer`) / PASS. Merged as `9607823`. NAME-010 is done.

## NAME-011 — Requirement (lead, from the human's verdict relayed by the human's session, 2026-12-31)

- **Objective:** a name cut by `|max=N` reads as finished, not broken off inside a phrase.
- **Details:** `descriptive` ends with `{detail|max=40}`, which cuts at the last word boundary, so names ended mid-phrase. Found in the human's readability review of a real dry run; described by mechanism only.
- **Constraint:** `max=40` and `naming.joining_words` stay unchanged; `naming.max_len` still caps the name.
- **Implements:** R-NAME-2's filters as amended by DOC-034.D4; C-43 (amends NAME-004.D1).

## NAME-011 — Confirmed reading

- **NAME-011.D1 — the rule** (DOC-034.D4): phrases are split at commas and semicolons; whole phrases are added while they fit in N; the crossing phrase is kept whole within 1.5 × N, else left out; a first phrase longer than 1.5 × N is cut at a word boundary there. A value that fits in N is unchanged. The joining-word trim (R-NAME-9) runs after, as today.

## NAME-011 — Plan

One commit in `classifier/naming/templates.py` (`_cut`), with synthetic unit tests for each branch.

## NAME-011 — Tasks

- [x] NAME-011.1 — `|max=N` ends at a phrase · #389 · Pipeline · acceptance: `tests/unit/naming/test_templates.py` · NAME-011.1 `f0b317a`
- [x] NAME-011.2 — The `_cut` docstring, and leading separators don't count toward N (PR #392's review) · #398 · Pipeline · acceptance: `tests/unit/naming/test_templates.py` · NAME-011.2 `dd83c67`

## NAME-011 — Results

- **Lead, at merge (NAME-011.1, PR #392, 2026-12-31):** Reviewer APPROVE_WITH_MINORS (full, at `f0b317a`), Privacy PASS. Pre-push: 4066 passed, 75 deselected; acceptance 198 passed. Existing NAME-004 tests were rescaled so that 1.5 × N equals the old N, and the PR lists each change. Merged as `ac3c822`. Status DONE. Minors (→ NAME-011.2): the module docstring still describes the old cut; a leading separator counts toward N.
- **Lead, at merge (NAME-011.2, PR #401, 2026-12-31):** Reviewer APPROVE_WITH_MINORS (full, at `dd83c67`), Privacy PASS. Leading separators and punctuation are stripped before the value is measured; the module docstring describes the phrase-end cut. Merged as `61d8778`. Status DONE. NAME-011 is done.
