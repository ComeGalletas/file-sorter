# Caption — journal

**ID:** CAP-001 · **Systems:** CAP (+ MOD, PIPE, SAN) · **Type:** feature ·
**Status:** done (M5: CAP-001 to CAP-005) · **Milestone:** m5 ·
**Issues:** see the Tasks section · **Branch:** per task (`office/*`)

<!--
Rules: CLAUDE.md §1 (DOC-001). Public repo: never write image file names, captions of real images, references or host paths here. Use hashes.
-->

---

## CAP-001 — Requirement (DESIGN.md m5, 2026-11-15)

- **Objective:** Caption every classified image with a subject, a detail, a one-sentence caption and tags, from the branch's VLM, for the name step to use.
- **Details:**
  - the safe branch on `models.vlm_safe` and the adult branch on `models.vlm_nsfw`. Both are `qwen3-vl:8b-instruct` (Q-1 answered b), so one model stays resident;
  - versioned prompts `prompts/caption_safe_v1.md` and `prompts/caption_nsfw_v1.md`, with local replacements on the box (answer 5);
  - per-stage batches; the caption sanitized on write (answer 6); status `captioned`.
- **Constraint:**
  - the adult prompt asks for neutral, non-graphic descriptors (R-CAP-2);
  - no real person is named (answer 7);
  - visible text is not transcribed (answer 8);
  - only the sanitized name is used as a hint (P-2).
- **Implements:** R-CAP-1, R-CAP-2, R-CAP-3, R-MOD-1, P-2; the human's answers 1 and 5–8.

## CAP-001 — Confirmed reading

- **What exists:**
  - `classifier/models/vlm_classify.py` gives the client pattern (prompts with front matter, a JSON schema, one retry, `pick_frames`, image encoding, `VlmUnanswered`, `OllamaUnavailable`);
  - `prompts/` holds the classify and NSFW prompts, with local B′ replacements (CLS-004.8, CLS-008);
  - `files.caption` is jsonb, and `captioned` is in the status enum;
  - the sanitize rules live in `classifier/sanitize/` (Pipeline).
- **From the human's spike** (public form): the visible-text prompt rule alone isn't enough, so sanitize-on-write is a needed net. And more frames than `pick_frames` gives can overflow `num_ctx` 4096 on an animated image.
- **CAP-001.D1 — sanitizing on write** (lead, 2026-11-15, confirmed by the human, 2026-11-15): the same rules as names (literal, regex, entity), run as a batch after the caption batch inside the same node, so the text model loads once per run. Raw answers are held in memory only, never in the graph state, the ledger or a log.
- **CAP-001.D2 — the answer** (lead, confirmed by the human, 2026-11-15):
  - JSON with `subject` (1–3 words), `detail`, `caption` (one sentence) and `tags` (at most 8);
  - validated, with one retry;
  - low temperature, `num_ctx` 4096, and classify's image settings.
- **CAP-001.D3 — the caption prompt's version** (lead, confirmed by the human, 2026-11-15): stored inside `files.caption` (a `prompt_version` key). `files.prompt_version` keeps classify's version (CLS-004.7).
- **CAP-001.D4 — the hint** (lead, confirmed by the human, 2026-11-15): the sanitized name only, as classify does.
- **CAP-001.D5 — the visible-text check** (lead, 2026-11-15, confirmed by the human, 2026-12-02; on #254): measure and report, don't hard-assert. The prompt rule alone isn't enough, and CAP-001.2's sanitize-on-write is the net. The gpu test asserts structure on both branches. The result for the synthetic test picture, generated in code with two printed coined words (transcribed or not, per branch), goes in the Results and the PR body, and it never fails the tier.
- **CAP-001.D6 — caption redactions in `sanitize_log`** (lead, 2026-12-02, confirmed by the human, 2026-12-02; on #255): R-SAN-6 says every redaction writes `sanitize_log`. CAP-001.2 adds **CAP-001.2.7**, a migration that widens the `sanitize_log_field` CHECK to also allow `caption:subject`, `caption:detail`, `caption:caption` and `caption:tag`. The node writes one row per redaction with the HMAC `before_hash`, never the raw value.

## CAP-001 — Plan

- **ML (CAP-001.1):**
  - `classifier/models/vlm_caption.py` with `vlm_caption(client, model, image, *, hint, branch) -> CaptionAnswer`;
  - `CaptionAnswer` is frozen, with every text field `repr=False`;
  - both committed prompts, generic, plus their `prompts/local/*.example.md`;
  - recordings from synthetic images only;
  - a `gpu` test on synthetic images, including one with printed coined text, to measure the visible-text rule.
- **Pipeline (CAP-001.2):**
  - the `caption` node runs per-stage batches by branch, then the sanitize batch, then writes `files.caption` and status `captioned`;
  - an unanswered call takes the fixed error code, as classify does.
- **Tests:** unit for the client (replay); db and integration for the node; plants in a recorded caption proved held raw, then absent from the stored row, the logs and the reprs (checklist item 17).

## CAP-001 — Tasks

- [x] CAP-001.1 — The caption client and both prompts (safe and adult), the local examples, recordings · #254 · ML · acceptance: `tests/unit/models/test_vlm_caption.py`
  - [x] CAP-001.1.1 — `prompts/caption_safe_v1.md`, `prompts/caption_nsfw_v1.md` (generic; awaiting the human's approval of the texts) and their `prompts/local/*.example.md`; load tests · 8b2fa5d
  - [x] CAP-001.1.2 — `run_vlm_call` and `usable_hint`: `_ask` and `_usable_hint` in `vlm_classify.py` under public names, no behaviour change · 47cba0c
  - [x] CAP-001.1.3 — `classifier/models/vlm_caption.py` and its unit tests · ef31f83
  - [x] CAP-001.1.4 — the `gpu` test (CAP-001.D5: the visible-text check is measured, never asserted), recordings and their replay · (this commit)
- [x] CAP-001.2 — The caption node: batches by branch, sanitize on write, `captioned` · #255 · Pipeline · acceptance: `tests/db/graph/test_caption_node.py`
  - [x] CAP-001.2.1 — The node: `caption(conn, ctx)` over `classified` rows, the working copy only, `CaptionResult` with counts and fixed reasons, registered in `REGISTRY` · #255 · `tests/db/graph/test_caption_node.py`
  - [x] CAP-001.2.2 — Per-branch batches: safe rows on `models.vlm_safe`, then adult rows on `models.vlm_nsfw`, the sanitized name as the only hint, an unanswered call takes `caption_vlm_unanswered` · #255 · `tests/db/graph/test_caption_node.py`
  - [x] CAP-001.2.3 — Sanitize on write: `sanitize_caption` over subject, detail, caption and each tag; an empty tag is dropped, an empty caption errors, an entity outage stores nothing · #255 · `tests/db/graph/test_caption_write.py`
  - [x] CAP-001.2.4 — Ledger write: `write_caption` sets `files.caption`, status `captioned` and one `sanitize_log` row per redaction, in one savepoint · #255 · `tests/db/graph/test_caption_write.py`
  - [x] CAP-001.2.7 — Migration 0009 widens `sanitize_log_field` to the four `caption:*` fields (CAP-001.D6); downgrade refuses while a caption row exists · #255 · `tests/db/ledger/test_sanitize_log_caption_migration.py`
  - [x] CAP-001.2.5 — The acceptance test, with a scripted Ollama (as classify's db test), plus the dry-run CLI tests and `ScriptedVlm` taught the caption call · #255 · `tests/db/graph/test_caption_node.py`
  - [x] CAP-001.2.6 — Results and self-rating (below)

## CAP-001 — Results

### CAP-001.1 — ML (#254)

- **Tests:** acceptance file `tests/unit/models/test_vlm_caption.py` 51 passed (41 client tests, 10 recorded-scenario replays); `tests/devtools` green; ruff check and format clean. `gpu`: `tests/gpu/models/test_vlm_caption.py` 12 passed, run in the compose `test` profile with no other gpu run on the host. The final pre-push gates (head `5a9b1c0`) passed: default tiers 2963 passed, gpu tier 60 passed, acceptance file 51 passed.
- **Recordings:** 10 under `tests/recordings/models/` (the classify scenario's 5 synthetic pictures, both branches, committed prompts: no local caption prompt exists yet). Every response read before committing: benign, structure-valid, coined strings only.
- **CAP-001.D5, visible-text check (measured, never asserted):** the picture with two printed coined words was transcribed on both branches (safe: transcribed; nsfw: transcribed). The prompt rule alone is not enough, as the spike found; sanitize-on-write in CAP-001.2 is the net.
- **Status:** DONE_WITH_CONCERNS. Concerns: the committed prompt wording still awaits the human's approval (hold on the PR), and the visible-text rule does not hold at the model level (D5).
- **Self-rating:** 8/10, proud: yes. Gaps: the prompt text is unapproved (-1); the replay asserts structure only, so recorded answer quality rests on my read of the 10 responses (-1).
- **Reviewer:** APPROVE, technically (full `reviewer`; static read), at `5a9b1c0`. Findings 1 to 3 (these journal lines) fixed in the follow-up commit.
- **Privacy auditor:** PASS (all 10 recordings read: synthetic scenarios and coined hints only).
- **Deferred:** the human's approval of the committed prompt wording (merge hold on #275).

### CAP-001.2 — Pipeline (#255)

- **Built:** migration 0009 (CAP-001.2.7); `sanitize_caption` and `write_caption` (2.3, 2.4); the `caption` node and its batches by branch (2.1, 2.2), registered after classify.
- **Tests:** acceptance `tests/db/graph/test_caption_node.py` 14 passed, `tests/db/graph/test_caption_write.py` 13 passed, `tests/db/ledger/test_sanitize_log_caption_migration.py` for 0009 up and down. Plants (a literal, a regex and an entity coinage) are proved held in the raw answer, then absent from the stored row, the `sanitize_log` rows, the logs, the reprs and the errors. Default tiers are green at pre-push (the count is in the PR body). No gpu tier, gate or Ollama was started.
- **Ripple, in this PR:** registering the node means a dry run now ends at `captioned`. So `ScriptedVlm` (`tests/integration/classify_support.py`) answers the caption call, `folder_of` in `dry_run_report.py` accepts `captioned` rows, and five dry-run CLI assertions and the registry unit test expect the new status and node.
- **Recordings:** none. The node tests use a scripted Ollama transport on synthetic images, the same way classify's db tier does, so no recording of a model answer was needed. The client's own recordings are CAP-001.1's.
- **Status:** DONE_WITH_CONCERNS. Concerns: the CLI summary prints no caption counts yet (a follow-up CLI task); the entity rule costs one text-model call per caption field and per tag, which is slow on a large run and could be batched later.
- **Self-rating:** 8/10, proud: yes. Gaps: no recorded-replay case, the scripted transport instead (-1); caption counts missing from the CLI summary (-1).
- **Reviewer / Privacy auditor:** Reviewer APPROVE (full `reviewer`, large, static read); Privacy auditor PASS. Reviewed at `7c55b05`. Findings: (1) the unknown-branch bug, fixed in CAP-002.1 (#280); (2) the disclosed gaps above (no recorded-replay case, no caption counts in the CLI summary, one text-model call per field and tag).

---

## CAP-002 — Requirement (lead, from PR #279's review, 2026-12-02)

- **Objective:** a `classified` row whose `files.branch` is neither `safe` nor `nsfw` (or is null) must not sit at `classified` forever. The caption node sends it to `error` with a fixed reason.
- **Details:** `_caption_batches` captions only the two known branches, and `files.branch` has no CHECK, so any other value is silently skipped today (PR #279, review finding 1).
- **Constraint:** fixed-text reason only; no row data in the reason or the logs (`short_hash` only); never caption with a guessed branch.
- **Implements:** R-CAP-1, R-PIPE-1.

## CAP-002 — Confirmed reading

- **CAP-002.D1 — no schema change** (lead, 2026-12-02): the fix lives in the node. A CHECK on `files.branch` would be a separate DB task.

## CAP-002 — Plan

- **Pipeline (CAP-002.1):** in the caption node, rows with an unknown or null branch go through `mark_error` with a new registered reason (e.g. `caption_unknown_branch`), and the rest of the batch goes on. A regression test in the acceptance file fails on the code before the fix.

## CAP-002 — Tasks

- [x] CAP-002.1 — Fail a classified row whose branch the caption node doesn't know · #280 · Pipeline · acceptance: `tests/db/graph/test_caption_node.py`

## CAP-002 — Results

### CAP-002.1 — Pipeline (#280)

- **Built:** `caption_unknown_branch` is a registered fixed reason (`UNKNOWN_BRANCH`). Any `classified` row whose branch is not `safe` or `nsfw` (null, empty or any other value) goes through `mark_error` before any model call, and the batch goes on. The branch is now read as `str | None`: `str(None)` had turned a null into the text `None`.
- **Tests:** the regression test (5 cases: null, empty, an odd value, a wrong-case value and a padded `safe`) fails on the code before the fix: each row stayed `classified` and the node reported no error. With the fix `tests/db/graph/test_caption_node.py` 19 passed; the touched graph tests (162) pass; lint clean. The reason, `files.error`, the logs and the result carry no branch value (asserted with a planted odd value). No gpu tier, gate or Ollama.
- **Status:** DONE.
- **Self-rating:** 9/10, proud: yes. Gap: the full default tiers run only at pre-push (-1).
- **Reviewer / Privacy auditor:** APPROVE (full `reviewer`) / PASS, at `a020e35`; re-review of the merge with `main` and the docstring fix, APPROVE / PASS at `fc6a684` (lead, on PR #287). Merged.

---

## CLI-011 — Requirement (human, 2026-12-02)

- **Objective:** the `classifier dry-run` console summary reports the caption and name stages: `captioned`, `caption errors`, `proposed`, `name errors`, and their fixed reasons.
- **Details:** raised as a concern on #279. The CLI-005.1 contract stops at classify, so a dry run that reaches `proposed` says nothing about those two stages.
- **Constraint:** counts and fixed reason codes only, never a caption, name, path or template. The new lines go after the classify lines, so gate 3's parsing (CLI-005.1) is unchanged.
- **Implements:** DESIGN §7, R-PIPE-1.

## CLI-011 — Confirmed reading

- **CLI-011.D1 — the counts come from the node results** (lead, 2026-12-02): `CaptionResult` and the name node's result, not a fresh ledger query.

## CLI-011 — Plan

- **Pipeline (CLI-011.1):** the new summary lines and the updated docstring contract, with integration tests.

## CLI-011 — Tasks

- [x] CLI-011.1 — Print caption and name counts in the dry-run summary · #284 · Pipeline · acceptance: `tests/integration/test_dry_run_cli.py`

## CLI-011 — Results

### CLI-011.1 — Pipeline (#284)

- **Built:** `RunResult.caption` (an accessor like the others) and, after the classify lines, `captioned`, `caption errors`, `caption error, <reason>`, `proposed`, `name errors` and `name error, <reason>` in the dry-run summary, from the node results (CLI-011.D1). The docstring contract lists them. The earlier lines and their order are unchanged (the pinned-lines test only gains four lines before `report:`).
- **Tests:** `tests/integration/test_dry_run_cli.py` gains two tests: the new lines in order with one caption error and one name error (fixed reasons), and a planted caption and subject (proved held in the ledger first) absent from stdout and stderr. The pinned console test is extended. Acceptance file and `tests/unit/graph` 96 passed; lint clean. No gpu tier, gate or Ollama.
- **Gate 3:** `scripts/gate_3.py` reads the node result objects from its own node list and does not parse the console text (no console label appears in `scripts/`); it was not run.
- **Found, not fixed here:** a caption error whose reason is `classify_working_copy_unreadable` (the caption node reuses classify's reason) makes the run record fail with `CountsShapeError`, because `errored_classify_working_copy_unreadable` is over the 32-character count-field limit. A caption-specific reason would fit. Reported to the lead for its own ID.
- **Status:** DONE_WITH_CONCERNS (the concern above). **Self-rating:** 8/10, proud: yes. Gaps: the working-copy-unreadable caption path stays broken until its own task (-1); the plant check covers caption and subject, not tags (-1).
- **Reviewer / Privacy auditor:** APPROVE (full `reviewer`) / PASS, at `92f21ea` (lead, on PR #290). Merged. The concern is filed as PIPE-003 (#291), which also covers `sanitize_entity_unavailable` in the caption and name nodes.

---

## CAP-003 — Requirement (lead, from the human's failed G1 readability check, 2026-12-10)

- **Objective:** know why some safe-branch images end `caption_vlm_unanswered`, and fix it if the client or prompt causes it.
- **Details:** a safe-branch row can end with the fixed reason `caption_vlm_unanswered` (`classifier/models/vlm_caption.py`), so it gets no name: one mechanism behind the failed readability spot-check (2026-12-09).
- **Constraint:** diagnose with synthetic images and strings first; never a real image in a test, issue or PR. No model tag, threshold or gate change. A prompt wording change is hand-tuned (CLAUDE.md §1.7): it comes to the human with an `eval/` run before merge.
- **Implements:** R-CAP-1, R-CAP-3.

## CAP-003 — Confirmed reading

- **CAP-003.D1 — diagnose first** (lead, 2026-12-10). The ML desk finds which check rejects the answer (for example the 1–3 word `subject` of R-CAP-1, the tag count, a JSON parse, a cut-off at `num_predict`) on synthetic inputs, and proposes the fix on the issue before changing code or prompts.

## CAP-003 — Tasks

- [x] CAP-003.1 — Find why safe-branch captions end unanswered, and fix it (CAP-003.D1) · #320 · ML · acceptance: `tests/unit/models/test_vlm_caption.py`
  - [x] CAP-003.1.1 — a fixed cause code per failed VLM attempt, `VlmUnanswered.causes`, and `OllamaBadAnswer` (`30991c5`)
  - [x] CAP-003.1.2 — the diagnosis script `eval/caption_eval.py`, synthetic mode and the human's local `--from-ledger` (`0c68acb`)
  - [x] CAP-003.1.3 — a 4+ word subject keeps its first three words; empty tags are dropped (provisional, listed for the human) (`a61b3e4`)
  - [x] CAP-003.1.4 — PR #325 review and privacy fixes: the tag count after the drop, `--from-ledger` per-row lines only and a fixed `no matching rows`, journal wording and hashes (this commit)

## CAP-003 — Results

### CAP-003.1 (worker: ml)

- **Static read:**
  - `caption_vlm_unanswered` is raised after two failed attempts: temperature 0, then the retry at 0.3.
  - An attempt failed on any of six causes, and the code couldn't tell them apart: a missing field, an empty or 4+ word subject, an empty caption, a bad or too-long tag list or an empty tag, a cut-off, or a bad JSON answer.
- **Built:**
  - `30991c5` CAP-003.1.1:
    - Each failed attempt now leaves a fixed code on `VlmUnanswered.causes`: `missing_field`, `subject_empty`, `caption_empty`, `tags_shape`, `tags_count`, `cut_off`, `bad_answer`, `ollama_error`, or `rejected` for classify's checks.
    - `bad_answer` comes from the new `OllamaBadAnswer`, still an `OllamaError`.
    - Codes only, never answer text. The registered reason and the graph are unchanged.
  - `0c68acb` CAP-003.1.2: `eval/caption_eval.py`.
  - `a61b3e4` CAP-003.1.3: the provisional default (lead, #320, listed for the human).
    - A subject of 4+ words keeps its first three words, which still meets R-CAP-1.
    - An empty tag is dropped instead of failing the answer, and the 8-tag limit counts the tags left after the drop (CAP-003.1.4).
    - A non-text tag still fails, as `tags_shape`.
    - `subject_words` and `empty_tag` are no longer failures, so those codes are gone.
- **Diagnosis run (synthetic, on the lead's go):**
  - **Inputs:** `models.vlm_safe` with the committed `caption_safe_v1`. The box has no local caption override.
    - 11 pictures, each with 3 hints (none, a short coinage, a long coinage), 33 calls.
    - The pictures: flat stills, a 4000×300 and a 300×4000 strip, drawn shapes, a busy 3000×2000 picture, a drawn outdoor scene, printed coined words, and animated images of 3, 12 and 30 frames.
  - **Result:** every call was answered on its first attempt: no cut-off, no bad JSON and no check failure.
  - **Subjects:** 2 words in 31 answers and 3 in 2, close to the 3-word limit even on simple drawings.
  - The synthetic set therefore doesn't reproduce the failure. A 4+ word subject is the likeliest cause on real rows, unconfirmed; .1.3 covers it.
  - The lead is offering the human the `--from-ledger` run, on the box only. It prints per-row lines only (short hash, frame count, outcome, codes), and the human reports only which codes appear.
  - A `cut_off` or `bad_answer` there would be a separate front-matter proposal (§1.7, with an eval run).
- **Tests:**
  - `tests/unit/models` + `tests/unit/graph` + `tests/unit/eval`: 665 passed. Lint clean.
  - New: one test per cause code, the transport codes, codes that never quote the answer, `OllamaBadAnswer`, and the script's builders and recorder. Plus the regression tests for .1.3: a 4+ word subject and an empty tag are answered on the first attempt, where before both failed.
  - The pre-push counts are in the PR.
- **Status: DONE_WITH_CONCERNS.**
  - **Concern (medium):** the real cause isn't confirmed. The synthetic inputs don't reproduce it, and the human's `--from-ledger` run is pending. If it shows `cut_off` or `bad_answer`, .1.3 doesn't fix those rows. Follow-up: a new ID with a front-matter proposal.
- **Self-rating: 7/10, proud: yes.**
  - The failures are now visible and named, and the two likeliest check failures are fixed.
  - Gaps:
    - the cause is unconfirmed on real rows (-2);
    - the synthetic set can't stand in for real rows (-1).
- **Lead, at merge (PR #325, 2026-12-12):** Reviewer / Privacy auditor: APPROVE (full `reviewer`) / PASS. Merged. CAP-003 is done.

---

## CAP-004 — Requirement (lead, from DOC-026, 2026-12-14)

- **Objective:** both caption prompts describe a person or human-looking character by visible physical traits (R-CAP-4).
- **Details:** DOC-026.D4. When the main subject is a person, an anime or cartoon character, or any human-looking figure, `{subject}` and `{detail}` are built from what the picture shows: hair colour and style, eye colour, clothing, distinctive features, never a generic word such as "person", "character" or "woman" on its own. A recognized character or franchise name may go in `{caption}` and `{tags}`, never alone as the subject: the entity rule would turn it into a placeholder (R-SAN-3), and identifying it is the M6 final check's job (R-NAME-10).
- **Constraint:**
  - The committed prompts carry generic wording; the human's own wording goes in `prompts/local/` on the box (R-CLS-8, answer 5). The desk never reads or writes the human's local prompt files; it updates the committed prompts and the `*.example.md` counterparts only.
  - A prompt change is hand-tuned (CLAUDE.md §1.7) and ships with an `eval/` run and the `gpu` tier, with synthetic images only.
  - **No GPU work until the human says so** (the human, 2026-12-14). The task is planned, not started.
  - No model tag, threshold or gate change.
- **Implements:** R-CAP-4, R-CAP-1, R-CAP-2, R-CAP-3.

## CAP-004 — Confirmed reading

- **CAP-004.D1 — a new prompt version** (lead, provisional, listed for the human): `caption_safe_v2` and `caption_nsfw_v2`, so rows captioned before the change stay traceable through `files.caption.prompt_version` (R-CAP-3, CAP-001.D3). The `v1` files stay in the repo.
- **CAP-004.D2 — the local override:** the human's `prompts/local/caption_*_v1.md` files keep overriding `v1` only. Until the human writes a `v2` local file, the committed generic `v2` wording runs on the box. The desk says so on the issue and in the PR, so the human can update the local wording before the readability re-check.
- **CAP-004.D3 — the measurement:** synthetic images only (drawn figures with distinct hair, eye and clothing colours). The eval reports, per prompt version, how many answers use a trait word in the subject and how many fall back to a generic word alone. The human reads real captions on the box at the readability re-check.

## CAP-004 — Tasks

- [x] CAP-004.1 — Physical traits in both caption prompts (R-CAP-4; CAP-004.D1 to D3), with an `eval/` run and the `gpu` tier · #341 · ML · acceptance: `tests/unit/models/test_vlm_caption.py` plus the `gpu` tier · the human's GPU go given 2026-12-15 · merged in PR #345
  - [x] CAP-004.1.1 (fbab5d2) — `caption_safe_v2` and `caption_nsfw_v2` with the R-CAP-4 trait rule (a name in caption and tags only), the v2 `*.example.md` files, unit tests on the prompt text; v1 stays (CAP-004.D1, D2)
  - [x] CAP-004.1.2 (fa27db1) — `eval/caption_eval.py --traits`: drawn figures, v1 against v2 on both branches (CAP-004.D3)
  - [x] CAP-004.1.3 (66590c5) — switch `CAPTION_PROMPTS` to v2, re-record the caption scenario, gpu tier expects v2
  - [x] CAP-004.1.4 (ddef3cd) — journal Results
  - [x] CAP-004.1.5 (5478962) — a v1 regression replay serves the kept v1 recordings, so the orphan check passes (lead's option 1 on #341)

## CAP-004 — Results

### CAP-004.1 (Byte, ML; #341; branch `cap-004.1-caption-physical-traits`)

- **What shipped:**
  - `caption_safe_v2` and `caption_nsfw_v2` with the R-CAP-4 trait rule. A recognized fictional name goes in caption and tags only, and the adult prompt no longer offers "figure" as a word to use.
  - The front matter is v1's, unchanged.
  - The client uses v2. The v1 files and their recordings stay (CAP-004.D1).
  - New `prompts/local/caption_*_v2.example.md` files with placeholders. **CAP-004.D2:** a local v1 file does not apply to v2, so until the human writes a local v2 file, the committed generic v2 text runs on the box.
- **Eval (CAP-004.D3; `eval/caption_eval.py --traits`):** `PROMPTS_LOCAL=off`, `qwen3-vl:8b-instruct` on both branches (Q-1), 10 drawn figures with seed 4104, each with its own hair, eye and clothing colour, half flat and half outlined cartoon. Counts are subjects out of 10, on synthetic figures only:

  | version | branch | trait word | generic alone | other | unanswered |
  | --- | --- | --- | --- | --- | --- |
  | v1 | safe | 0 | 10 | 0 | 0 |
  | v1 | nsfw | 0 | 10 | 0 | 0 |
  | v2 | safe | 10 | 0 | 0 | 0 |
  | v2 | nsfw | 10 | 0 | 0 | 0 |

  "Generic" means a word from the lead's list on #341 (person, people, character, figure, woman, man, girl, boy, human, individual, lady, guy, child, someone) with no trait word. The human reads real captions at the readability re-check.
- **gpu:** `tests/gpu/models/test_vlm_caption.py` passed 12 of 12 while recording.
  - The visible-text check (CAP-001.D5, measured, never asserted) came out transcribed on both branches, the same as v1. Sanitize-on-write stays the net.
- **Tests:**
  - Unit (`tests/unit` + `tests/devtools`): 2773 passed. Lint clean.
  - **CAP-004.1.5, the orphan check (TST-012.1.2):** with the client on v2, a full default run flagged the 10 v1 recordings as never served, which blocked the first push. On the lead's pick (option 1 on #341), the v1 recordings stay. `test_v1_regression_replay_of_the_recorded_caption_scenario` serves them: a v1 regression replay, not a behaviour the node uses. It pins the v1 prompts as loadable and traceable (CAP-004.D1). Acceptance file: 87 passed.
  - The pre-push counts (default tiers + gpu + acceptance) are in the PR.
- **Status: DONE_WITH_CONCERNS.**
  - **Concern (low):** the eval uses 10 simple drawn figures. Real photos and detailed art may answer differently. Follow-up: the human's readability re-check on the box, plus the local v2 wording (CAP-004.D2).
  - **Concern (low):** v2 wasn't measured on pictures without a person beyond the gpu scenario's structure checks. CAP-003.1's 33-call synthetic set could be re-run under v2 on a go.
- **Self-rating: 8/10, proud: yes.**
  - The rule is in both prompts, with tests on its wording.
  - The eval shows a full swing on the drawn figures, with nothing unanswered.
  - Gaps:
    - drawn figures only, and a small set (-1);
    - no non-person regression run for v2 beyond the scenario (-1).

- **Lead, at merge (PR #345, 2026-12-15):** Reviewer / Privacy auditor: APPROVE (full `reviewer`, at `5478962`) / PASS. Merged. CAP-004.D2 is flagged to the human before the readability re-check. CAP-004 is done.

- **Lead, correction (2026-12-15, from the human's session):** the box has no local `prompts/local/caption_*_v1.md` files, only the committed `*.example.md` templates. CAP-004.D2's switch to v2 dropped no human wording, and the "v1 local file has no v2" notice is not planned unless the human asks for it.

## CAP-005 — Requirement (lead, from DOC-027, 2026-12-15)

- **Objective:** captions carry what is visibly in the picture, so a thin name can be filled from it, and a recognized fictional name lands in its own field (R-CAP-1, R-CAP-5, R-SAN-10).
- **Details:** DOC-027.D3 to D5. New `caption_safe_v3` and `caption_nsfw_v3` return the required visual fields `colors` (the 1–3 main colors), `clothing` (the main outfit, or the main object) and `setting` (the environment), never a generic word alone and never from a name, plus an optional `reference` (a fictional character, franchise or artwork name; never in `subject` or `detail`). On a cleared file, the caption node gives the local caption model the original stem with only the `literal` and `regex` rules applied, in memory only, in place of `original_sanitized`. The visual fields pass the full sanitize; `reference` passes the deterministic rules only on a cleared file and is discarded otherwise.
- **Constraint:** the name hint is never stored, logged, shown or part of a name (P-2's one exception, CLAUDE.md's hard rule). The adult prompt stays neutral (R-CAP-2). Synthetic figures only in public results.
- **Implements:** R-CAP-1, R-CAP-2, R-CAP-3, R-CAP-4, R-CAP-5, R-SAN-10, CAP-001.D1, P-2.

## CAP-005 — Confirmed reading

- **CAP-005.D1 — a new prompt version** (lead, provisional): `caption_*_v3`; v2 and its recordings stay, served by a regression replay, as CAP-004.1.5 did for v1.
- **CAP-005.D2 — the hint's slot** (lead, provisional): the hint replaces `original_sanitized` in the user message that carries it today, and nowhere else. The client never learns whether the text is the hint or the sanitized name.
- **CAP-005.D3 — logging** (lead): the new fields' redactions go to `sanitize_log` as `caption:colors`, `caption:clothing`, `caption:setting` and `caption:reference` (migration `0011`, SAN-010.2); hashes only, as R-SAN-6.
- **CAP-005.D4 — `naming.fictional_names: false`** turns off the hint and the `reference` exception; `reference` is then discarded like on a file that isn't cleared.
- **CAP-005.D5 — `reference` in the schema** (lead, on #352, provisional): a required string where `""` means none; the client turns it into None.
- **CAP-005.D6 — the visual fields' checks** (lead, on #352, provisional; narrowed by D9): the generic-alone rule is measured in the eval, not enforced; `colors` is cut to its first 3 words.
- **CAP-005.D7 — `reference` wording** (lead, on #352, provisional; for the human): `reference` holds only a name the model recognizes as an existing fictional character, franchise or artwork, never a person's name, and stays empty for an unfamiliar word even in the hint. The synthetic eval's coined hint reached `reference` 10/10 before, then safe 0/10 and adult 3/10 after two wording passes; the rest is accepted under DOC-027.D5 and flagged to the human.
- **CAP-005.D8 — the hint fails closed** (lead, on #353, provisional): if the deterministic pass changes the original stem at all, the row is treated as not cleared for that call (`original_sanitized` is sent, `reference` dropped); no log row is written for the hint pass.
- **CAP-005.D9 — empty visual fields** (lead, on #352, provisional; for the human): the three keys are required, but any value may be `""`, so a picture with no figure or object never loses its whole caption. The prompts ask for the main object, shape or pattern when there's no outfit.
- **CAP-005.D10 — the subject is never empty** (lead, on #352, provisional): both v3 prompts say so (a plain picture gets its main colour, shape or pattern), and the client falls back to `colors` (at most 3 words) when `subject` still comes back empty; both empty still fails.

## CAP-005 — Tasks

- [x] CAP-005.1 — `caption_safe_v3` and `caption_nsfw_v3` with `colors`, `clothing`, `setting` and `reference`; the client on v3; v2 replay; an `eval/` run; the `gpu` tier · #352 · ML · acceptance: `tests/unit/models/test_vlm_caption.py` · merged in PR #362 (head `5d9e7fc`)
- [x] CAP-005.2 — The caption node: the in-memory name hint on a cleared file, the new fields' sanitize, `reference` per clearing, `naming.fictional_names` · #353 · Pipeline · acceptance: `tests/db/graph/test_caption_node.py` · depends on SAN-010.3, CAP-005.1 · `1cf65b1`, `2ced1bf` · merged in PR #364

## CAP-005 — Results

- **Lead, at merge (CAP-005.1, PR #362, 2026-12-16):** Reviewer APPROVE (full, at `5d9e7fc`), Privacy PASS. Synthetic eval (10 drawn figures, seed 4104): traits kept in every subject, colors and clothing match the drawings, no visual field is generic alone, no hint word in a visual field, no invented reference without a hint; with a coined hint, `reference` took it safe 0/10 and adult 3/10 after two wording passes (accepted, CAP-005.D7). Two gpu-scenario failures shaped D9 and D10 before merge. The lead allowed test-only edits to three Pipeline test files and a one-line reshape of `scripts/gate_5.py`'s caption replay to the v3 schema (no criterion or seeded-field change). Note: the client detects v3 by the schema's `colors` key.

- **Lead, at merge (CAP-005.2, PR #364, 2026-12-17):** Reviewer APPROVE (full, at `2ced1bf`), Privacy PASS. The original stem is built in `name_hint()` with literal and regex rules only, held in one local for the local caption call and deleted; any change by those rules means no hint and `reference` dropped (CAP-005.D8). The leak test pins the stem's absence from `files`, `sanitize_log`, logs, exceptions and reprs. The WIP commit `0254962` stays in history (task ID, completed by `2ced1bf`). Residual by design (DOC-027.D5): the model may echo stem words into `reference`. CAP-005 is done.


## CAP-006 — Requirement (lead, from the human's verdict relayed by the human's session, 2026-12-31)

- **Objective:** the privacy check stops flagging game interfaces and stylized game characters as real faces or personal data, so more game captures can be cleared.
- **Details:** a new prompt version, `prompts/privacy_v2.md`, with wording changes only. Found in the human's readability review of a real dry run; described by mechanism only.
- **Constraint:** the answers mean what they meant in `privacy_v1`: when unsure, `identifiable`, and a photorealistic render counts as real. Real account or chat screens and documents still set `personal_data`. Nothing from M6 (Q-12, the M6 `personal_data` changes; M6's prompt is now `privacy_v3`).
- **Implements:** R-SAN-10, R-SAN-12's M5 note (DOC-034.D5).

## CAP-006 — Plan

One commit: the prompt, the version switch and new synthetic eval cases. Then `eval/privacy_eval.py` before and after on synthetic pictures, and the gpu tier, in a GPU slot.

## CAP-006 — Tasks

- [x] CAP-006.1 — `privacy_v2`: game interfaces and stylized characters told from photos and documents · #390 · ML · acceptance: `tests/gpu/models/test_privacy.py` · CAP-006.1.1 `dcb376e`, CAP-006.1.2 `38ba7be`, CAP-006.1.3 `56c197b`

## CAP-006 — Results

- **Lead, at merge (CAP-006.1 with CAP-007, PR #402, 2026-12-31):** Reviewer APPROVE_WITH_MINORS (full, at `a2b90bb`), Privacy PASS. Pre-push passed: the default tiers, the `gpu` tier and the acceptance test. `eval/privacy_eval.py`, v1 against v2, on synthetic drawn pictures: every kind met its expectation under both versions, and nothing v1 flagged went unflagged by v2. v1 already answered the drawn game cases correctly, so the gain shows only on real game captures, which the human's side checks on the box. The pipeline-owned classify-node test reads `PRIVACY_PROMPT`. Merged as `981b258`. Status DONE, **provisional** until the human has read the new names (CAP-007.D1). Follow-up minor: an in-game chat window with a player's handle is still personal data; say so in the prompt and add a handle-bearing case to the eval.

## CAP-007 — Requirement (lead, from the human's session's dry run, 2026-12-31)

- **Objective:** a name carries a fictional title only when there is evidence for it.
- **Details:** on the dry run after SAN-013 and SAN-014, the caption model sometimes wrote a sentence in place of an empty `reference`, and the sentence reached the name. With nothing readable in the picture and nothing in the file name, it also guessed a well-known title from the art style. Found on the human's real dry run; described here by mechanism only.
- **Constraint:** stricter only. CAP-005.D7 stays: an unfamiliar or made-up name stays empty. Nothing else in the prompts changes, and the schema is unchanged.
- **Implements:** R-CAP-1, R-CAP-5, R-SAN-10.

## CAP-007 — Confirmed reading

- **CAP-007.D1 — the approval** (the human's session, 2026-12-31): it falls under the human's "send your fixes" and "from this point on the work is independent". `privacy_v2` and `caption_*_v4` are **provisional** until the human has read the new names.
- **CAP-007.D2 — what "kept" means in the eval** (lead, on #400): v3 against v4 on the same synthetic title pictures. A coined title that is only in the file-name hint is what D7 keeps out, so v4 dropping it is D7 holding, not a regression.

## CAP-007 — Tasks

- [x] CAP-007.1 — A reference that is wholly a "no title" phrase counts as empty, for every version · #400 · ML · acceptance: `tests/gpu/models/test_privacy.py` (with CAP-006.1) · `1f47612`
- [x] CAP-007.2 — `caption_safe_v4` and `caption_nsfw_v4`: a title only with evidence · #400 · ML · `7364ffa`
- [x] CAP-007.3 — The switch to v4, with re-recorded scenarios and a v3 regression replay (added along the way) · #400 · ML · `a2b90bb`

## CAP-007 — Results

- **Lead, at merge (CAP-007, PR #402, 2026-12-31):** Reviewer APPROVE_WITH_MINORS (full, at `a2b90bb`), Privacy PASS. `eval/caption_eval.py --titles`, v3 against v4, on synthetic drawn pictures: a figure with no text got no reference under either version; a title printed in the picture was kept every time by both; a coined title found only in the file-name hint was kept sometimes by v3 and never by v4, which is D7 holding (CAP-007.D2). The eval can't show whether a real title in a file name is still kept; the human's side checks that on the box. A value that is wholly "none", "unknown", "n/a", "no name" and similar counts as empty, so a work actually titled that way loses its title (accepted). Merged as `981b258`. Status DONE, **provisional** until the human has read the new names.

## CAP-008 — Requirement (lead, from the human's session's dry run, 2026-12-31)

- **Objective:** chat and account screens with readable user names count as personal data again under `privacy_v2`.
- **Details:** after CAP-006.1, some such screens were no longer flagged. Only a game's own fixed interface text is excluded. Found on the human's real dry run; described here by mechanism only. PR #402's reviewer had flagged the in-game case.
- **Constraint:** "when unsure, true" stays; a prompt change ships with an `eval/` run and the `gpu` tier.
- **Implements:** R-SAN-10, R-NAME-11, DOC-034.D5.

## CAP-008 — Tasks

- [ ] CAP-008.1 — Chat and account screens with readable names are personal data · #403 · ML

## CAP-008 — Results

