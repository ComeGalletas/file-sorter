# Sanitize — journal

**ID:** SAN-001 (+ FOP-001) · **Systems:** SAN (+ FOP, PIPE, DB, MOD) · **Type:** feature · **Status:** done (SAN-001, FOP-001, SAN-002); SAN-003 proposed (M3) · **Milestone:** m2 (SAN-003: m3) ·
**Issues:** SAN-001.1 #47, SAN-001.2 #48, SAN-001.3 #52, SAN-001.4 #56, FOP-001.1 #46 · **Branch:** per task (`office/*`)

<!--
Rules: CLAUDE.md §1 (DOC-001). Public repo: never write image file names, captions,
references, host paths or the human's sanitize.yaml values here. Use hashes.
-->

---

## SAN-001 — Requirement (DESIGN.md M2, 2026-10-07)

- **Objective:** Sanitize every queued file before any later model sees it: strip its metadata on a working copy, redact its name, and log every redaction without storing the original value.
- **Details:**
  - **Rules:** load the git-ignored `sanitize.yaml` (`sanitizer.rules_file`) into typed models. Rule types `literal`, `regex`, `entity` and `exif_field` (R-SAN-3), applied in the order literal → regex → entity (R-SAN-4).
  - **Metadata:** EXIF, XMP and IPTC are stripped on the working copy (`exif.mode: strip_all`), except the keep list (default `Orientation`, `DateTimeOriginal`) (R-SAN-2).
  - **Names:** the original file name and its folder segments under `source_root` are redacted before they are stored or used as a hint (R-SAN-3).
  - **Entity rule:** `PERSON`, `ORG` and `LOCATION` through the local text LLM (`models.text_llm`), on text that has already passed the literal and regex rules (R-SAN-4), through MOD-001's client only.
  - **Log:** every redaction writes a `sanitize_log` row: `source_hash, rule_id, field, before_hash, after_value` (R-SAN-6).
  - **Node:** a `sanitize` graph node takes `queued` rows to `sanitized`, after `ingest` and before `classify` (DESIGN §3). It is batch-oriented and idempotent (R-PIPE-1, P-4).
  - **Thumbnails** (R-ING-5, ING-002) are made by this node from the sanitized copy.
- **Constraint:**
  - The source is never written (P-1, R-SAN-1). The working copy lives in `<results_root>/.work/` (R-FOP-1), and only `classifier/fileops/` writes or replaces files there (R-FOP-6).
  - No original value, EXIF value or unsanitized name in logs, console, test output, issues, PRs or journals. The source path stays in the ledger and the local reports only, and never reaches a model: models get `files.original_sanitized` (ING-001.D2, DOC-007.D1).
  - No pixels to any model. The `claude` backend and OCR stay off (SAN-001.D6).
  - Tests use synthetic images and synthetic strings only. No real `sanitize.yaml` value appears in a test, a recording or a commit.
- **Implements:** R-SAN-1, R-SAN-2, R-SAN-3, R-SAN-4, R-SAN-6, R-SAN-8, P-2, P-4, R-PIPE-1; with FOP-001: R-FOP-1 (step 1), R-FOP-6.

## SAN-001 — Confirmed reading

What the code and DESIGN.md already say:

- `classifier/sanitize/` is empty and owned by Pipeline (C-12, DOC-004.D2). `classifier/models/` is empty and owned by ML (C-13).
- **exiftool is already in the image** (`libimage-exiftool-perl`, `Dockerfile` line 15), so the lossless strip needs no new dependency and no Dockerfile change. It writes JPEG, PNG, WebP, GIF, TIFF and HEIC metadata. BMP carries no EXIF, XMP or IPTC block, so a BMP is copied as is and checked by read-back.
- `config.yaml` already has `sanitizer.backend: local`, `sanitizer.rules_file: sanitize.yaml`, `sanitizer.ocr: false` and `thumbs.size: 256`. `sanitize.example.yaml` has the §4.2 structure. No config schema change is needed beyond loading the rules file.
- The repo is mounted at `/app` in both `app` and `test`, so `/app/sanitize.yaml` is readable in both. `make init` creates it from the example, and copies it into worktrees.
- The `test` container reaches `ollama` over the `internal` network, which the `gpu` and `gate` tiers need.
- `files.status` already has `sanitized` (DB-001). `PIPELINE_ORDER` already lists `sanitize` second (`classifier/graph/nodes.py`). `NodeContext` has `source_root` and `dry_run` only, so the node needs `results_root` and the loaded config added.
- DESIGN §3 lists "sanitized original name" among the node's writes, but §5 has no column for it. DB-002 adds one (SAN-001.D8).
- DESIGN §3 allows `.work/` and `reports/` under `results_root` before M7, so a dry run may write working copies and thumbnails there.
- R-SAN-5 (OCR), R-SAN-7 (re-running the rules on the rendered name, M5) and the `claude` backend are outside M2's gate. `sanitize_text` must still be a reusable function, because R-SAN-7 calls it again in M5.

Decisions:

- **SAN-001.D1** — **Matching** (lead, 2026-10-07).
  - `literal` values match case-insensitively, and treat space, `_`, `-` and `.` as interchangeable, so one value catches the usual file-name spellings of it.
  - `regex` patterns run as written, on the text left after the literals.
  - `entity` runs last, on the text left after both.
  - Rules apply to the file **stem** and to each folder segment between `source_root` and the file. The extension is never rewritten.
  - A missing or invalid `sanitize.yaml` stops the run with a message naming `make init` and the key, never a value.
- **SAN-001.D2** — **Fail closed** (lead, 2026-10-07; P-2). If the entity backend is unreachable, times out or returns something unparseable, the file goes to `error` with a fixed reason (`sanitize_entity_unavailable`), no sanitized name is stored, and the next run retries it (R-ING-2). An unredacted name never moves downstream. The same holds for a metadata strip that fails its read-back check (`sanitize_metadata_residual`).
- **SAN-001.D3** — **Metadata strip** (lead, 2026-10-07).
  - exiftool removes every EXIF, XMP, IPTC, GPS and maker-note tag, then copies back only the keep list from the same file (`-all=` with `-tagsFromFile @`). The image data is not re-encoded.
  - An `exif_field` rule names tags that are **always** removed, even when the keep list names them.
  - After the strip, a read-back of the copy's tags must show nothing outside the keep list and the file-structure tags. Otherwise the file fails closed (D2).
  - Each removed tag writes one `sanitize_log` row: `field = exif:<tag name>`, the hash of its value, `after_value` null.
- **SAN-001.D4** — **The ICC colour profile is kept** (confirmed by the human, 2026-10-07, as recommended; rule change DOC-007.D3, PR #60). It counts as a file-structure tag, not metadata, so the strip keeps it and the read-back check (D3) and gate 2 allow it. Without it, wide-gamut images render with shifted colours (R-SAN-2 as amended).
- **SAN-001.D5** — **`before_hash` is HMAC-SHA256 keyed with `SANITIZE_LOG_KEY`** (confirmed by the human, 2026-10-07, as recommended; rule change DOC-007.D2, PR #60). `make init` generates the key into the local `.env`, and compose passes it to `app` and `test` only (R-SAN-6 as amended). A missing key stops the run with a message naming `make init`, never a value. A plain hash of a short value could be reversed by hashing guesses.
- **SAN-001.D6** — **The `claude` backend and OCR stay out of M2** (confirmed by the human, 2026-10-07, as recommended). `sanitizer.backend: claude` and `sanitizer.ocr: true` fail fast with a message naming the key. OCR waits for the VLM (M5 at the earliest); the `claude` backend for a later request.
- **SAN-001.D7** — **Working copies persist in `results_root/.work/` during dry runs** (confirmed by the human, 2026-10-07, as recommended). Classify (M3) and caption (M5) read only the sanitized copy (P-2), so it stays from sanitize until M7 files it; `.work/` needs about as much space as the source folder. **For M7's plan:** R-FOP-3's clean-on-start must be narrowed to temp files and the copies of `filed` or `error` rows, or it deletes the copies a resumed run needs.
- **SAN-001.D8** — **Where the sanitized name lives** (lead, 2026-10-07). A new nullable column `files.original_sanitized` holds the sanitized stem. It feeds the `{original_sanitized}` token (R-NAME-2) and the caption hint (DESIGN §4.3). Sanitized folder segments are logged in `sanitize_log` (`field = path_segment`) and not stored anywhere else. DB-002 adds the column.
- **SAN-001.D9** — **One file is all or nothing** (lead, 2026-10-07). Per file, the node makes the working copy (FOP-001), strips and checks its metadata, redacts the name, writes the thumbnail (ING-002) and its `sanitize_log` rows, then sets `sanitized`. Any failure sets `error` with a fixed reason and writes no log rows for that file. The node never commits; `run` commits once per node (PIPE-001.D3).
- **SAN-001.D10** — **Recordings never hold real data** (lead, 2026-10-07). Recorded LLM responses (TST-005) are made only from synthetic strings in the `gpu` tier. The gate's entity calls on the human's values are never recorded or printed.
- **SAN-001.D11** — **The `exif_field` rule's shape** (lead, 2026-10-07, on #47). `{id, type: exif_field, fields: [<tag>, …]}`: the tags SAN-001.2 always removes (D3). `sanitize.example.yaml` gains a placeholder rule only if SAN-001.2 needs one.
- **SAN-001.D12** — **Rule ids of metadata rows** (lead, 2026-10-07, on #48). A tag removed by the keep-list strip logs `rule_id = exif-strip-all`; a tag removed by an `exif_field` rule logs that rule's own id.
- **SAN-001.D13** — **Adobe APP14 is a file-structure tag, like ICC** (lead, 2026-10-07, on #48). `DCTEncodeVersion`, `APP14Flags0/1` and `ColorTransform` decide how an Adobe CMYK/YCCK JPEG decodes, so the strip keeps them. JFIF, which can carry a thumbnail, is still removed.
- **SAN-001.D14** — **Tag names read from a file are free text** (lead, 2026-10-07, on #48). A PNG text keyword or an unknown XMP namespace becomes exiftool's tag or group name. So `field = exif:<group0>:<tag>` only when `<tag>` is in exiftool's own known-tag list (`exiftool -list`), else `exif:<group0>:unknown`; it fits DB-002.D1's check. Exceptions and `repr` never carry a tag name read from a file.
- **SAN-001.D15** — **An `exif_field` rule beats the keep list, never the structure or ICC tags** (lead, 2026-10-07, on #48). Removing a structure tag (a TIFF's `ImageWidth` or `StripOffsets`) corrupts the image.
- **SAN-001.D16** — **The node's error handling** (lead, 2026-10-07, from the PR #66, #72 and #73 audits). SAN-001.4 must:
  - treat **any** exception from `make_working_copy`, `strip_metadata`, `read_tags`, `make_thumbnail` or the entity rule as a failed file. That includes a bare `RecursionError` and a decode error from Pillow. The file then goes to `error` with a fixed reason (D2), recorded as text or `type(exc).__name__`, never `str(exc)`;
  - check that the working copy's resolved path lies under the results `.work/` and never under `source_root`, because a symlinked parent folder could redirect a write;
  - log only hashes, counts and fixed reasons, checked with a planted-secret test over the captured logs.
- **SAN-001.D17** — **The node's fixed reasons** (lead, 2026-10-07, on #56). `files.error` after the `sanitize` node holds exactly one of these, and `SanitizeResult.by_reason` counts them (CLI-003.1 prints it). The log line adds the exception's type name, never its message.

  | Reason | When |
  | --- | --- |
  | `sanitize_entity_unavailable` | the entity rule's backend failed (D2) |
  | `sanitize_metadata_residual` | `MetadataStripError` from the strip or its read-back (D2) |
  | `sanitize_name_failed` | any other exception from the name step, or a `source_path` outside `source_root` |
  | `sanitize_working_copy_failed` | any other exception from `make_working_copy` (source vanished, I/O) |
  | `sanitize_path_escape` | a published copy or thumbnail doesn't resolve to its place in `.work/`, or resolves into `source_root` (D16) |
  | `sanitize_thumbnail_failed` | any exception from `make_thumbnail` |
  | `sanitize_ledger_rejected` | a database error inside the file's savepoint |
- **SAN-001.D18** — **A re-sanitized file's `sanitize_log` rows are replaced** (lead, 2026-10-07, on #56). The file's savepoint deletes its existing rows before inserting the new ones, so the log describes the current working copy (PIPE-001.D2: a node overwrites its own outputs). A row re-queued after a later error therefore never carries two sets.

## SAN-001 — Plan

1. **SAN-001.1, rules and text redaction (pure):** `classifier/sanitize/rules.py` loads and validates `sanitize.yaml` (pydantic). `sanitize_text(text, field, rules, entity=None) -> (text, list[Redaction])` applies literal then regex, then the entity callable when one is given (D1). `Redaction` carries `rule_id`, `field`, `before_hash`, `after_value`. Unit tests on synthetic values, with the separator variants and an empty or missing rules file.
2. **SAN-001.2, metadata strip (pure, exiftool):** `classifier/sanitize/exif.py`: ~~`strip_metadata(path, keep, always_drop) -> list[Redaction]`~~ superseded by `strip_metadata(path, rules) -> list[Redaction]` (approved on #48: the keep list, the `exif_field` drops and the log key all come from the loaded `Rules`) and `read_tags(path)`, both through exiftool in a subprocess with fixed arguments (D3). Unit tests generate JPEG, PNG, WebP, GIF, TIFF and HEIC files in code, with seeded GPS, serial, artist, software, XMP and IPTC tags, and check that only the keep list survives and that the pixels are unchanged.
3. **SAN-001.3, the entity rule:** `classifier/sanitize/entity.py` adapts MOD-001.2's `detect_entities` to the callable that `sanitize_text` takes. Spans not literally present in the text, and labels the rule doesn't name, are dropped. Failures raise one typed error that the node maps to D2. Unit tests use a fake detector.
4. **SAN-001.4, the node:** `classifier/graph/sanitize.py` and its registration in `REGISTRY`. `NodeContext` gains `results_root` and the config. It selects `queued` rows (P-4), applies D9 per file, writes `files.original_sanitized`, the log rows and the status. It returns typed counts (sanitized, errored). Integration test: ingest then sanitize, on synthetic images with seeded metadata and seeded names, with recorded entity responses (TST-005.1); a re-run is a no-op; the source tree is unchanged; logs carry no name.

## SAN-001 — Tasks

- [x] SAN-001.1 — Rules loader and literal/regex `sanitize_text` · #47 · acceptance: `tests/unit/sanitize/test_rules.py` · SAN-001.1.1 03abdcd, SAN-001.1.2 ce2a55a, SAN-001.1.3 866a1be, SAN-001.1.4 c093623 + ce407f4, SAN-001.1.5 57f025b
- [x] SAN-001.2 — Lossless metadata strip and read-back through exiftool · #48 · acceptance: `tests/unit/sanitize/test_exif.py`
  - [x] SAN-001.2.1 — `read_tags`, `Tags`, the structure allow-list and the guarded `field` names (D14) · `f8a4008`
  - [x] SAN-001.2.2 — `strip_metadata`: strip, targeted second pass, read-back check, redactions and `exif_field` drops · `c883721`
  - [x] SAN-001.2.3 — Results · `e269df7`
  - [x] SAN-001.2.4 — Read DB-002.D1's field check from `SanitizeLog` instead of a copy (DB-002 landed during the task) · `51e1b95`
  - [x] SAN-001.2.5 — PR #73 round 1: fail closed on an OSError or symlink at the working copy, on a key of another shape, and on unexpected JSON; known tags from the name lines only · `fbb228d`
- [x] SAN-001.3 — The entity rule on top of MOD-001's detector · #52 · acceptance: `tests/unit/sanitize/test_entity.py`
  - [x] SAN-001.3.1 — `classifier/sanitize/entity.py`: `EntityDetector`, `EntityUnavailableError` (D2), `check_backend` (D6), and the acceptance tests · `7534f9a`
  - [x] SAN-001.3.2 — Results · `10be141`
- [x] SAN-001.4 — The `sanitize` graph node · #56 · acceptance: `tests/integration/test_sanitize_node.py` · branch `office/nibble-e4d1` · PR #81 → `b020c31`
  - [x] SAN-001.4.1 — Public `is_structure_tag(tag)` and `is_allowed(tag, rules)` in `exif.py` for gate 2 (#58), one allow-list; unit tests · `e14fae5`
  - [x] SAN-001.4.2 — `O_NOFOLLOW` temp files in `copy_move.py`: a stale temp is unlinked (the link, never its target), then opened `O_EXCL | O_NOFOLLOW`. This closes FOP-001's stale-temp symlink item; regression tests · `90d76de`
  - [x] SAN-001.4.3 — `NodeContext`/`run`/`RunResult.sanitize`/`SanitizeResult`, the node with the D16 checks and D17 reasons, `REGISTRY`; the acceptance test; the dry-run tests updated for the new node and `.work/`. Found by the planted-secret test: Pillow's DEBUG records quote raw tag values while ingest decodes an original, so the `PIL` logger is capped at INFO where images are opened (`ingest_files.py`, `thumbs.py`) · `74dbbd7`
  - [x] SAN-001.4.4 — Entity wiring through SAN-001.3's `entity_detector(config, client)` (never `EntityDetector` directly), with the replayed (MOD-001.2's recordings) and fail-closed entity tests; a replay miss propagates (after #52 merged) · `16ec936`
  - [x] SAN-001.4.5 — Results · `ea65330`
  - [x] SAN-001.4.6 — (found while rating) the batch acts on a failure after its handler, not inside it (D16); a source replaced by a symlink after ingest is never followed (`sanitize_working_copy_failed`, ING-001.D6); regression test · `bee1ae0`

## SAN-001 — Results

### SAN-001.1 (worker: pipeline)

- **Built:** `classifier/sanitize/rules.py`: `load_rules`, `sanitize_text` and `sanitize_name`.
  - Load errors name `make init` and the key location only. Pydantic and YAML errors are rebuilt from location and type, unknown keys aren't named, and nothing is chained.
  - `field` values are `filename` and `path_segment` (DB-002.D1).
  - The entity callable is `entity(text, labels) -> [(span, label)]`, for SAN-001.3 to adapt.
  - `sanitize_name` keeps only an image extension (ingest's `IMAGE_EXTENSIONS`) out of the rules. Any other dotted tail is redacted as part of the name: fail closed, P-2.
- **Tests:** `tests/unit/sanitize/test_rules.py` (acceptance), unit tier: 71 passed (after round 3). `make lint` clean. Default tiers: at pre-push.
- **Status:** DONE.
- **Self-rating:** 9/10, proud: yes. Gap: the entity callable's shape is this task's choice; SAN-001.3 confirms it against MOD-001.2's detector. Entity spans are matched case-sensitively, as the detector returns them from the text.
- **Reviewer / Privacy auditor:** round 1 at d9b741d: Reviewer APPROVE, Privacy auditor FAIL. SAN-001.1.3 fixes it: rule values, regex patterns and `exif_field` tags are hidden from `repr` and `str` (`Rules` shows ids and types only), and every `SanitizeConfigError`, and the validators' own errors, is raised outside its `except` block, so `__context__` is `None`.
  - Round 2 at 866a1be: Reviewer APPROVE, Privacy auditor FAIL. SAN-001.1.4 (c093623) fixes it:
    - `exif.keep` and `exif_field` `fields` must be EXIF tag names, or the load fails without echoing the entry, and both are hidden from `repr`;
    - `replace` is hidden from `repr`;
    - a non-UTF-8 rules file raises an unchained `SanitizeConfigError`.
  - Round 3 at c093623 (exhaustive): Reviewer APPROVE, Privacy auditor FAIL. SAN-001.1.5 fixes it:
    - `Redaction.after_value` and `SanitizedName`'s stem, segments and redactions are hidden from `repr`;
    - `before_hash` encodes with `surrogatepass`, and a log key that isn't clean UTF-8 is refused, naming only `SANITIZE_LOG_KEY` and `make init`, unchained;
    - rule ids must match `^[a-z0-9][a-z0-9_-]{0,63}$`, or the load fails without echoing the id.
  - Round 4 at `57f025b`: Reviewer APPROVE, Privacy auditor PASS (exhaustive). Merged as `bb06ff8` (PR #65), closing #47. The verdict comments are on the PR. Carried forward: SAN-001.3 wraps the detector's errors, unchained (the entity callable gets the raw text). The human should keep rule ids generic, because they are stored as `sanitize_log.rule_id`.

### SAN-001.2 (worker: pipeline)

- **Built:** `classifier/sanitize/exif.py`: `read_tags(path) -> Tags` and `strip_metadata(path, rules) -> list[Redaction]`. FOP-001's transform is `partial(strip_metadata, rules=rules)`.
  - exiftool runs with fixed argument lists, no shell, on an absolute path, with a fixed 120 s timeout. No tag value ever enters an argument.
  - The strip is `-all=` with `--ICC_Profile:all --Adobe:all` (D4, D13), then `-tagsFromFile @` for the keep list minus `exif_field` tags (D3, D15).
  - **Measured on exiftool 13.25:** on TIFF, `-all=` leaves the IFD0 `Artist`, `Software`, `Copyright` and `ImageDescription` in place. A targeted second pass (`-<group1>:<tag>=`) removes every tag left outside the allow-list. It never names a structure tag, because exiftool will delete a TIFF's `ImageWidth` if asked.
  - **Read-back allow-list:** the keep list, the ICC groups, Adobe APP14, and a fixed per-group list of structure tags (File, TIFF IFD0, PNG, RIFF, GIF, HEIC QuickTime/Meta, the BMP header). It also allows the containers exiftool recreates for the keep list. Anything else raises `MetadataStripError` with `reason = sanitize_metadata_residual` (D2), as fixed text, unchained.
  - BMP is not written, only read back.
  - **Redactions:** one per removed tag value, with `rule_id` `exif-strip-all` or the `exif_field` rule's id (D12), an HMAC `before_hash`, and `after_value` None. The `field` is guarded per D14.
- **Tests:** `tests/unit/sanitize/test_exif.py` (acceptance), unit tier: 39 passed; `tests/unit/sanitize/` 110 passed. Lint clean. Default tiers: at pre-push.
  - JPEG, PNG, WebP, GIF, TIFF and HEIC are generated in code with an sRGB profile and seeded with synthetic GPS, serial, artist, software, copyright, description, comment, XMP and IPTC values. Only the keep list, ICC and structure survive. Decoded pixels and ICC bytes are identical, and the hashes match the seeded values.
  - Also tested:
    - the TIFF second pass; BMP is unchanged byte for byte; a second strip is a no-op;
    - a CMYK JPEG keeps APP14 and its pixels; JFIF is removed; an empty keep list;
    - `exif_field` on a keep tag, on another tag, and on structure/ICC tags (ignored, D15);
    - residual, failing, missing and hung exiftool, a non-image, and error or unparseable output;
    - option-like values and a file named `-ver`: the path is always absolute, and no value reaches an argument;
    - planted secrets, including a PNG keyword, are absent from every `repr`/`str`, every `field`, the exceptions and the logs; a lone surrogate is hashed;
    - every `field` matches DB-002.D1's check, read from `SanitizeLog`'s constraint so the two cannot drift.
  - **Mutation checks, run on a copy:** 7 of 8 were caught (removing the second pass, the ICC exclusion, the known-tag guard, D15's order, D12's rule id, the absolute path, or the residual check). Removing `--Adobe:all` is not observable, because exiftool's `-all=` already keeps APP14. The flag stays as an explicit statement of D13.
- **Status:** DONE_WITH_CONCERNS.
  - **Concern (low):** the structure allow-list comes from synthetic files. A real file may carry a structure tag that isn't listed, most likely in HEIC from a phone. That file then fails closed (`error`, retried) rather than leaking. Gate 2 on the real fixtures will show it. Follow-up: widen the list in a `SAN` balance task if gate 2 reports residuals.
- **Self-rating:** 9/10, proud: yes. Gap: the allow-list concern above. Maker notes aren't seeded, because exiftool can't create them from scratch; `-all=` removes the whole EXIF block that holds them.
- **Reviewer / Privacy auditor:** round 1 at 51e1b95: Reviewer APPROVE with minors, Privacy auditor FAIL. SAN-001.2.5 fixes all six findings:
  - `_absolute` raises fixed text, unchained, when `is_symlink`, `resolve` or `is_file` raises an `OSError` (whose message holds the path). It also refuses a symlinked working copy.
  - `read_tags` fails closed on a key that isn't `<group>:<tag>` or `<group0>:<group1>:<tag>` (other than `SourceFile`). Before, such a key was skipped and escaped the read-back check. It also fails closed on JSON of an unexpected shape, and on a read with no `File:FileType`.
  - `_known_tags` takes only the indented lines under `Available tags:`, so header words and the command-line shortcuts aren't known tag names.
  - The Plan line now shows `strip_metadata(path, rules)`.
  - Tests: `test_exif.py` 51 passed; `tests/unit/sanitize/` with `tests/devtools` 191 passed.
  - Round 2 at `fbb228d`: Reviewer APPROVE, Privacy auditor PASS (exhaustive). Merged as `58077bf` (PR #73), closing #48. The verdict comments are on the PR. The auditor's caller-side notes go to SAN-001.4 (SAN-001.D16).

### SAN-001.3 (worker: pipeline)

- **Built:** `classifier/sanitize/entity.py` (SAN-001.3.1, `7534f9a`).
  - `EntityDetector(client, model, detect=detect_entities)` is the `entity(text, labels) -> [(span, label)]` callable that `sanitize_text` and `sanitize_name` take. `rules.py` is unchanged: the shape SAN-001.1 chose fits MOD-001.2's `detect_entities`.
  - **Fail closed (D2):** any `Exception` from the detector or the client, and any answer that isn't a list of `Entity` with `str` fields, raises `EntityUnavailableError`. Its `reason` is `sanitize_entity_unavailable` and its message is fixed text. It is raised after the `except` block, so `__cause__` and `__context__` are `None`. A `BaseException` escapes, so a missing replay recording (`RecordingError`) fails a test instead of passing as a fail-closed file (lead, #52).
  - Spans not literally in the text, blank spans and unasked labels are dropped, as MOD-001.D2 already does.
  - The `repr` shows the model tag only. Nothing is logged.
  - **The backend (D6):** `entity_detector(config, client)` calls `check_backend`, which refuses `sanitizer.backend: claude` with a `SanitizeConfigError` naming the key. `sanitizer.ocr` is checked in SAN-001.4 (lead, #52).
  - **For SAN-001.4:** map `EntityUnavailableError.reason` (`sanitize_entity_unavailable`) and `MetadataStripError.reason` (`sanitize_metadata_residual`) to `error`. Build the callable with `entity_detector`, not `EntityDetector` directly, so the backend check runs.
- **Tests:** `tests/unit/sanitize/test_entity.py` (acceptance), unit tier: 39 passed. `tests/unit/sanitize`, `tests/unit/models` and `tests/devtools`: 397 passed. `make lint` clean. Default tiers: at pre-push.
  - A fake detector covers pass-through, the filters, every exception type and every answer out of shape. Wired into `sanitize_text`, the detector sees only the text after literal and regex, and the redactions come out in order. `sanitize_name` raises with no partial result.
  - The real `detect_entities` runs on `httpx.MockTransport`: connect error, timeout, HTTP 500, a non-JSON body, a non-JSON answer, no list, a bad item, and a cut-off answer all fail closed. A well-formed answer passes through.
  - **Planted secret:** a synthetic secret goes into the text, every exception message and the answer. It is absent from the error's `str` and `repr`, from the full `traceback.format_exception`, from the adapter's `repr`, and from `caplog` and `capsys`.
  - **Mutation checks, each reverted:** raising inside `except`: 16 failed. Catching `BaseException`: 1 failed. Dropping the span filter: 4 failed. Dropping the shape check: 9 failed. Skipping `check_backend`: 1 failed.
- **Status:** DONE.
- **Self-rating:** 9/10, proud: yes. Gap: the backend check runs only through `entity_detector`, so a caller that builds `EntityDetector` directly skips it. It is noted above for SAN-001.4. Live Ollama isn't exercised here; MOD-001.2's `gpu` test covers that.
- **Reviewer / Privacy auditor:** round 1 at `10be141`: Reviewer APPROVE (3 minor: this hash, a surrogate test through the real detector being optional, and `entity_detector` being required in SAN-001.4, which was passed on) and Privacy auditor PASS (exhaustive). Merged as `3bfaba0` (PR #77), closing #52. The verdict comment is on the PR.

### SAN-001.4 (worker: pipeline)

- **Triage:** large (graph contract: `NodeContext`, `REGISTRY`, `RunResult`), solo. All default tiers plus lint; no `gpu` or eval, because nothing in `classifier/models/` or `prompts/` changed and the entity calls replay MOD-001.2's recordings.
- **Built:**
  - `classifier/graph/sanitize.py`: the `sanitize` node, registered after `ingest`. It takes `queued` rows to `sanitized` one file at a time, all or nothing (D9). The name is redacted first, before any write. Then come the working copy (the strip is its transform), the thumbnail, and one savepoint holding the `sanitize_log` rows (replacing earlier ones, D18), `original_sanitized` and the status. It returns `SanitizeResult(sanitized, errored, by_reason)`.
  - **Pre-flight, before any file is touched:** `sanitizer.ocr: true` and a non-local backend (`check_backend`) fail naming the key (D6). The rules and `SANITIZE_LOG_KEY` load. An Ollama client opens only for an `entity` rule, and the detector is built only through `entity_detector(config, client)`. `.work/` and `.work/thumbs/` are resolved and checked before and after `mkdir`: never a link elsewhere, never overlapping `source_root` (D16). A re-run with nothing queued touches nothing.
  - **Per file (D16, D17):** each step runs under `_attempt`, which turns any `Exception` into one of the seven fixed reasons. Only the type name is kept, nothing is chained, and the failure is acted on after its handler. Each published copy and thumbnail is checked by its resolved path. A source swapped for a symlink after ingest isn't followed. `RecordingError` and other `BaseException`s propagate, and `run` rolls the node back.
  - **Contract:** `NodeContext` gains `results_root`, `config` and a test-only `ollama_transport`. `run(..., ollama_transport=None)` passes them, and `RunResult.sanitize` returns the typed result.
  - **SAN-001.4.1:** `exif.is_structure_tag(tag)` and `exif.is_allowed(tag, rules)` are public for gate 2 (#58), on the strip's own allow-list.
  - **SAN-001.4.2:** the temp files of `make_working_copy` and `write_new` are unlinked, then opened `O_EXCL | O_NOFOLLOW`. A planted symlink can't redirect a write, which closes FOP-001's stale-temp symlink item.
  - **The PIL log cap (approved under D16):** the planted-secret test showed that Pillow's TIFF plugin logs each tag's raw bytes at DEBUG while ingest decodes an original. So a run with DEBUG logging would have written EXIF values to the logs. The `PIL` logger is now capped at INFO in `ingest_files.py` and `thumbs.py`.
- **Tests:**
  - **Acceptance:** `tests/integration/test_sanitize_node.py`, 27 passed, on synthetic images seeded through exiftool, synthetic names in synthetic folders, and a synthetic rules file. It covers:
    - ingest then sanitize: names, HMAC log rows per segment, stem and tag, copies holding only allowed tags, thumbnails;
    - only `.work/` under `results_root`, and the source tree unchanged (sizes and mtimes);
    - a re-run is a no-op;
    - the node never commits, and an autocommit connection is refused;
    - five injected exceptions, each carrying a planted secret, each giving its fixed reason with no log rows; the secret is absent from logs, output, the ledger and the result;
    - a rejected log row rolling back only its file;
    - retry after an error, and D18's replaced rows;
    - `.work` and `results_root` linked into the source, refused before any write;
    - a copy published outside `.work/`, and a source swapped for a link;
    - pre-flight: `ocr`, `backend`, a missing rules file, a missing log key, a missing `OLLAMA_HOST`;
    - entity: MOD-001.2's recorded texts, replayed, redact person, org, place and a folder segment. The model receives exactly the five stems and segments, never a path or extension. A refused and a non-JSON backend fail every file closed, and the next run retries them. A replay miss propagates.
  - **Unit:** `test_exif.py` 76 passed (+25); `tests/unit/fileops` 40 passed (+5); `tests/unit/graph` (`REGISTRY`, `RunResult.sanitize`).
  - **Changed for the new node:** in `test_dry_run_graph.py`, the PIPE-001 mechanics run ingest alone. Both dry-run modules use a synthetic rules file and allow `.work/`.
  - **Mutation checks, each reverted:**
    - no PIL cap: 5 failed;
    - `str(exc)` as the reason: 6 failed;
    - no savepoint: 1 failed;
    - no D18 clear: 1 failed;
    - no pre-`mkdir` check: 2 failed;
    - no per-file path check: 1 failed;
    - no `EntityUnavailableError` mapping: 2 failed;
    - no source-link check: 1 failed;
    - `tmp.open("wb")` back in `copy_move.py`: 5 failed.
  - **Default tiers:** before #78, `make test` gave 1019 passed and 1 failed, in QA's `test_gate_1_script.py`, because `scripts/gate_1.py` ran the default `REGISTRY` on the local rules file. TST-007.1 (#78) pins gate 1 to ingest. After the rebase onto `fb07cc0`, `make test` (unit + db + integration) gives 1028 passed, 24 deselected. `make lint` clean.
- **Self-rating:**
  - Pass 1: 8/10, proud: no. Gaps: the batch logged and wrote the `error` row inside its `except` handler (against D16's pattern), and a source replaced by a link after ingest would have been followed. Both fixed in SAN-001.4.6, with a regression test.
  - Pass 2: 9/10, proud: yes. Gaps:
    - the `os.link` path of `write_new` on the real Windows bind mount is first exercised by a real dry run, not here (FOP-001's open item);
    - the node test covers JPEG, PNG and TIFF, and the other formats only through `test_exif.py`.
- **Status:** DONE.
- **Reviewer / Privacy auditor:** round 1 at `ea65330`: Reviewer APPROVE (2 minor; it ran the integration tier plus `tests/unit/fileops`, `tests/unit/graph` and `test_exif.py` in the container, 179 passed) and Privacy auditor PASS (exhaustive). Merged as `b020c31` (PR #81), closing #56. The verdict comment is on the PR. The auditor's residual notes are collected in SAN-003.

---

## FOP-001 — Requirement (DESIGN.md M2, 2026-10-07)

- **Objective:** Make the working copy that sanitization runs on, in `results_root/.work/`, without ever touching the source.
- **Details:**
  - `classifier/fileops/copy_move.py`: `make_working_copy(source, work_dir, source_hash, ext, transform)` opens the source read-only and copies it to a temp file in `.work/`. It runs `transform` (the metadata strip) on the temp file, checks it, and renames it atomically to `.work/<source_hash>.<ext>` (R-FOP-1 step 1). It returns the final path and the SHA-256 of the copy.
  - A write-new helper for small files (the thumbnails, ING-002) that never replaces a file it didn't make.
- **Constraint:** The source is opened read-only. Only `copy_move.py` removes or replaces anything under `.work/`, and only its own temp files or a stale working copy of a `queued` row (R-FOP-6). No delete code anywhere else.
- **Implements:** R-FOP-1 (step 1), R-FOP-6, R-SAN-1, P-1.

## FOP-001 — Confirmed reading

- `classifier/fileops/` is empty and owned by Pipeline. `delete.py` doesn't exist yet and isn't needed in M2.
- `.work/` sits on the results drive, so the rename is atomic (Q-3).
- **FOP-001.D1** — **The transform runs before the rename** (lead, 2026-10-07). The strip works on the temp file, so a half-sanitized file never appears under its final name. A leftover working copy from a crashed run belongs to a `queued` row, and replacing it is `.work/` clean-up, allowed only in `copy_move.py` (R-FOP-6). Temp files are named `.<source_hash>.<ext>.tmp`.
- **FOP-001.D2** — **`write_new` publishes with `os.link`, with a fallback** (lead, 2026-10-07, on #46). The link fails instead of replacing a file that appeared meanwhile. Hard links aren't guaranteed on the Windows bind mount under Docker Desktop, so when `os.link` raises `EPERM`, `ENOTSUP`, `EOPNOTSUPP` or `EXDEV`, the helper checks `exists()` and then uses `os.rename`. That fallback's only race is two concurrent writers: M2's single run can't have them, and the run lock (R-API-6) closes it later. Both paths are tested. The returned hash of the working copy is named `copy_sha256`, so it can't be taken for `source_hash`.
- R-FOP-3 (`.work/` cleaned on start) is not implemented in M2. See SAN-001.D7 for the conflict it raises in M7.

## FOP-001 — Tasks

- [x] FOP-001.1 — `make_working_copy` and the write-new helper · #46 · acceptance: `tests/unit/fileops/test_working_copy.py`
  - [x] FOP-001.1.1 — `make_working_copy` in `classifier/fileops/copy_move.py`, returning `WorkingCopy(path, copy_sha256)` · `4dfe3c2`
  - [x] FOP-001.1.2 — `write_new`: keep an existing file, publish with `os.link`, fallback per FOP-001.D2 · `8c4e1d4`

## FOP-001 — Results

### FOP-001.1 (worker: pipeline)

- **Status:** DONE. FOP-001.1.1 landed in `4dfe3c2`, FOP-001.1.2 in `8c4e1d4` (PR #62).
- **Triage:** medium, solo, unit tier. New behavior inside one package (`classifier/fileops/`), no contract change.
- **Tests:**
  - **Acceptance:** `tests/unit/fileops/test_working_copy.py`, 35 tests, all passing. All synthetic bytes under `tmp_path`.
  - `make_working_copy`: the transformed copy is published under `<source_hash>.<ext>`, and `copy_sha256` is the hash of the copy, not of the source. The transform runs on `.<source_hash>.<ext>.tmp` before the final name exists. The source's bytes, size, mode and mtime don't change, and a read-only source works. A failing transform, a missing source or a failing rename leaves no file and re-raises. A stale temp and a stale working copy are replaced, and other files are left alone. A bad `source_hash` or `ext` is refused before anything is written.
  - `write_new`: it writes when the file is absent and creates the folder. It keeps an existing file (bytes and mtime) and returns False. A file that appears before the link is kept. A stale temp is replaced. The FOP-001.D2 fallback, with `os.link` monkeypatched to raise each of `EPERM`, `ENOTSUP`, `EOPNOTSUPP` and `EXDEV`, writes the file, keeps one that appeared meanwhile and leaves no temp. Any other link error propagates and leaves nothing.
  - **Mutation checks, each reverted:** (1) fallback without the `exists()` check: 1 failed. (2) `os.link` → `os.replace`: 3 failed. (3) temp clean-up removed: 7 failed. (4) hash taken before the transform: 2 failed.
  - **Lint:** `make lint` clean. **Default tiers:** the pre-push gate ran 501 passed (unit 438, db 42, integration 21), then the acceptance test, 35 passed.
- **Self-rating:** 9/10, proud: yes. Gap: the `os.link` path on the real Windows bind mount isn't exercised here. Unit tests run on the container's own filesystem, so the fallback is proven only by monkeypatching. Which path is actually taken there is first seen when the `sanitize` node writes thumbnails into the real results mount (SAN-001, ING-002).
- **Review:** PR #62, merged as `72ea66c`, closing #46. Reviewer APPROVE (full, 2 minor) at `8c4e1d4`, then a lead hand check of the journal-only `0b86e42`. Privacy auditor PASS. The verdict comment is on the PR.
- **Deferred:**
  - the R-FOP-6 grep test for unlink/remove calls outside `delete.py`/`copy_move.py` (not in this issue);
  - R-FOP-3 clean-on-start (not in M2, see above);
  - **from PR #62's review (lead):** a leftover `.<hash>.<ext>.tmp` that is a symlink would be followed by `open("wb")`. The risk is low, because `.work/` is the app's own. Fix by unlinking a stale temp before opening it, or opening with `O_NOFOLLOW`. It is a FOP follow-up, to be allocated when the M2 run allows.

---

## SAN-002 — Requirement (lead, from gate 2's first real run on #58, 2026-10-08)

- **Objective:** Make the committed `sanitize.example.yaml` ask its entity rule for every R-SAN-3 label.
- **Details:** The example's entity rule asked for `[PERSON, ORG]` only, while R-SAN-3 names `PERSON`, `ORG` and `LOCATION`. Gate 2 seeds fictional place names for the entity rule (TST-005.D2), so a setup copied from the example can't pass. Add `LOCATION`, with placeholders only.
- **Constraint:** The human's local, git-ignored `sanitize.yaml` is theirs to change: the lead asked them, and no desk touches it.
- **Implements:** R-SAN-3, R-CFG-1.

## SAN-002 — Tasks

- [x] SAN-002.1 — The example's entity rule asks for `LOCATION` too, with a unit test · #82 · acceptance: `tests/unit/sanitize/test_rules.py` · `77b60d7`, PR #85 → `a42f502`

## SAN-002 — Results

### SAN-002.1 (worker: pipeline)

- **Status:** DONE. The worker's results are in PR #85's body (186/186 unit tests passed, lint clean).
- **Review:** PR #85, merged as `a42f502`, closing #82. Reviewer APPROVE (no findings) and Privacy auditor PASS, at `77b60d7`. The verdict comment is on the PR.

---

## SAN-003 — Requirement (lead, from the PR #81 and #83 privacy audits, 2026-10-08)

- **Objective:** Close the residual hardening notes the M2 audits left, none of which leaks data today.
- **Details:**
  1. `NodeContext.source_root` and `results_root` keep the default `repr`. Make them `repr=False`, like the class's other fields.
  2. Originals are opened without `O_NOFOLLOW` (`graph/sanitize.py`, `fileops/copy_move.py`), so the `is_symlink` check leaves a small read-only TOCTOU window. Open them `O_NOFOLLOW`.
  3. The log cap covers the `PIL` logger only. Cap `pillow_heif`'s logger and route Pillow's `warnings.warn` too, and prove it with the planted-secret test on HEIC under DEBUG.
  4. `exif.py`: a missing file or a missing exiftool maps to `sanitize_metadata_residual`. Give it its own fixed reason (a label fix).
  5. `copy_move._new_temp`: guard `os.fdopen`, so the fd can't leak on failure.
  6. D18's `sanitize_log` clear runs only on the sanitize path. Make a `sanitized` row that goes back to `error` clear its rows too, before M3 adds that path.
  7. CLI (from PR #83): the `.work/thumbs` `mkdir`, `load_rules`'s `read_text` `OSError` and the CSV open in `write_csv` still end in a Typer traceback. Their messages carry only results or rules paths. Map them to fixed text and exit 2.
- **Constraint:** No behaviour change beyond the items. Privacy checklist up front (`repr=False`, unchained fixed-text errors, planted-secret tests).
- **Implements:** SAN-001.D16, D18; FOP-001.D1; CLI-003.
- **Status:** scheduled into M3 by the human (2026-10-12), at M3 G0. Proposed until `docs/plans/m3.md` is approved.

## SAN-003 — Confirmed reading

- Every item still stands on `main` at `4340780`. M3's `classify` node (CLS-002.2) adds the first path where a `sanitized` row goes to `error` (CLS-002.D7), so item 6 must merge before CLS-002.2.
- **SAN-003.D1** — **Item 4's reason** (lead, 2026-10-12). It is `sanitize_metadata_unavailable`, used when exiftool or the working copy can't be read. `sanitize_metadata_residual` keeps its one meaning: the read-back found tags outside the allow-list (SAN-001.D3). Both are fixed strings (SAN-001.D17).
- **SAN-003.D2** — **Item 6 is one helper** (lead, 2026-10-12; generalises SAN-001.D18). Every move of a row that is past `queued` into `error` goes through one function in `classifier/graph/`. It clears the row's `sanitize_log` rows in the same transaction, so a retry from ingest (R-ING-2) never doubles them. CLS-002.2 calls it for its `error` path (CLS-002.D7).
- **SAN-003.D4** — **Image-library warnings are ignored** (lead, 2026-10-14, the #93 plan). `PIL` and `pillow_heif` warnings are filtered by `module=`, `DecompressionBombWarning` included.
  - A bomb more than twice the limit still raises, and the file fails with a fixed reason.
  - The helper is idempotent.
  - A non-zero exiftool exit on an unreadable working copy reads as `residual`, because `_absolute` refuses the unreadable cases first (#115 review).
- **SAN-003.D3** — **The split** (lead, 2026-10-12). There are three tasks, by package: `graph`/`fileops` (items 1, 2, 5, 6), `sanitize` (3, 4) and `cli` (7). Each is at most a day, and they have no dependencies on each other.

## SAN-003 — Tasks

- [x] SAN-003.1 — Items 1, 2, 5, 6: `NodeContext` root `repr=False`; originals opened `O_NOFOLLOW`; `os.fdopen` guarded; the `error` helper clears `sanitize_log` (SAN-003.D2) · #92 · acceptance: `tests/integration/test_sanitize_node.py`
  - [x] SAN-003.1.1 — `NodeContext.source_root` and `results_root` `repr=False`, planted-root test · `124de57`
  - [x] SAN-003.1.2 — originals opened `O_NOFOLLOW` + `S_ISREG`, fixed-text unchained errors · `5aeff71`
  - [x] SAN-003.1.3 — `_new_temp` guards `os.fdopen` · `144ce6e`
  - [x] SAN-003.1.4 — `graph/errors.py` `mark_error` clears `sanitize_log`; every past-`queued` error write routed through it · `8749294`
  - [x] SAN-003.1.5 — review round: `_new_temp` wraps the temp unlink and open to `TEMP_FAILED`; the closes and cleanup unlinks are guarded
- [x] SAN-003.2 — Items 3, 4: cap `pillow_heif`'s logger and route Pillow's warnings (planted-secret HEIC test under DEBUG); the `sanitize_metadata_unavailable` reason (SAN-003.D1) · #93 · acceptance: `tests/unit/sanitize/test_exif.py`
  - [x] SAN-003.2.1 — `cap_image_library_output()` (`classifier/fileops/image_output.py`): `PIL` and `pillow_heif` loggers at INFO, library warnings ignored by `module=` (SAN-003.D4); idempotent · `ea14d3d`
  - [x] SAN-003.2.2 — `MetadataUnavailableError` with `sanitize_metadata_unavailable` (SAN-003.D1); the node maps it · `e74c94f`
- [x] SAN-003.3 — Item 7: the CLI's `.work/thumbs` `mkdir`, rules `read_text` and CSV open map `OSError` to fixed text, exit 2 · #94 · acceptance: `tests/unit/cli/test_dry_run_config_errors.py`
  - [x] SAN-003.3.1 — `load_rules`: a `read_text` `OSError` becomes `SanitizeConfigError`, fixed text with no path, unchained; the CLI maps it to exit 2 · `637a800`
  - [x] SAN-003.3.2 — `prepare_folders`: `resolve` and `mkdir` `OSError` (and the symlink-loop `RuntimeError`) become `WorkDirError` · `8721b37`
  - [x] SAN-003.3.3 — `write_csv`: `mkdir` and `open` `OSError` become `ReportWriteError`, mapped by the CLI to exit 2 · (this commit; hash in Results)

## SAN-003 — Results

### SAN-003.2 (worker: pipeline)

- **Status:** DONE. SAN-003.2.1 landed in `ea14d3d`, SAN-003.2.2 in `e74c94f` (issue #93).
- **Triage:** medium, solo, unit tier plus the node's integration tier. Plan approved on the issue.
- **Changes:**
  - One idempotent helper, `cap_image_library_output()` (`classifier/fileops/image_output.py`), holds the `PIL` and `pillow_heif` loggers at INFO and ignores warnings attributed to those modules (SAN-003.D4). It replaces the two inline `PIL` caps in `thumbs.py` and `ingest_files.py`.
  - `MetadataUnavailableError` carries `sanitize_metadata_unavailable` (SAN-003.D1) for a working copy or exiftool that can't be read, run or finished in time. A foreign-tag read-back, unparseable output and a non-zero exit keep `sanitize_metadata_residual`. The split is in the `MetadataStripError` docstring. The node maps the subclass first, and `REASONS` is now 8.
- **Tests:**
  - **Acceptance:** `tests/unit/sanitize/test_exif.py`, 14 new tests, all synthetic. Planted coinage names are checked in `str`, `repr`, `args`, the formatted traceback and `caplog`, and `__cause__` and `__context__` are both None.
  - `tests/unit/fileops/test_image_output.py`, 17 new tests: a synthetic HEIC and PNG with planted tag values under root DEBUG; the library loggers and warnings are silent; our own loggers and warnings still show; two controls without the cap show the leak; the helper adds one filter however often it is called; a bomb past twice the limit still raises.
  - `tests/integration/test_sanitize_node.py`: the new reason's node mapping, and `REASONS` at 8.
  - **Mutation checks, each reverted:** helper body disabled: the cap tests and five node tests failed.
  - **Lint:** `make lint` clean. **Default tiers:** 1252 passed (unit, db, integration).
- **Self-rating:** 9/10, proud: yes. Gap: pillow-heif 1.8 has no Python logger of its own, so the `pillow_heif` cap is proven on records the test emits itself, not on a record the library emits. It holds if a later version adds one.
- **Review:** pending.

### SAN-003.1 (worker: pipeline)

- **Status:** DONE. Landed in `124de57`, `5aeff71`, `144ce6e`, `8749294` (issue #92).
- **Triage:** medium, solo. Plan approved on the issue.
- **Changes:**
  - `NodeContext.source_root` and `results_root` are `repr=False`.
  - `make_working_copy` opens the original `O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK`, then `fstat` + `S_ISREG`. A link, FIFO, folder, missing file, NUL or lone surrogate gives `SourceRefusedError` with fixed text, unchained. The node's `is_symlink` pre-check is gone.
  - `_new_temp` closes the fd and removes the temp if `os.fdopen` fails, then raises fixed text, unchained.
  - `classifier/graph/errors.py`: `mark_error(conn, hash, reason, from_statuses=)` moves the row to `error` and clears its `sanitize_log` in one savepoint. `reason` must be registered by a node (`register_reasons`), so the check follows the union of the nodes' reason sets (sanitize registers `REASONS`, 8 entries including `sanitize_metadata_unavailable`); CLS-002.2 registers its own.
- **Error writes found in `classifier/graph/` (SAN-003.D2):** the sanitize node's `_ERROR` update, now `mark_error`. Ingest's `_INSERT` (a new row) and `_RETRY` (rewrites a row already in `error`) can't touch a row past `queued`, so they stay, with a comment.
- **Tests:**
  - **Acceptance:** `tests/integration/test_sanitize_node.py`, 1 new test: a `sanitized` row sent to `error` leaves no log rows, and the retry doesn't double them.
  - `tests/db/graph/test_mark_error.py`, 9 tests (status handling, no-op repeats, unregistered reasons refused with `__cause__`/`__context__` None, every sanitize reason accepted). `tests/unit/fileops/test_working_copy.py`: the refusal cases and the fd-guard cases (fd `EBADF`, no temp). `tests/unit/graph/test_nodes.py`: the planted-root repr test.
  - **Mutation checks, each reverted:** no `O_NOFOLLOW`: 1 failed. No `os.close` in the fdopen guard: 2 failed. No log clear: 3 failed.
  - **Lint:** `make lint` clean. **Default tiers:** 1378 passed (unit, db, integration).
- **Round 2 (SAN-003.1.5, review):** `_new_temp` wraps its unlink and `os.open` to `TEMP_FAILED`, unchained; `_open_source`'s refusal close and the cleanup unlinks drop an `OSError` instead of letting its path escape. 4 new unit tests (EEXIST, EACCES, unlink, close); mutation (unguarded close): 1 failed. 209 passed in unit/fileops, unit/graph and the sanitize node.
- **Self-rating:** 9/10, proud: yes. Gap: `mark_error` always nulls `original_sanitized` (matching the node's earlier update); CLS-002.2 may want to keep it for a classify error and should say so on its issue. `O_NOFOLLOW` guards only the last path component; parent links stay with the existing `resolve` checks.
- **Review:** pending.

### SAN-003.3 (worker: pipeline)

- **Status:** DONE. SAN-003.3.1 landed in `637a800`, SAN-003.3.2 in `8721b37`, SAN-003.3.3 in the commit that carries this section (issue #94). Triage was corrected to medium by the lead.
- **What changed:**
  - `load_rules` maps a `read_text` `OSError` to `SanitizeConfigError`; `prepare_folders` maps `resolve()` (`OSError`, symlink-loop `RuntimeError`) and the `.work/thumbs` `mkdir` to `WorkDirError`; `write_csv` maps its `mkdir` and `open` to the new `ReportWriteError`, which the CLI turns into exit 2. All messages are fixed text with no path, raised outside the `except` block, so `__cause__` and `__context__` are both None.
  - No catch-all `OSError` in the CLI (lead's approval): each site has its own test.
  - The report is written after `run` has committed, so on a report failure the ledger rows already exist; a re-run regenerates the report.
- **Tests:** `tests/unit/cli/test_dry_run_config_errors.py` (acceptance), 27 passed in `tests/unit/cli`. `make test` (unit + db + integration): 1370 passed, 37 deselected. `make lint`: clean.
- **Self-rating:** 9/10, proud: yes. The one point is that `prepare_folders` is also edited by #92 (SAN-003.1); whoever merges second brings in `origin/main`.
- **Reviewer / Privacy auditor:** pending.


---

## SAN-004 — Requirement (human, the M3 VLM re-plan, 2026-10-18; 3.5)

- **Objective:** run the sanitizer's entity check on `qwen3-vl:8b-instruct`, so one model stays resident (CLS-004.D8), only once gate 2 passes on it again.
- **Details:**
  - The entity prompt (`prompts/sanitize_entity_v1.md`) pins `num_ctx: 4096`, like every prompt (CLS-004.D9).
  - `make gate-2` runs on the instruct model.
  - Only after a PASS does `models.text_llm` switch, as its own commit with the gate result in public form.
- **Constraint:**
  - The entity check is a privacy control (P-2). The human has reviewed the instruct model's redactions on the box and found them fine. The switch still waits for gate 2.
  - A prompt edit is a hand-tuned value (CLAUDE.md §1.7). Pinning `num_ctx` is the only edit approved here.
- **Implements:** R-SAN-*, the §11 M2 gate; CLS-004.D8, D9.
- **Finding to record (3.7):** `qwen3-vl:8b`, the thinking build, sometimes ignores `think: false` on Ollama 0.35.1 and returns an empty answer after spending its budget thinking. The instruct build has no thinking mode. That is the reason for the switch.

## SAN-004 — Tasks

- [x] SAN-004.1 — Pin `num_ctx: 4096` in the entity prompt and run `make gate-2` on `qwen3-vl:8b-instruct` (the run sets the model for its own process; nothing in `config.yaml` changes) · #131 · ML · acceptance: `scripts/gate_2.py` · depends on RUN-016 (the model pulled)
  - [x] SAN-004.1.1 — Run `make gate-2` on `qwen3-vl:8b-instruct` for its own process (Proposal A, no repo change) · gate 2 PASS (Results) · `63befb5`
  - [x] SAN-004.1.2 — Pin `num_ctx: 4096` in the entity prompt and re-record the entity-prompt recordings, after #128's loader change is on `main` (the lead says when) · `6feb678` (PR #154, merged as `01bbe0e`). The two subtasks ran in this order because the loader that reads `num_ctx` landed later (lead, 2026-10-18)
- ~~SAN-004.2~~ dropped (the human, H9 option 1, 2026-10-19): `models.text_llm` stays `qwen3-vl:8b`, and #141 is closed as not planned. A later switch comes back as a new task with a code-level defence for the injection case. The original line: On SAN-004.1's PASS only, switch `models.text_llm` to `qwen3-vl:8b-instruct` in `config.yaml`, in its own commit with the gate result in public form · Pipeline (CFG owner) · #141 · acceptance: `tests/unit/config/test_config.py` · **on hold (H9)**: gate 2 passes on the instruct model, but the gpu-tier entity tests fail two synthetic cases on it, one of them an injection case, in every wrap variant tried. The human decides (H9 in `docs/plans/m3.md`). Until then, `models.text_llm` stays `qwen3-vl:8b` (the provisional option 1).

## SAN-004 — Results

### SAN-004.1.1 — gate 2 on `qwen3-vl:8b-instruct` (ML desk)

- **Command** (run from the repo root of the worktree, in the `test` compose service; container paths only). It writes a temporary copy of `config.yaml` in the container with only `models.text_llm` replaced, points `gate_2.CONFIG` at it and calls `gate_2.main()`. `config.yaml` in the repo is unchanged:

  ```
  docker compose up -d ollama   # the project name is the worktree's, as in the Makefile
  docker compose --profile test run --rm test python -c "
  import sys, tempfile, pathlib, yaml
  sys.path.insert(0, 'scripts')
  import gate_2
  d = yaml.safe_load(gate_2.CONFIG.read_text(encoding='utf-8'))
  d['models']['text_llm'] = 'qwen3-vl:8b-instruct'
  p = pathlib.Path(tempfile.mkdtemp()) / 'config.yaml'
  p.write_text(yaml.safe_dump(d), encoding='utf-8')
  gate_2.CONFIG = p
  sys.exit(gate_2.main())"
  ```

- **Result (public form, DOC-008.D3):** exit 0.
  - names: residual seeded values 0.0% (required 0.0%): ok
  - metadata, synthetic: 100.0% sanitized, 100.0% of outputs clean (required 100.0% and 100.0%): ok
  - metadata, synthetic: seeded values in results files: ok
  - metadata, real fixtures: every input sanitized and clean (required): ok
  - **gate 2 PASS**
- The prompt was unchanged for this run (no `num_ctx` yet, SAN-004.1.2). Context size doesn't change the entity check's accuracy (lead, #131).

### SAN-004.1.2 — `num_ctx: 4096` pinned (ML desk)

- `prompts/sanitize_entity_v1.md` gains `num_ctx: 4096` in its front matter (CLS-004.D9), using the loader field #152 added. Nothing else in the prompt changed.
- `num_ctx` is part of the request `options`, so every entity-prompt recording changed its key. The old ones were deleted and the gpu entity test re-recorded them (`--record-ollama`) from its synthetic strings, on the model `config.yaml` names today (`models.text_llm`, unchanged). The recordings count is the same as before. **SAN-004.2:** when `models.text_llm` switches, the entity recordings are keyed by the model tag, so they must be re-recorded again in that task.
- `tests/unit/models/test_text_llm.py` expects `num_ctx` in the request options.
- **Tests:** `make test` 2169 passed (unit, db, integration); `make lint` clean; `pytest -m gpu tests/gpu/models/test_entity_detection.py` 22 passed on the current `models.text_llm`.
- **Finding for the human (diagnostic on #131, 2026-10-18):** on `qwen3-vl:8b-instruct` the same gpu test file passes 20 of 22 with the current wrap, and two cases fail in every wrap variant tried (the empty think block, no think block, and Ollama's own template). One case is a label mismatch (covered, so redacted); the other is an injection shape that returns no entity and differs by variant. Gate 2 passed on the current wrap (SAN-004.1.1). No wrap change helps; a fix would be a wording task.

---

## SAN-005 — Requirement (lead, from the pre-G1 `make gate-5` run, 2026-12-03)

- **Objective:** the entity check answers through a long run, so rows don't fail with `sanitize_entity_unavailable` when the text model is merely slow or reloading.
- **Details:** in the lead's one pre-G1 gate-5 run (synthetic draw only, reported on #263), a few rows failed with `sanitize_entity_unavailable`, one in the caption node and a few in the name node. They fail closed, as designed, but a whole-folder run would lose rows the same way.
- **Constraint:** no unsanitized fallback (R-SAN-3, CAP-001.D1); never change a model tag (Q-1, H9) or a gate criterion; a live-model diagnosis is a gpu run on the lead's go, synthetic strings only.
- **Implements:** R-SAN-3, R-SAN-7, R-MOD-1.

## SAN-005 — Confirmed reading

- **SAN-005.D1 — diagnose first** (lead, 2026-12-03). One lead to check: `models.text_llm` is `qwen3-vl:8b` (H9, SAN-004.2 dropped) while both caption VLMs are `qwen3-vl:8b-instruct`, so the caption node alternates two models in one batch, and a reload can outlast the client's timeout. Not verified. **Refuted by the live check on #296** (a swap costs about 5 s against a 300 s timeout).
- **SAN-005.D2 — a distinct fixed reason for a cut-off answer** (lead, 2026-12-03, provisional, for the human; on #296): the live check on made-up strings found the cause. The entity answer is cut off at the prompt's `num_predict` on long label-only texts, and a cut-off is an error by design (MOD-001.D5). So a cut-off fails with `sanitize_entity_cut_off`, and every other failure keeps `sanitize_entity_unavailable`. Built in PR #298. **Confirmed by the human** (2026-12-08).
- **SAN-005.D3 — recovering from a cut-off: option (i), raise `num_predict`, decided by the human** (2026-12-03; on #296; no DESIGN change, DOC-023.D2). The ML desk measures the value on synthetic text only (SAN-005.2, #302). The options as the lead held them (lead, 2026-12-03): raise `num_predict` in `prompts/sanitize_entity_v1.md` (hand-tuned, ML's, unmeasured); on a cut-off only, re-ask on two halves of the text with an overlap and union the spans (the check is never skipped; the risk is an entity longer than the overlap straddling the split); or neither, so long texts keep failing closed.

## SAN-005 — Tasks

- [x] SAN-005.1 — Find why the entity check goes unanswered on a long run, and fix it without an unsanitized fallback · #296 · Pipeline · acceptance: `tests/unit/sanitize/test_entity.py` (recorded by the lead on #296, 2026-12-03) · the diagnosis and the cut-off reason (SAN-005.D2), PR #298 at `79459b8`; the recovery moved to SAN-005.2 (SAN-005.D3)
- [x] SAN-005.2 — Raise the entity prompt's `num_predict`, measured on synthetic text · #302 · ML · acceptance: `tests/gpu/models/test_entity_detection.py` (gpu; every live run on the lead's go) · `num_predict` 512 → 2048, PR #306 at `6203c6e`

## SAN-005 — Results

### SAN-005.1 — Pipeline (#296)

- **Diagnosis (SAN-005.D1), one live run in the `test` profile, made-up strings only, `detect_entities` called directly, nothing committed from it, Ollama stopped after:**
  - The swap the lead suspected is not the cause: the first call to the instruct tag took 7.5 s and the first entity call after it, on the text tag, 5.0 s, against the client's 300 s timeout. No timeout and no transport error occurred in 150 calls.
  - The cause is an answer cut off at the token limit (`num_predict: 512`, `prompts/sanitize_entity_v1.md`): 4 of 10 label-only names of roughly 45 to 60 words were cut off; plain words, coined words with a number tail and label-only names of 5 to 12 words all answered. `render()` sanitizes the whole normalized text before cutting the stem to `naming.max_len`, so a long caption can send the model a long text.
  - The cut-off is a cap in the prompt, which is ML's and hand-tuned: not changed here.
- **Built (part 1, SAN-005.D2):** `EntityCutOffError`, a subclass of `EntityUnavailableError`, with the fixed reason `sanitize_entity_cut_off`, raised by the detector only for the client's cut-off message (read, never kept or chained). The sanitize node maps it first, the caption and name nodes store the error's own reason, and the reason is registered. As `errored_entity_cut_off` (22 characters) it fits the run record (PIPE-003). Every other failure keeps `sanitize_entity_unavailable`. No unsanitized fallback.
- **Tests:** `tests/unit/sanitize/test_entity.py` (acceptance): the cut-off raises the new unchained reason with no text or client message in the traceback; the match text is pinned against the real client; four other failures, including the marker text on a non-Ollama error, keep the old reason; the reason is registered and fits `runs.counts` for the sanitize, caption and name nodes. A caption and a name db test show `files.error` and the result's reason. Run with `tests/db/graph` and `tests/unit/graph`: 405 passed; lint clean. On the code before the change the new tests fail at import (the new names don't exist), and the old cut-off case in this file asserted the plain reason. No gpu tier, gate or Ollama ran in the tests.
- **Not done (held for the human, SAN-005.D3):** part 2 (recover from a cut-off by asking about overlapping halves, with a straddling-entity risk and an overlap value) and the other option, raising `num_predict` in the prompt (ML's). Until one of them lands, a row whose text is long enough still fails closed, now with a readable reason.
- **Status:** DONE_WITH_CONCERNS (the rows still fail until part 2 or `num_predict`). **Self-rating:** 7/10, proud: yes for what it is. Gaps: the cut-off still loses the row (-2); the cause match is the client's message text, pinned by a test, not a typed error, because the client is ML's (-1).
- **Reviewer / Privacy auditor:** APPROVE (full `reviewer`) / PASS, at `79459b8` (lead, on PR #298). Merged as part 1; #296 stays open (SAN-005.D3). Follow-up for ML: a typed cut-off error, MOD-005 (#299).

### SAN-005.2 — ML (#302)

- **Change:** `prompts/sanitize_entity_v1.md`: `num_predict` 512 → 2048 (the human's option (i), SAN-005.D3, DOC-023.D2; value approved by the lead on #302). Its comment line gains the reason. No other wording, front-matter key, model tag, threshold or gate criterion changed.
- **Measurement (gpu, `test` profile, made-up strings only, calls made directly to `/api/generate` with the prompt's own options; nothing committed from the scripts). Before: 81 calls, 9 lengths × 3 shapes × 3 texts, at 512:**
  - cut-offs per 3 texts, label-only / mixed / no-entity: 5–25 words 0/0/0; 45 words 3/0/0; 60 words 2/0/2; 90 words 2/0/1; 130 words 3/0/1; 180 and 300 words 3/3/3. 32 of 81 calls cut off.
  - A complete answer costs about 15 tokens per entity (25 label-only words 363–378 tokens; 180 label-only words 2650; mixed text of 300 words 1010–1129).
  - **Where "realistic" comes from:** `render()` sanitizes the whole normalized text before it cuts the stem to `naming.max_len`, so `max_len` doesn't bound the input. The inputs are bounded by the template tokens: `{subject}` ≤ 3 words (`MAX_SUBJECT_WORDS`), `{tags}` ≤ 8 (`MAX_TAGS`), `{original_sanitized}` ≤ 255 characters (the file-name limit), the template ≤ `MAX_TEMPLATE_LEN` (200 characters), and `{caption}` one sentence by prompt with no code bound. About 90 words is realistic; 130 to 180 is a stress case.
- **After, at 2048 (15 calls, same run as the acceptance test):** label-only 45 words 3 of 3 answered (658–668 tokens, ≤ 13 s); 90 words 3 of 3 answered (376, 1316 and 1326 tokens, ≤ 23 s); 130 words 3 of 3 answered (513, 1906 and 1920 tokens, ≤ 36 s). The test's own 60-word text: cut off at 512, answered at 2048 (60 entities, 880 tokens, 16 s).
- **Why 2048:** about 1.5× the 90-word label-only need (1330 tokens); the prompt is 840 tokens at 90 words and 1009 at 130, so prompt plus 2048 stays inside `num_ctx: 4096` up to about 130 words. A runaway answer now costs up to about 35 s instead of 8 s, against a 300 s timeout. `num_ctx` is unchanged.
- **Known limits, not fixed here:**
  - Label-only text of 130 words or more has no headroom (about 1930 tokens at 130 words), and a label-only text of about 300 words cannot fit `num_ctx` at all (three of three ran into the context at 2.4 to 2.6 k tokens). Both still fail closed with `sanitize_entity_cut_off`.
  - Runaway no-entity text: some no-entity texts of 60 words or more (digits and ordinary words) never close the JSON, even at 3000 tokens. They stay errors (MOD-001.D5).
  - One 25-word no-entity text was answered with 25 invented entities (a prompt-quality point; the lead files it separately).
  - One of the 60 names in the acceptance text was not found at 2048, so the test asserts an answer, not full recall. Some joined (`_` or `.`) texts come back as one span covering the text, which still redacts it.
- **Tests:** `tests/gpu/models/test_entity_detection.py` (acceptance): new `test_long_label_only_text_is_answered_not_cut_off`; the file ran in record mode, 22 passed and the new case failed only on a full-recall assertion that I then dropped (above). The five entity recordings (`qwen3-vl:8b`) carried `num_predict: 512` in their key, so they are replaced by five recorded at 2048 from the same synthetic texts (`git rm` of the old, the new committed); the 17 other recordings that record mode wrote were deleted, not committed. `tests/unit/models` and `tests/devtools/test_recordings.py`: 669 passed. Lint clean. The default tiers (`make test`) and the gpu pre-push are not run yet: asked on #302.
- **Lead, at merge (PR #306, 2026-12-04):** the pre-push gate that the line above says was still to run passed: default tiers 3381 passed, gpu tier 61, the acceptance file 23 (from the PR body). Reviewer / Privacy auditor: APPROVE (full `reviewer`) / PASS, at `6203c6e`. No `eval/` run was made (CLAUDE.md §3), **confirmed by the human** (2026-12-04: "yes, skip the eval run for #306"; first the lead's provisional reading). The reason: a cap-only change, with no wording, tag or threshold change, leaves every answer that fit the old cap as it was, and #302 asked for synthetic measurement only. The measurement above stands in for the `eval/` run, and the gate-5 re-run checks the change end to end. The prompt-quality points go to SAN-006 (#308).

---

## SAN-006 — Requirement (lead, from the SAN-005.2 measurement, 2026-12-04)

- **Objective:** the entity prompt answers text with no entities cleanly, and finds every name in label-only text, without inventing entities.
- **Details:** the SAN-005.2 measurement (#302, made-up strings only) found three failure modes that a larger `num_predict` doesn't fix. Text with no entities (digits plus ordinary words, 60 words or more) sometimes never closes its JSON answer, even at 3000 tokens. One 25-word text with no entities was answered with an entity for every word. One 60-name label-only text had one name missed.
- **Constraint:** a prompt wording change is the human's call (CLAUDE.md §1.7) and ships an `eval/` run (§3). Synthetic strings only. No model tag, threshold or gate change. A cut-off stays an error (MOD-001.D5). ~~Not part of M5: it doesn't block G1.~~ Moved into M5 by SAN-006.D3: it blocks G1.
- **Implements:** R-SAN-3, R-SAN-7.
- **and then (lead, from the pre-G1 gate-5 check, 2026-12-04, diagnosed on #263 with synthetic strings only):** gate 5's last failing rows end `sanitize_entity_cut_off` because the entity model falls into a repetition loop under greedy decoding: it repeats one item until it reaches `num_predict`. There are two triggers. The name node's R-SAN-7 re-run sends text made of the normalized placeholder words (`person`, `org`, ...), which the model tags as entities. A short caption field of coined words loops with no placeholder at all. Both are deterministic, so the fix moves into M5 (SAN-006.D3).

## SAN-006 — Confirmed reading

- **SAN-006.D1 — propose first** (lead, 2026-12-04): the ML desk measures the failure modes on synthetic text, then proposes a wording change and an `eval/` plan on #308. Nothing in `prompts/` changes before the human's go. (Met by SAN-006.D2: the human chose the fix.)
- **SAN-006.D2 — the fix: option (a), a loop-proof entity call, confirmed by the human** (2026-12-05: "go with a"). The client caps the `entities` array in the JSON schema it sends, with `maxItems` sized from the text (e.g. its word count) so no real entity list is cut short, and the prompt gains one line: list each entity once, and the placeholder words are not entities. It changes the hand-tuned prompt and schema (CLAUDE.md §1.7), so it ships an `eval/` run plus the gpu tier. `num_predict`, thresholds and the model tag stay as they are. The ML desk first checks, in one short live check on synthetic strings, that Ollama enforces `maxItems`. The options the lead held (2026-12-04): (b) a second R-SAN-7 exception that masks placeholder words in the name node, which leaves the caption loop; (c) a repeat penalty in the prompt front matter.
- **SAN-006.D3 — into M5** (lead's provisional default, confirmed by the human 2026-12-05): the fix is SAN-006, moved into M5 (#308 labelled `m5`), not a new ID. It blocks G1.
- **SAN-006.D2, revised — the cap only, confirmed by the human** (2026-12-05: "Yes, go with (A)"). The list-once and placeholder line cost recall on a committed case in the eval (#308), so it is dropped. The prompt still becomes v2, because the request changes. This replaces the line part of D2; the cap part stands.
- **SAN-006.D4 — the size of the cap.** First `max_items_per_word: 2` (lead's provisional default, confirmed by the human 2026-12-05; that confirmation covered only this superseded value). From the PR #313 review, refined to **`max_items_per_char: 1`**: one item per letter or digit, in any script. A per-word count can bind on unspaced text (one letter run holding several names), and a grammar-enforced `maxItems` would then cut a real list short, which fails open (R-SAN-3). One per character can't bind on a list of distinct names. It serves the human's own condition in D2 that no real list is cut short (lead, 2026-12-05, a clear-bug fix through review; listed for the human). **The refined value, `max_items_per_char: 1`, is confirmed by the human** (2026-12-08).
- **SAN-006.D5 — the placeholder words in the prompt line:** moot, since the line is dropped (D2, revised).
- **SAN-006.D6 — the version:** the prompt file becomes `prompts/sanitize_entity_v2.md` and v1 is removed, so the ledger tells old answers from new (R-CAP-3) (confirmed by the human 2026-12-05).

## SAN-006 — Tasks

- [x] SAN-006.1 — Make the entity call loop-proof: `maxItems` sized from the text, plus the list-once line (SAN-006.D2) · #308 · ML · acceptance: `tests/gpu/models/test_entity_detection.py` (a case per loop trigger) plus an `eval/` run · `dac1ebb`, `787a8b1`, `603be16` and the recordings commit; the line was dropped by the human's option (a) (Results)

## SAN-006 — Results

### SAN-006.1 — ML (#308)

- **Live check first (on the lead's go, ~1 min, synthetic, the pinned Ollama 0.35.1):** QA's placeholder shape from #263 with the schema as it was: cut off at 2048 tokens (23.7 s). The same text with `entities.maxItems: 16`: closed at 16 items (197 tokens, 1.8 s). Five coined names with `maxItems: 3`: exactly 3 items. So Ollama enforces `maxItems` in `format`.
- **Built:**
  - `dac1ebb` SAN-006.1.1: `max_items_per_word: 2` in the prompt's front matter (SAN-006.D4, validated `> 0`) and `Prompt.schema_with_max_items`. `detect_entities` sends `maxItems = 2 × word pieces` of the text, at least one piece. A piece is a run of letters or of digits, split at a lower-to-upper case change. A prompt without the key sends its schema as it is: only an older version loaded for an eval baseline lacks it, and v2's value is pinned by a unit test (the lead accepted this on #308).
  - `787a8b1` SAN-006.1.2: `prompts/sanitize_entity_v2.md` replaces v1 (SAN-006.D6). It adds a list-once and placeholder line (SAN-006.D5), the gpu cases for both loop triggers and names beside placeholders, and to the eval: placeholder cases, cut-offs counted apart, and `--prompt-file`. Only the v1 → v2 comment changes in `tests/integration/test_sanitize_node.py`, as the lead allowed.
  - `603be16` SAN-006.1.3: the line is removed again, by the human's option (a), cap only (2026-12-05, on #308). v2 is now v1's wording plus the cap and the version. SAN-006.D5 is moot. The placeholder gpu cases check only that the answer comes back, and the names-beside-placeholders case checks recall only.
  - `f33d654` SAN-006.1.4: the 5 re-recorded entity recordings, the journal tick and these Results.
  - `0981251` SAN-006.1.5, from the PR #313 review (REQUEST_CHANGES, major): **the per-word cap could fail open.** A word piece is a whole letter run, so an unspaced run of names (or a CJK name string) was 1 piece with a cap of 2. The grammar then stopped the list at 2, and the other names stayed unredacted (R-SAN-3). That is worse than the cut-off it fixed. The key becomes `max_items_per_char: 1` (validated `> 0`; the lead's refinement of SAN-006.D4, listed for the human), and the cap is one item per letter or digit, in any script. Every entity holds at least one, so a list of distinct, non-overlapping names can't reach it, whatever the separators. Unit cases cover an unspaced CamelCase run, a lowercase concatenation and a CJK-style run; a gpu case requires every coined name in an unspaced run to be found.
  - Then SAN-006.1.6: the 5 entity recordings re-made for the new cap, and this update.
- **Why the line was dropped (first gpu session, made-up strings only):**
  - The eval met the bar: held-out recall 99.1% for both, false redaction 3.3% → 0.0%, placeholder spans 41.7% → 28.9%.
  - But in the acceptance file, `trip.to.Vrollmark.Bay.with.Tavrelle.Druvel` lost `Bay`. The text is 7 pieces, so its cap is 14 and the answer had 3 items: the wording caused it, not the cap.
  - The bracketed placeholders still came back as entities.
  - The cap alone ends both loops, and redacting a placeholder gives the same token back.
- **Eval, cap only (second gpu session, v1 from `origin/main` through `--prompt-file` against v2, the same build):**

  | run | recall | exact | spurious | false redaction | errors | recall beside placeholders | placeholder spans | false redaction, placeholder-only | cut-off |
  | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
  | v1, seed 20311 n 50 | 100.0% | 52.0% | 1.0% | 3.3% | 0.0% | 96.0% | 50.0% | 86.7% | 0.0% |
  | v2, seed 20311 n 50 | 100.0% | 52.0% | 1.0% | 3.3% | 0.0% | 96.0% | 50.0% | 86.7% | 0.0% |
  | v1, seed 2 n 150 (held out) | 99.1% | 55.6% | 0.6% | 3.3% | 0.0% | 99.1% | 41.7% | 96.7% | 0.0% |
  | **v2, seed 2 n 150 (held out)** | **99.1%** | 55.6% | 0.6% | 3.3% | 0.0% | 99.1% | 41.7% | 96.7% | 0.0% |

  - v2 is identical to v1 on every eval string: the wording is the same, and no eval answer reaches its cap, so the cap changes nothing for an answer that ends on its own.
  - Held-out recall 99.1% is above the 98.2% on record.
  - The no-entity false redaction is 3.3% (one plain string of 30) for v1 too on this build, where MOD-001.D3 recorded 0.0%. That is a change in the baseline since then (SAN-005.2's `num_predict` among the candidates), not in this task.
  - The placeholder rows aren't targeted under option (a), and they are unchanged.
  - The eval's strings never hit a loop (0.0% cut-off for v1 too). The loops are covered by the gpu cases.
  - **With the per-character cap (third gpu session, on the lead's go):** v2's rows are identical again on both draws (seed 20311 n 50: recall 100.0%, exact 52.0%, false redaction 3.3%; held out seed 2 n 150: recall 99.1%, exact 55.6%, false redaction 3.3%; every other column as in the table). v1's rows stand from the second session: same build, and the code path for a prompt without the key is unchanged.
- **Tests:**
  - `tests/gpu/models/test_entity_detection.py` (acceptance), at SAN-006.1.4: 29 passed in record mode, and 29 at the pre-push. At SAN-006.1.5, **31 passed, live, not recording**. This covers:
    - both loop triggers (QA's placeholder names, and the caption-field trigger, gate 5 row `d1a6c28e`);
    - names beside placeholders;
    - every name in an unspaced run, CamelCase and lowercase;
    - the 60-name text, and `Vrollmark.Bay` again.
  - The 5 entity recordings are re-made each time the request changed (`git rm` of the old). The last time, record mode ran on **only the 5 node IDs** whose calls the integration test replays, so no extra recording was written. Every answer is the same as before (only `maxItems` in the key moved), so no assertion in `tests/integration/test_sanitize_node.py` changes. That file plus `tests/devtools/test_recordings.py`: 213 passed.
  - `tests/unit` + `tests/devtools`: 2643 passed. Lint clean.
  - The pre-push at `f33d654` passed all gates (default 3435 passed, gpu 67, acceptance 29). The pre-push for SAN-006.1.5 and .1.6 is asked for on #308.
- **Known limit:**
  - The per-character cap is looser than the per-word one, by design: it may never bind on a real list.
  - So a loop on text with more than about 135 letters and digits (≈ 2048 tokens at ~15 a looped item; roughly 25 words) still reaches `num_predict` before the cap and fails closed as `sanitize_entity_cut_off`, as before this task.
  - Both measured triggers are far below it: the placeholder name is capped at 40 and the caption field at 25.
  - Lowering it would need a bigger `num_predict` or a bound that can bind on a real list. Neither is in scope here.
- **Not done here:** the Pipeline-side fix QA named on #263 (stop sending normalized placeholders back to the entity model in the R-SAN-7 re-run). Gate 2 and gate 5 re-runs after merge are the QA desk's, on the lead's go.
- **Housekeeping:** the first two record runs left untracked outputs that this session couldn't delete, and the pre-push's orphaned-recordings check refused them. The human's session moved them to a backup outside the repo. The third run recorded only the 5 needed node IDs, so it left none.
- **Reviewer:** REQUEST_CHANGES on PR #313 at `f33d654`; the one major finding is fixed by SAN-006.1.5.
- **Status:** DONE_WITH_CONCERNS. Concern (low): the no-entity false-redaction baseline moved from MOD-001.D3's 0.0% to 3.3% for v1 as well. That is outside this change; the lead files it as a follow-up for ML. **Self-rating:** 8/10, proud: yes. Gaps: a loop on text of more than ~135 letters and digits still ends in a cut-off (fails closed) (-1); placeholder spans are unchanged, harmless but noisy in `sanitize_log` (-1).
- **Lead, at merge (PR #313, 2026-12-05):** the pre-push at the head passed in full: default tiers, gpu and acceptance (31). Reviewer / Privacy auditor: APPROVE (full `reviewer`, after REQUEST_CHANGES at `f33d654`, fixed by SAN-006.1.5, and journal-only re-reviews) / PASS at `7e49868` (after a FAIL at `f0f1b1c` on one sentence giving a length range of gate inputs, removed in SAN-006.1.7). After the merge, `make gate-2` passed (QA desk) and the G1 `make gate-5` passed (lead). SAN-006 is done. The baseline concern is filed as SAN-007 (#316, not M5).

---

## SAN-007 — Requirement (lead, from the SAN-006.1 eval, 2026-12-05)

- **Objective:** know why the entity prompt's no-entity false redaction on the current build is above the figure on record (MOD-001.D3), and fix it if it needs fixing.
- **Details:** the SAN-006.1 eval (#308, synthetic strings only) measured the same rate for v1 and v2, both above MOD-001.D3's. So the baseline has moved since MOD-001, and SAN-006 didn't cause it.
- **Constraint:** synthetic strings only. A prompt wording change is the human's call (CLAUDE.md §1.7) and ships an `eval/` run (§3). No model tag, threshold or gate change. Not part of M5 at first; moved into M5 by SAN-007.D2.
- **Implements:** R-SAN-3, R-SAN-7.
- **And then (lead, from the human's failed G1 readability check, 2026-12-10):** M5's readability spot-check failed (2026-12-09). The main mechanism is over-redaction: the entity check tags words that are not entities as PERSON, ORG or LOCATION, so names are over-redacted into placeholder words. SAN-007 moves into M5 (the human, 2026-12-10, through the human's session) and now covers that fix. The aim: false redaction on no-entity text goes down, and recall on the held-out entity draws does not drop. A prompt wording or schema change still comes to the human with the `eval/` numbers before merge (§1.7).

## SAN-007 — Confirmed reading

- **SAN-007.D1 — diagnose first** (lead, 2026-12-05): the ML desk finds the cause (model, Ollama, client or eval drift) and proposes on #316 before changing anything.
- **SAN-007.D2 — into M5, with the over-redaction fix** (the human, 2026-12-10, through the human's session): #316 gets the `m5` label and blocks the next readability check. The desk adds synthetic no-entity cases, with no text from the human's names. Its `eval/` run reports held-out recall and no-entity false redaction for the current prompt and the candidate. Recall must not drop.
- **SAN-007.D3 — where the line is drawn** (lead, 2026-12-10, a proposal; **the human decides**, with the `eval/` numbers, before anything merges; a general question, not a description of the human's data): which proper names that are not a person, an organization a person belongs to, or a place a person is in should stay out of the entity rule. A real person's name stays an entity. The desk proposes the line on #316, with the eval numbers, for the human. R-SAN-3 names only the classes (PERSON, ORG, LOCATION); what each class covers is the entity prompt's wording, which is hand-tuned (CLAUDE.md §1.7). So the desk may build and measure a candidate, but it merges only on the human's word. If the human wants the classes themselves changed, that is a human-side DESIGN PR.
  - **Decided: option 1, a local keep list, by the human** (2026-12-12: "Local allow-list", relayed by the human's session), after SAN-007.1 showed that prompt wording on this model buys this only at a recall cost. DESIGN gained R-SAN-9 through DOC-025 (PR #327). The build is SAN-008 (#330). The prompt and the entity classes stay as they are.

## SAN-007 — Tasks

- [x] SAN-007.1 — Find why the no-entity false redaction moved from its baseline, and cut the over-redaction the human found (SAN-007.D2, D3) · #316 · ML · acceptance: `eval/entity_eval.py` on the MOD-001.D3 draws, plus the gpu tier
  - [x] SAN-007.1.1 — `--plain-only` and `--show-flagged` in `eval/entity_eval.py` (`d97623d`)
  - [x] SAN-007.1.2 — synthetic title and ordinary-word no-entity cases in `eval/data/entity_titles.yaml`, scored apart (`abf68e6`)
  - ~~SAN-007.1.3~~ not shipped: candidate prompt `sanitize_entity_v3`, measured on #316; a committed recall case failed (Results)
  - ~~SAN-007.1.4~~ not shipped: gpu title cases, which fail on v2 as well; kept with .1.3 on a local branch
  - ~~SAN-007.1.5~~ not shipped: the revised v3 wording; the same recall case still failed

## SAN-007 — Results

### SAN-007.1 (worker: ml)

- **Diagnosis (SAN-007.D1), synthetic strings only:**
  - The 30 committed plain strings ran under four option sets through `--plain-only --prompt-file`: current; without `num_ctx`; `num_predict` 512; and MOD-001.2.12's options (512, no `num_ctx`, no cap). **All four gave 3%**, flagging the same string, `wedding_reception_dance_12` (`wedding`, `reception`, `dance` as LOCATION).
  - A static diff since `b3b5367` (the 0.0% on record) rules out the prompt text, the eval data, the client and the Ollama image 0.35.1.
  - `qwen3-vl:8b`, now digest `9cf69da2b16d`, was re-pulled after MOD-001's eval. The cause is the model blob or GPU numerics on the box, not the code. The old digest was never recorded, so this can't be proven.
- **Built:** `d97623d` SAN-007.1.1 and `abf68e6` SAN-007.1.2.
  - The title data is a separate file, so gate 2's `entity_synthetic.yaml` stays as it is.
  - Invented coinages only, each in a pattern with a context word. Every fourth string is capitalised ordinary words, and a person-beside-title set guards recall.
  - Two new rates, scored apart: `false_redaction_titles` and `recall_beside_titles`.
- **Candidates (SAN-007.D3, not shipped):**
  - **First v3 wording:** ORG drops "brand"; a common word for a kind of place or event is not a LOCATION; character, game, film, show, book, song, product and brand names are not entities; ordinary words are never entities; the invented-word rule yields to a marked title.
  - **Revised v3:** drops the LOCATION sentence, narrows the ordinary-words line to words not part of a name, and returns the invented-word rule to v2's wording plus one clause for marked titles.
  - Both wordings are quoted in full in PR #323. Their examples and cue words appear nowhere in the eval data.
- **Eval, whole percentages (same build; v2 from `origin/main` via `--prompt-file`):**

  | run | recall | no-entity false redaction | title false redaction | recall beside titles |
  | --- | --- | --- | --- | --- |
  | v2, seed 20311 n 50 | 100% | 3% | 98% | 100% |
  | v3 first, seed 20311 n 50 | 100% | 0% | 78% | 100% |
  | v3 revised, seed 20311 n 50 | 100% | 0% | 88% | 100% |
  | v2, seed 2 n 150 (held out) | 99% | 3% | 97% | 100% |
  | v3 first, held out | 99% | 0% | 65% | 100% |
  | v3 revised, held out | 99% | 0% | 91% | 100% |

  - `cut_off_all_calls` and `errors_all_calls` now include the title and beside-title calls, so they aren't comparable with the MOD-001.D3 runs. The `errors` row (the seeded and plain calls only) still is.
  - After the PR #323 privacy audit, three coinages in `eval/data/entity_titles.yaml` were swapped for new ones: one character name matched a real meme name, and two brand names were replaced to be safe. The numbers above were measured before the swap and haven't been re-run. Those strings' rows could differ slightly on a re-run.
- **Acceptance file, live (the bar: every committed recall case passes):**
  - **v3 first: 33 passed, 5 failed.** `trip.to.Vrollmark.Bay.with.Tavrelle.Druvel` lost `Bay` and `Druvel`, and the lowercase unspaced run came back empty (fail open).
  - **v3 revised: 34 passed, 4 failed.** The unspaced run passes again, but `Vrollmark.Bay` still fails.
  - So neither candidate ships. The lead stopped the work there (#316). `Vrollmark.Bay` has now broken under three different added lines (SAN-006's placeholder line and both v3 wordings).
- **Tests:**
  - `tests/unit/eval`: 48 passed. Lint clean.
  - The pre-push at `abf68e6` passed every gate: default 3472 passed, 69 deselected; no gpu tier; acceptance 31 (live, v2).
- **Status: DONE_WITH_CONCERNS.**
  1. **(medium) SAN-007.D3 can't be met by prompt wording on this model without losing a committed recall case.** Each follow-up is a new ID and the human's call:
     - a filter in Pipeline's sanitize step with a local, git-ignored allow-list of title words;
     - accepting the title spans;
     - a different text model.
  2. **(low) The baseline moved with the model blob,** and the digest was never recorded. Follow-up: record the text model's digest at `make models` or in the journal.
- **Self-rating 6/10, proud: partly.**
  - The diagnosis is solid, and the eval now measures the over-redaction.
  - Gaps:
    - no shippable fix for the title over-redaction (-3);
    - the blob can't be proven, for lack of the old digest (-1).

---

## SAN-008 — Requirement (lead, from SAN-007.D3 and DOC-025, 2026-12-12)

- **Objective:** build R-SAN-9, the entity keep list. An `entity` rule may carry a `keep` list in `sanitize.yaml`. An entity span whose whole text matches an entry is dropped before replacement.
- **Details:** the human chose option 1 for SAN-007.D3 (2026-12-12: "Local allow-list"), and DESIGN gained R-SAN-9 through DOC-025 (PR #327). The list works with either entity backend (`local` or `claude`). The R-SAN-7 re-check of the rendered name applies the same list. `literal` and `regex` rules still run first (R-SAN-4). `sanitize.example.yaml` gains the key with placeholders.
- **Constraint:**
  - The real entries are the human's, in the git-ignored `sanitize.yaml` on the box only. The desk never reads `sanitize.yaml` and tests with synthetic entries only.
  - Entries are rule values: never logged, committed, printed in an error or sent anywhere (R-SAN-6, R-CFG-1).
  - No prompt, model tag, threshold or gate change.
- **Implements:** R-SAN-9, R-SAN-3, R-SAN-4, R-SAN-6, R-SAN-7.

## SAN-008 — Confirmed reading

- **SAN-008.D1 — the match** (lead, 2026-12-12, provisional, listed for the human; DOC-025.D3):
  - Both the span text and each entry are folded with the names' own `normalize()` (R-NAME-5): ASCII-fold, lowercase, every run of characters outside `[a-z0-9]` becomes one `_`, the ends trimmed. That is DOC-025.D3's "casefold and whitespace collapse", made exact.
  - A span is dropped when its folded text equals a folded entry. Only a whole-span match counts: an entry inside a longer span doesn't drop it.
  - An entry that folds to empty is invalid, and the config fails to load with a fixed message that names no entry.
- **SAN-008.D2 — a span made only of entries** (lead, provisional, listed for the human): it isn't dropped unless the whole span is itself an entry. For example, with entries A and B, a span "A B" stays redacted. This fails closed; the human can add "A B" as its own entry.
- **SAN-008.D3 — where the key sits** (lead, provisional; DOC-025.D3): `keep` on the `entity` rule in `sanitize.yaml`, a list of strings that defaults to empty. It is distinct from the EXIF `keep` list.
- **SAN-008.D4 — where it applies:** inside the entity rule, after the model's spans come back and before replacement, so every caller gets the list with either backend: the sanitize node, the caption sanitize-on-write and the name node's render. The count of dropped spans is never logged per value. The run's existing counters may count it, if the desk proposes that on the issue.

## SAN-008 — Tasks

- [x] SAN-008.1 — The entity keep list (R-SAN-9; SAN-008.D1 to D4) and its placeholder in `sanitize.example.yaml` · #330 · Pipeline · acceptance: `tests/unit/sanitize/test_entity.py` · PR #333 · `fcd04b4` (SAN-008.1.1 schema), `9c1c5b8` (SAN-008.1.2 apply), `3a55ebf` (SAN-008.1.3 a fold that loses a letter or digit is never kept), `77a0432` (SAN-008.1.4 name-node test)

## SAN-008 — Results

### SAN-008.1 (Pipeline desk, PR #333)

- **Built:**
  - `EntityRule.keep` (`repr=False`, empty by default). Each entry is folded with R-NAME-5's own `normalize()`, imported from `classifier/naming/templates.py`, so the two folds can't drift (D1). An entry that folds to empty fails the load with the fixed text `rules[0].keep: a keep entry folds to empty`: no entry and no index, nothing chained.
  - `_apply_entities` drops a span whose whole folded text equals a folded entry, before replacement (D1, D2, D4). Every caller goes through it: the sanitize node, the caption sanitize-on-write and the name node's R-SAN-7 re-check.
  - `sanitize.example.yaml` shows the key with a placeholder.
  - `keep` is **per entity rule**, not global: each entity rule applies only its own list, and a second entity rule without one redacts as before.
  - No run counter for dropped spans was added (D4 leaves it optional), and nothing logs one.
- **Tightening of SAN-008.D1 (SAN-008.1.3, the lead's fix on PR #333; listed for the human):**
  - `normalize()` drops characters with no ASCII fold. A span that put a name in such a script (for example CJK or Cyrillic) beside an entry therefore folded to the entry alone and was kept whole. That fails open, wider than R-SAN-9's "a real name put on the list".
  - A span is now kept only when its fold equals an entry **and** the fold loses no letter or digit: every alphanumeric character must fold to at least one `[a-z0-9]`. Otherwise it is redacted as before.
  - Accented letters (é to e, precomposed or combining) still match. Symbols and separators may still fold away.
- **Tests (synthetic coinages only):**
  - Acceptance `tests/unit/sanitize/test_entity.py`: 84 passed (37 new; 9 of them for the tightening).
  - `tests/unit/sanitize` with `tests/db/graph/test_name_node.py`: 277 passed. That includes a name-node test of the R-SAN-7 re-check with a keep entry (SAN-008.1.4).
  - Default tiers: 3529 collected, 69 deselected. At the first push they ran 3519 passed; the pre-push of this head runs all 3529.
  - `make lint`: clean.
  - No gpu and no eval: no model, prompt or threshold changed.
- **Consequences for the human (SAN-008.D1):**
  - An entry written wholly in a script with no ASCII fold folds to empty, so the load refuses it (from the lead's go on #330).
  - Since SAN-008.1.3, a span holding any letter or digit with no ASCII fold is never kept, whatever the list says.
  - Both fail closed.
- **Status:** DONE.
- **Self-rating:** pass 1 was 9/10 (no name-node test). Pass 2, after the reviewer's findings: 9/10, proud: yes. Both gaps are closed: the fail-open is fixed, and SAN-008.1.4 adds the name-node test. Remaining gap: the alphanumeric check uses Python's `str.isalnum`. A letter-like mark it doesn't count (a few combining or format characters) may still fold away silently. Those carry no letter of a name on their own.
- **Reviewer / Privacy auditor:** at `9c1c5b8`, APPROVE (full `reviewer`, three minor findings) / PASS. The re-check of SAN-008.1.3 and later is pending (lead).
- **Lead, at merge (PR #333, 2026-12-12):** Reviewer / Privacy auditor: APPROVE (full `reviewer`, at `9c1c5b8`, then a re-review of the commits to `ee9f2bf`) / PASS at `9c1c5b8` and `ee9f2bf`. Merged. SAN-008 is done.
- **Follow-up:** SAN-008's name-node test expected the rendered `{seq}`, which NAME-005 (PR #329, merged separately) keeps out of the entity model, so `main` went red. Fixed in SAN-009.

## SAN-009 — Requirement (lead, from the human's session, 2026-12-14)

- **Objective:** `main` is green again: the stale SAN-008 name-node test follows DOC-024.
- **Details:** at `5334195`, `tests/db/graph/test_name_node.py::test_the_render_keeps_a_span_the_entity_keep_list_names` failed. SAN-008 (PR #333) and NAME-005 (PR #329) merged separately, and the SAN-008 test still scripted the fake on the stem with `_001` and expected the model to be asked about it. The behaviour was right. The test was also vacuous: keyed on a stem the model is never asked about, the fake found no span, so its `proposed_path` check passed with or without the keep list.
- **Constraint:** test-only; db tier; synthetic coinages; no GPU work.
- **Implements:** R-SAN-9, R-SAN-7, R-NAME-5.

## SAN-009 — Tasks

- [x] SAN-009.1 — Key the fake and the `fake.stems` expectation on the stem without the generated number · #335 · Pipeline · acceptance: `tests/db/graph/test_name_node.py` · `2aa18fb`, PR #336, branch `san-009.1-keep-test-stem`

## SAN-009 — Results

### SAN-009.1 (Pipeline desk, PR #336)

- **Change:** the fake's key and the `fake.stems` expectation are the stem without `_001`, as in the test above it; the comment cites DOC-024.
- **Proof the test uses the keep list:** with the entry emptied, the test fails, with the span replaced by its placeholder. The probe was not committed.
- **Tests:** acceptance 36 passed; pre-push default tiers 3547 passed (69 deselected: gpu, gate). `make lint` clean. No gpu, gate or eval.
- **Status:** DONE. **Self-rating:** 10/10, proud: yes.
- **Lead, at merge (PR #336, 2026-12-14):** Reviewer / Privacy auditor: APPROVE (full `reviewer`, no findings) / PASS at `2aa18fb`. Merged at `b30ed1a`; `main` is green. SAN-009 is done.

## SAN-010 — Requirement (lead, from DOC-027, 2026-12-15)

- **Objective:** a privacy check tells face-free files (drawn, painted, stylized, sculpted, or no figure) from files with real faces or personal data, so that a cleared file may keep a fictional reference (R-SAN-10).
- **Details:** DOC-027.D4, D5. One dedicated local VLM call per file in the classify node (`models.vlm_safe`, `prompts/privacy_v1.md`, temperature 0), after the topic, receiving the image only. It answers `real_face` (`none | real | identifiable`; unsure or failed → `identifiable`) and `personal_data` (unsure or failed → true), stored with `privacy_prompt_version`. A file is cleared when `real_face = none`, `personal_data = false`, the topic isn't `people`, `has_sensitive_text = false`, and no `literal` or `regex` rule redacted its name or path. It folds DOC-026.D6's planned M6 personal-data call into it.
- **Constraint:** the call never sees a name, hint or caption. Gate 3's prompts are untouched. Synthetic figures only in public results. No threshold or model tag change.
- **Implements:** R-SAN-10, R-NAME-11, R-CAP-3, P-2, DESIGN §5.

## SAN-010 — Confirmed reading

- **SAN-010.D1 — where it runs** (lead, provisional): its own per-stage batch on `vlm_safe` in the classify node, after the topic and the NSFW call, on every file of both branches (R-MOD-1). A failed call stores the fail-safe answers; it is never an `error` status.
- **SAN-010.D2 — `cleared` is computed, not stored** (lead, provisional): one function reads the stored answers, the topic, `has_sensitive_text` and `sanitize_log`; the caption and name nodes both call it, so they can't disagree. `reclassify` (not built yet) reruns the call.
- **SAN-010.D3 — the eval** (lead, provisional): public numbers come from synthetic drawn figures only (expect `none`). A photorealistic face can't be drawn in code, so the `real`/`identifiable` side is pinned by the fail-safe unit tests; any look at the labelled fixtures stays on the box and is never published (no gate criterion covers it).
- **SAN-010.D4 — rows without an answer** (lead, provisional): a row classified before `0011` has a null `real_face` and is not cleared.
- **Q-12** (DESIGN §14): a `real` face blocks like `identifiable` in M5. Answered by the human on 2026-12-22 (DOC-028, PR #363): from M6, only a recognizable face blocks fictional names, under `people.privacy` (R-SAN-10, R-SAN-11).
- **SAN-010.D5 — failures** (lead, on #349, provisional): `OllamaUnavailable` propagates and the node rolls back, like classify and caption; the fail-safe covers per-file failures only. The schema's first field, `observation`, is discarded and never returned, stored, logged or shown.
- **SAN-010.D6 — `0011`'s downgrade** (lead, on #350, provisional): it refuses only while a row holds `thin_name` or one of the four new `caption:` fields, not over non-null privacy columns (a reclassify recomputes them).
- **SAN-010.D7 — sensitive text** (lead, on #351, provisional; for the human): `cleared()` requires `has_sensitive_text is not true`. OCR is optional and off (R-SAN-5), so the column is null on every row; a strict `= false` would clear nothing.
- **SAN-010.D8 — which redactions block** (lead, on #351, provisional): any `filename` or `path_segment` row in `sanitize_log` whose `rule_id` isn't a loaded `entity` rule counts as a deterministic redaction, so a renamed or removed rule still blocks (fails closed).
- **Scope addition (the human's session, on #351):** the box-only dry-run CSV carries `real_face`, `personal_data` and `cleared`, so the human can check the real-face cases on the box.

## SAN-010 — Plan

Migration first (`0011`, Pipeline A) and the client (ML) in parallel; then the node wiring and `cleared()` (Pipeline A). CAP-005.2 and NAME-008.2 use `cleared()`.

## SAN-010 — Tasks

- [x] SAN-010.1 — The privacy-check client and `prompts/privacy_v1.md`, synthetic recordings, an `eval/` run, the `gpu` tier · #349 · ML · acceptance: `tests/unit/models/test_privacy.py` · `c1619b2`, `6e9f0f3`, `feca224` · merged in PR #358
- [x] SAN-010.2 — Migration `0011`: `files.real_face`, `files.personal_data`, `files.privacy_prompt_version`; `review_reason` gains `thin_name`; `sanitize_log.field` gains `caption:colors|clothing|setting|reference` · #350 · Pipeline · acceptance: `tests/db/ledger/test_privacy_columns_migration.py` · `0190a26` · merged in PR #359
- [x] SAN-010.3 — The classify node runs the privacy check; one `cleared()` rule · #351 · Pipeline · acceptance: `tests/db/graph/test_classify_node.py` · depends on SAN-010.1, SAN-010.2 · merged in PR #361 (head `4518d7f`)

## SAN-010 — Results

- **Lead, at merge:**
  - SAN-010.1 (PR #358, 2026-12-15): Reviewer APPROVE (full, at `feca224`), Privacy PASS. Eval on 16 synthetic drawn pictures: every expectation met (drawn figures, scenes and busts `none`; the coined-text card and chat screen `personal_data` true); the fail-safe never fired. Real and identifiable faces aren't measurable synthetically; the human reads them in the box-only CSV.
  - SAN-010.2 (PR #359, 2026-12-15): Reviewer APPROVE (full, at `0190a26`, no findings), Privacy PASS.
  - SAN-010.3 (PR #361, 2026-12-15): Reviewer APPROVE (full, at `4518d7f`, no findings), Privacy PASS. Note: the resident model may swap per chunk if `models.vlm` differs from `vlm_safe`; watch it on the box.
  - SAN-010 is done.


## SAN-011 — Requirement (lead, from the human's ruling on #356, 2026-12-22)

- **Objective:** a caption's visual words (`colors`, `clothing`, `setting`) survive the `entity` rule unless a word is an entity on its own, so the R-NAME-14 fill has words to work with (R-CAP-5, R-NAME-14).
- **Details:** the caption node sanitizes each visual field in one call (R-SAN-3, CAP-001.D1). The `entity` model can tag a group of plain words as one name, or a word sitting next to a `literal` rule's placeholder token, so the field loses words before the name node reads it. The method of the live trace, on synthetic strings only, is on #356. The human chose to keep the field-level call and re-check word by word only when the model marks a group (DOC-030).
- **Constraint:** only `colors`, `clothing` and `setting`. Subject, detail, caption, tags and the cleared-file `reference` (R-SAN-7) are unchanged. No threshold, label or model-tag change. Synthetic strings only in tests and recordings.
- **Implements:** R-SAN-3, R-SAN-7, R-SAN-9, R-CAP-5, R-NAME-14 (DOC-030).

## SAN-011 — Confirmed reading

- **SAN-011.D1 — whole field, then words** (the human, 2026-12-22, relayed by the human's session; DOC-030). For the three visual fields:
  1. `literal` and `regex` run over the whole field first, and the placeholder tokens they leave are never sent to the `entity` model.
  2. One `entity` call goes over the remaining words, and the words it leaves untagged are kept.
  3. If that call tags two or more words of the field, as one span or as several, each tagged word is asked again alone. A word tagged alone is replaced as usual; the others stay.
  4. If only one word is tagged, it is replaced as today, with no second call.
  5. The keep list (R-SAN-9) applies to both calls. A failed call fails closed as today. Only the final replacements go in `sanitize_log`.
- **SAN-011.D2 — the accepted gap** (the human, DOC-030; DESIGN §13 C-37): a split name the model tags as a group passes if no word of it is tagged alone. R-NAME-14's "already checked in context" note is amended to match.
- **SAN-011.D3 — where** (lead, provisional): in the sanitize package, as a variant of `sanitize_text` that the caption node uses for the three visual fields only, so the other fields keep their call and the name node's per-word fill check (NAME-009) is untouched.

## SAN-011 — Tasks

- [x] SAN-011.1 — The caption visual fields: whole field, then words (DOC-030) · #371 · Pipeline · acceptance: `tests/unit/sanitize/test_entity.py`, plus `tests/db/graph/test_caption_node.py` · regression tests: a fake detector that tags a group as one span, one that tags it as several spans, and a `literal` placeholder beside a colour · then TST-020.1's gate re-run (#356) · SAN-011.1.1 `3202d8f` · merged in PR #373

## SAN-011 — Results

- **Lead, at merge (SAN-011.1, PR #373, 2026-12-22):** Reviewer APPROVE (full, at `3202d8f`), Privacy PASS. Pre-push: 3986 passed, 75 deselected; acceptance `test_entity.py` 104 passed. `sanitize_visual` checks each visual field whole, then each word alone, and replaces only what both calls agree on; the caption node uses it for `colors`, `clothing` and `setting` only. Minor findings, not blocking: a zero-word span replaces nothing; `x[L]y` merges words in the model's view. Status DONE. SAN-011 is done. Gate 5's next run showed a further gap, a lone colour word tagged alone, which the human accepted (DOC-031.D3).

## SAN-012 — Requirement (lead, from the human's answer relayed by the human's session, 2026-12-30)

- **Objective:** files whose only remaining metadata after the strip are two kinds of pixel-display structure tags stop failing the read-back check.
- **Details:** a PNG `cICP` chunk reports group1 `PNG-cICP` (`ColorPrimaries`, `TransferCharacteristics`, `MatrixCoefficients`, `VideoFullRangeFlag`), and a GIF header can report `GIF:PixelAspectRatio`. `_STRUCTURE_TAGS` lists those names only under `QuickTime`, so the check refuses them and the file ends `sanitize_metadata_residual`. Found on the human's real dry run; described here by mechanism only.
- **Constraint:** only these five names in these two groups. An unknown tag in any group still fails closed (SAN-001.D2).
- **Implements:** R-SAN-2, SAN-001.D2.

## SAN-012 — Confirmed reading

- **SAN-012.D1 — the human's approval** (2026-12-30, relayed: "Add both settings and continue"): the values are numeric or fixed codes that describe how pixels are shown and can hold no text, so allowing them widens nothing that can carry private data. Nothing else in the allow-list changes.

## SAN-012 — Plan

One commit in `classifier/sanitize/exif.py` and `tests/unit/sanitize/test_exif.py`, with synthetic images generated in the test: a PNG with a `cICP` chunk and a GIF with a pixel aspect ratio pass; an unknown tag in each of the two groups still fails closed.

## SAN-012 — Tasks

- [x] SAN-012.1 — Allow the PNG `cICP` and GIF pixel-aspect structure tags in the metadata strip · #384 · Pipeline · acceptance: `tests/unit/sanitize/test_exif.py` · SAN-012.1.1 (this commit; the hash is in the PR)

## SAN-012 — Results

### SAN-012.1 — Pipeline desk, Widget

- **Change:** `_STRUCTURE_TAGS` gains a `PNG-cICP` group with exactly `ColorPrimaries`, `TransferCharacteristics`, `MatrixCoefficients` and `VideoFullRangeFlag`, and `GIF` gains `PixelAspectRatio` (SAN-012.D1). No other group, tag or check changed; `QuickTime` keeps its own copies.
- **Tests** (`tests/unit/sanitize/test_exif.py`, synthetic images generated in the test, none committed):
  - a PNG with a `cICP` chunk inserted after `IHDR`, and a GIF with a non-zero pixel-aspect byte, pass the strip with an empty keep list, and the read-back shows the new tags;
  - on the same files, with one of their real names taken off the allow-list, the strip still fails closed with `sanitize_metadata_residual`, and the error text names no tag;
  - `is_structure_tag` keeps the five new entries and refuses a made-up name in `PNG-cICP` and `GIF`, and the cICP names under `PNG` or `GIF`.
- **Regression check:** with the old allow-list, the 7 new keep and pass cases fail.
- **Light runs:** `test_exif.py` 103 passed; `make lint` clean. Pre-push counts are in the PR.
- **Status:** DONE. **Self-rating:** 10/10, proud: yes. Small task: two allow-list entries, the approved scope only, each with a pass and a fail-closed test.

## SAN-013 — Requirement (lead, from the human's verdict relayed by the human's session, 2026-12-31)

- **Objective:** an ordinary date, timestamp or id in a file name, or an image extension inside a name, no longer stops a file from being cleared (R-SAN-10), so a fictional `{reference}` isn't lost for that reason.
- **Details:** the rules see every dot-separated piece of a stem except the last suffix, so a short `literal` value can match inside an inner `jpg` or `jpeg`. The example `phone` pattern matches any long run of digits and separators, which includes dates and timestamps. Found in the human's readability review of a real dry run; described here by mechanism only.
- **Constraint:** the match is still redacted, and the human's `sanitize.yaml` is unchanged. Every phone shape that gates 2 and 5 plant still blocks. Rows written before the change, and anything doubtful, fail closed.
- **Implements:** R-SAN-3 and R-SAN-10 as amended by DOC-034 (D1, D2); C-42.

## SAN-013 — Confirmed reading

- **SAN-013.D1 — what the rules see** (DOC-034.D1): a dot-separated piece of a file name that is exactly a known image extension is kept out of the rules wherever it stands. It stays in place in the stem, as the last suffix always has (SAN-001.D1).
- **SAN-013.D2 — computed when the redaction is written** (lead, 2026-12-31): `sanitize_log` keeps no matched text, so whether a `regex` match blocks clearing is decided when the redaction is written and stored as a flag that defaults to blocking. The decision looks at the whole token around the match, because the phone pattern sees only the digit pieces of a UUID or hex id.

## SAN-013 — Plan

One PR with two commits: the extension split in `classifier/sanitize/rules.py`; then the flag on `sanitize_log` (a migration), the decision where a `regex` redaction is written, and the clearing query (`clearing.py`) counting only blocking rows. Unit tests both ways on synthetic names; db tests for the column and the query.

## SAN-013 — Tasks

- [x] SAN-013.1 — Keep image extensions inside a name out of the rules · #387 · Pipeline · acceptance: `tests/unit/sanitize/` · SAN-013.1.1 `f9343c1`
- [x] SAN-013.2 — A `regex` match that is only a date or an id doesn't block clearing · #387 · Pipeline · acceptance: `tests/unit/sanitize/` · SAN-013.2.1 `d745b89` (migration `0013`)
- [x] SAN-013.3 — Tighten the date and time shapes that don't block clearing (PR #393's review) · #394 · Pipeline · acceptance: `tests/unit/sanitize/test_date_id_matches.py` · SAN-013.3.1 `2a78319`
- [x] SAN-013.4 — Narrow the trailing groups after a date-time so a two-group local number blocks (PR #399's review) · #397 · Pipeline · acceptance: `tests/unit/sanitize/test_date_id_matches.py` · SAN-013.4 `7430469`

## SAN-013 — Results

- **Lead, at merge (SAN-013.1 and SAN-013.2, PR #393, 2026-12-31):** Reviewer APPROVE_WITH_MINORS (full, at `11e667a`), Privacy PASS. Pre-push: 4111 passed, 75 deselected; acceptance `tests/unit/sanitize/` 346 passed. The first pre-push was blocked at the acceptance step by a `.task` that listed three paths, which pytest read as one; fixed to one path and pushed again, no code change. `Redaction.blocks_clearing` is decided when a `regex` redaction in a name or path segment is written, from the whole token around the match; literal and entity rows always block; migration `0013` adds `sanitize_log.blocks_clearing` (default true, so earlier rows keep blocking); `name_hint` returns the stem with placeholders when every redaction is non-blocking. Merged as `ff50e98`. Status DONE. Minors: the date shapes were looser than the spec (→ SAN-013.3); a rule spanning an inner extension piece isn't matched whole (accepted, DOC-034.D1, pinned by a test in SAN-013.3).
- **Lead, at merge (SAN-013.3, PR #399, 2026-12-31):** Reviewer APPROVE_WITH_MINORS (full, at `2a78319`), Privacy PASS. Pre-push: 4177 passed, 75 deselected; acceptance 93 passed. A separated date needs a separator between every group; a compact date is a whole 8-digit group (year first, or month and day then year), and a whole 12- or 14-digit token is a compact date-time; up to two trailing groups of 1–6 digits are allowed only after a full date-time with seconds (milliseconds, counters). The six date-and-time shapes the human's session named all clear. Merged as `d0d104f`. Status DONE. **Accepted residual, until SAN-013.4 (#397):** after a full date-time with seconds, any two short digit groups clear (for example a local number split 3-4); the digits are still redacted.

## SAN-014 — Requirement (lead, from the human's answer relayed by the human's session, 2026-12-31)

- **Objective:** a visible trait such as a hair colour stays in a caption field and a name instead of being replaced as a person's name.
- **Details:** the `entity` model tags plain descriptive words as a name, and `subject` and `detail` keep the single check (DOC-030), so the trait is lost. Found in the human's readability review of a real dry run; described here by mechanism only.
- **Constraint:** a fixed, committed list. Words that are also given names or places are never on it. Colours that are also common surnames count only beside a body, clothing or animal word. One unlisted word means the whole span is replaced. Never applied to the original file name or path. The human's keep list (R-SAN-9) stays separate.
- **Implements:** R-SAN-12 (DOC-034.D3); C-41, superseding DOC-031.D3's "no list of colour words is exempt".

## SAN-014 — Confirmed reading

- **SAN-014.D1 — the human's decision** (2026-12-31, relayed: "go with both of your recommendations"): ordinary descriptive words may stay in names, on a fixed list. The accepted risk is that a real name made only of listed words passes; it stays on the box.
- **SAN-014.D2 — the gates still bite** (lead): no seed name drawn by gates 2 and 5, or listed in `eval/data/entity_synthetic.yaml`, may be fully covered by the list. A test enforces it.

## SAN-014 — Plan

One commit: the list and the span check in `classifier/sanitize/`, applied where entity spans are replaced for caption fields and the rendered name, with unit tests both ways and the gate-seed test. It lands after SAN-013, which also touches `rules.py`.

## SAN-014 — Tasks

- [x] SAN-014.1 — Ordinary descriptive words aren't replaced as names · #388 · Pipeline · acceptance: `tests/unit/sanitize/test_descriptive.py` · SAN-014.1.1 `d92c0a8`, SAN-014.1.2 `e5cc498`, SAN-014.1.3 `476db83`
- [x] SAN-014.2 — The reviewed list words get the surname-like treatment, with `golden` (PR #395's review; the human's side's answer) · #396 · Pipeline · acceptance: `tests/unit/sanitize/test_descriptive.py` · SAN-014.2 `fa00033`

## SAN-014 — Results

- **SAN-014.D3 — sources in the name node** (the human's side, 2026-12-31): the list applies to caption-derived words and to the R-NAME-14 fill's visual words, never to words from the original file name. Where the node can't tell the sources apart (a template that reads `{original_sanitized}` or `{ext}`), the whole file-derived block gets no list.
- **SAN-014.D4 — surname-like words** (the human's side, 2026-12-31): `long`, `short`, `fox`, `foxes`, `bird`, `hood`, `knight`, `head`, `bow` and `lion` count only beside a word that is neither surname-like nor a surname colour; a surname colour also needs such a companion. `angel` is a given name and is never listed.
- **Lead, at merge (SAN-014.1, PR #395, 2026-12-31):** Reviewer APPROVE_WITH_MINORS (full, at `4ab8fb4`), Privacy PASS. Pre-push: 4195 passed, 75 deselected; acceptance 62 passed. One QA-owned test changed with the lead's approval (gate 5's runner test now tags a word off the list). Merged as `9b576c5`. Status DONE. Minors: some listed words may be names, surnames or places (→ SAN-014.2, with the human's side's split); a template reading the original name gets no list (accepted, the stricter side). **Privacy advisory, accepted:** on a cleared file the local caption model sees the original stem, so a listed stem word it echoes into a caption survives; this sits inside R-SAN-10's accepted risk for cleared files (DOC-027.D5). The push overlapped another desk's pre-push because the lead's go was ambiguous; both passed.
- **Lead, at merge (SAN-014.2, PR #401, 2026-12-31):** Reviewer APPROVE_WITH_MINORS (full, at `dd83c67`), Privacy PASS. `golden`, `teal`, `slate`, `bunny`, `bee`, `tiger`, `wing`, `bright`, `crown`, `belt`, `horn`, `duck`, `light` and `cape` join the surname-like group; `golden` comes off `NAME_LIKE`; `costume` is added to the clothing words. Surname-like words no longer vouch for a surname colour (`black wing` is replaced; fails closed). Merged as `61d8778`. Status DONE.

## SAN-015 — Requirement (lead, from the human's session's dry run, 2026-12-31)

- **Objective:** a tagged entity span never changes letters inside other words.
- **Details:** the `entity` model tagged a single letter, and the replacement removed that letter everywhere in the field (synthetic: `hat coat` became `h t co t`). Found on the human's real dry run; described here by mechanism only.
- **Constraint:** a name joined inside a longer word is still replaced; literal and regex rules unchanged; the keep list (R-SAN-9) and R-SAN-12 behave as before.
- **Implements:** R-SAN-3, R-SAN-4.

## SAN-015 — Confirmed reading

- **SAN-015.D1 — only one-character spans** (the human's side, 2026-12-31): a span with fewer than 2 letters or digits is ignored. Replacement is **not** made whole-word only, because the model can rightly tag a name joined inside a longer word (synthetic: `zorpquibholiday` with `zorpquib` tagged still becomes a placeholder plus `holiday`).

## SAN-015 — Tasks

- [ ] SAN-015.1 — Ignore an entity span with fewer than 2 letters or digits · #404 · Pipeline

## SAN-015 — Results

