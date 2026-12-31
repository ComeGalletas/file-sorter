# Process standard — journal

**ID:** DOC-001 · **Systems:** DOC (+ TST) · **Type:** process · **Status:** done · **Milestone:** — ·
**Issues:** — (pre-repo) · **Branch:** pre-repo, committed at bootstrap

---

## DOC-001 — Requirement (human, 2026-10-05)

- **Objective:** Adopt the human's pygame project conventions for development, indexes, journals, IDs, commits and testing in this project.
- **Details:** Review that project's CLAUDE.md, map each convention onto file-sorter's design, and write it into CLAUDE.md, DESIGN.md and `docs/`.
- **Constraint:**
  - PRs keep this project's already configured flow: agent-office issues and PRs, hooks, and the lead's allow/deny permissions.
  - Confirm the mapping with the human before writing.
- **Implements:** DESIGN.md §12 (process).

## DOC-001 — Confirmed reading

- **DOC-001.D1:** The conventions come from pygame commit `7c72ca4`, the last full CLAUDE.md. That project's `main` CLAUDE.md lost its process section in `ddd4677`, and `58fdf16` restored only fragments, so HEAD is not a usable source. A separate repair task was suggested for that repo.
- **DOC-001.D2:** Work IDs `<SYS>-<NNN>` are separate from DESIGN.md's spec IDs `R-<SYS>-<n>`. Work items cite the spec IDs they implement. (human, 2026-10-05)
- **DOC-001.D3:** The system codes are DESIGN.md's spec prefixes (ING, SAN, CLS, CAP, RAG, NAME, FOP, API, MOD, PIPE, CFG, RUN), plus DB, CLI, TST and DOC.
- **DOC-001.D4:** A task is one GitHub issue, one worktree and one PR. A subtask is one commit. Decisions are `.Dn`.
- **DOC-001.D5:** Journals in `docs/journals/` replace the plan's `docs/tasks/<id>.md`. The lead owns `docs/` and the index. A worker edits only its own task lines and Results subsection, so parallel PRs don't conflict.
- **DOC-001.D6:** This project's PR flow, hooks (C-17) and lead allow/deny rules (C-16) win over the pygame rules "no CI, hooks or gates" and "PRs only when asked". (human, 2026-10-05)
- **DOC-001.D7:** There is no "worktree or current branch?" question, because workers always get a worktree. Branches are named `<task-id>-<slug>`, or keep agent-office's name if it assigns one.
- **DOC-001.D8:** Test tiers are assigned by path: `unit`, `db`, `integration`, `gpu`, `gate`. A tier audit catches mis-tiered tests. Tests never skip themselves to green. Seeds are pinned, recorded model responses replace live calls outside `gpu`, and expensive fixtures are shared.
- **DOC-001.D9:** The test-runner history lives in `$AGENT_LOG_ROOT/qa/test-history.md`, local only and not in the public repo.
- **DOC-001.D10:** The template's triage block, completion status and self-rating loop are adopted. Its talk-style rules and its fan-out/critic tournament are not. (human, 2026-10-05)
- **DOC-001.D11:** The pygame DOC-002 rule (hand-tuned `data/` values: flag and ask) maps to `config.yaml` thresholds, `prompts/`, and category and template seeds.
- **DOC-001.D12:** PRs merge with a merge commit (`gh pr merge --merge`), so each subtask's ID stays searchable in `main`'s history.

## DOC-001 — Plan

- **CLAUDE.md:** §1 process standard, §2 working a task (triage, workflow, completion status, self-rating), §3 tests, plus the ownership update (the lead owns `docs/`).
- **DESIGN.md:** the §10 layout and §12 process summary.
- **New files:** `docs/journals/INDEX.md`, `docs/journals/TEMPLATE.md`, `docs/plans/TEMPLATE.md`.
- **Backfill:** this session's earlier work as DOC-002 and DOC-003.

## DOC-001 — Tasks

- [x] DOC-001.1 — Review the pygame conventions (CLAUDE.md history, INDEX.md, journals, commits, pytest tiers, settings, test-runner agent) → `pre-repo`
- [x] DOC-001.2 — Write the process standard, triage, status, self-rating and test sections into CLAUDE.md → `pre-repo`
- [x] DOC-001.3 — Update the DESIGN.md §10 layout and §12 process summary → `pre-repo`
- [x] DOC-001.4 — Add the index, journal template and milestone plan template → `pre-repo`
- [x] DOC-001.5 — Backfill DOC-002 and DOC-003 journals and index rows → `pre-repo`

## DOC-001 — Results

- **Status:** DONE.
- **Triage:** medium (docs only, several files, process contract) · no tests (no code exists yet) · solo.
- **Tests:** none applicable before bootstrap. The tiers, the tier audit and the test-runner agent are built in M1 by QA.
- **Self-rating:** 8/10, proud: yes. Gaps:
  - Branch naming depends on how agent-office names worktree branches, which is unverified until setup step 5.
  - Hook scripts that enforce the tiers don't exist yet (bootstrap step 4).
- **Deferred:** `.claude/agents/test-runner.md`, `tests/conftest.py` tier mapping and `tests/devtools/test_tier_audit.py`, all built in M1 bootstrap tasks (TST).

---

## DOC-004 — Requirement (human, 2026-10-06)

**Objective:** settle the three ownership and storage rules the M1 G0 plan (PR #23) raised, before any M1 work is assigned.

**Details:**
- Who writes a task's acceptance and unit tests (TST-002.D1).
- Who owns the config loader at the package root (CFG-001.D1).
- Whether the ledger may store source paths before the M2 sanitizer exists (ING-001.D2).

**Constraint:** a rule change goes in its own PR, judged under `main`'s rules (RUN-007.D2). Human-side PR (RUN-002.D16), so the index row is the lead's to add (RUN-002.D13).

## DOC-004 — Confirmed reading

- **DOC-004.D1 (= TST-002.D1):** **The implementing worker writes its own task's tests**, in the same commit as the code, under `tests/<tier>/<package>/`. §3 already requires that every behavior change ships its test in the same commit; the roles table giving all of `tests/` to QA contradicted it. QA owns the shared test infrastructure (`tests/conftest.py`, `tests/devtools/`, `tests/recordings/`, `fixtures/`, `scripts/gate_*.py`) and reviews test quality. The role guard is location-based and needs no change. (human, 2026-10-06)
- **DOC-004.D2 (= CFG-001.D1):** **The config loader is `classifier/config.py`, owned by Pipeline.** The roles table had no owner for the package root. (human, 2026-10-06)
- **DOC-004.D3 (= ING-001.D2):** **The source path is the one stored exception to "no unsanitized filenames".** DESIGN.md §5 already puts `source_path` and `duplicate_paths` in the ledger, and the bot needs the path to read the original. The container path (`/source/...`) may be stored in the local ledger and in the local reports under `results_root/reports/`, and nowhere else. Logs, console and test output, issues, PRs and journals carry hashes only. P-2 is unchanged: no model sees the unsanitized filename. (human, 2026-10-06)
- The M1 plan's other answers stay in their own journals, recorded by the lead: PIPE-001.D1 (an M1 dry run ends at the last status a node set), ING-001.D1 (thumbnails move to M2) and TST-002.D2 (gate 1 ingests `fixtures/images/` twice against a fresh `db-test`). (human, 2026-10-06)

## DOC-004 — Tasks

- [x] DOC-004.1 — CLAUDE.md (the hard rule, the roles table, the line under it), DESIGN.md §12, and the QA, Pipeline and README desk briefs

## DOC-004 — Results

- **Status:** DONE.
- **Triage:** small. Rule text only, in docs and briefs, with no behavior change. The tests come from the pre-push gate.
- **Self-rating:** 9/10, proud: yes. Gap: ownership of `tests/` is now split by path and purpose rather than by one folder. The tier audit and the reviewer are what catch a worker editing shared infrastructure.

---

## DOC-005 — Requirement (human, 2026-10-06)

**Objective:** the public repo states nothing about the human's image folder or labels, aggregates included.

**Details:** PR #23's privacy audit failed two lead lines that gave a count and a file-type mix, and the lead found the same kind of text already on `main`: the target folder profile in DESIGN.md §1, the gate wording, and counts and distributions in four journals. None named or captioned an image, but the auditor reads the hard rule's "anything that describes the human's images" as covering aggregates, and `main` should meet the standard it enforces.

**Constraint:** a rule change in its own PR (RUN-007.D2); human-side (RUN-002.D16), so the index row is the lead's (RUN-002.D13). `main`'s history can't be rewritten (no force-push), so the removed text stays in the history.

## DOC-005 — Confirmed reading

- **DOC-005.D1:** **No aggregates about the human's folder or labels in the public repo**: no counts, sizes, file-type mix, content profile or label distributions. Gates are stated against `fixtures/labels.csv` ("every real image labelled"), not a number; the numbers live in the git-ignored files. CLAUDE.md's hard rule and the privacy auditor's check 4 now say so explicitly. (human, 2026-10-06)
- The design itself stays: the format and topic vocabularies, the decisions' rules and their example folder mappings describe the classifier, not the folder.

## DOC-005 — Tasks

- [x] DOC-005.1 — Rule text (CLAUDE.md, the privacy auditor's check 4); scrub DESIGN.md (§1 profile, `products` note, M3/M4 gates, Q-8) and the categories, design review, workspace and bootstrap journals
- [x] DOC-005.2 — Review round 1: the gate 3 and gate 5 stubs' docstrings and `CRITERION` strings (finding 1, missed because the first search skipped `*.py`); DESIGN.md §4.3's filename hint stated as the Windows default (finding 2)

## DOC-005 — Results

- **Status:** DONE.
- **Triage:** small. Docs, journals and one auditor-brief clause; no behavior change. Tests from the pre-push gate.
- **Check:** the first search skipped `*.py` and missed two gate stubs (review round 1, finding 1). The repeat search covers every tracked file, scripts included, and finds no count, size or profile of the human's folder. No test asserts a gate's `CRITERION` text. The only remaining numbers are the archived plan's own sample size in `docs/PLAN.md` (the original plan, not the human's folder) and model download sizes in `scripts/fetch_models.py`.
- **Self-rating:** 9/10, proud: yes. Gap: the old text remains in `main`'s public history; only a history rewrite would remove it, which the rules forbid.

---

## DOC-007 — Requirement (human, 2026-10-07)

**Objective:** carry the M2 G0 answers that change standing rules or the spec, in their own PR (RUN-007.D2), before the tasks that depend on them merge.

**Details:** the human accepted all nine decisions in `docs/plans/m2.md` (PR #59) as recommended. Five of them (D1–D5 below) change CLAUDE.md, DESIGN.md or the runtime, which is human-side work (RUN-002.D16). The other five are the lead's to record in its journals: the backlog scope (CFG-002, TST-003 and TST-004 in M2, RUN-004 after M3), SAN-001.D6 (no `claude` backend or OCR in M2), SAN-001.D7 (working copies persist in `.work/`) and TST-005.D2 (gate 2's seeded names).

**Constraint:** human-side PR; the index row is the lead's (RUN-002.D13).

## DOC-007 — Confirmed reading

- **DOC-007.D1 (= ING-001.D2, option A):** **The source-path exception is permanent**, for the ledger and the local reports, with two limits from M2 on: no model ever receives the path or the raw file name, only `files.original_sanitized` (P-2); and the M4 API and UI show sanitized names and hashes, never `source_path`. The dry-run CSV keeps `source_path` beside a new `sanitized_name`. (human, 2026-10-07)
- **DOC-007.D2 (= SAN-001.D5):** **`sanitize_log.before_hash` is HMAC-SHA256** keyed with `SANITIZE_LOG_KEY`. `make init` generates the key into the local `.env`, `.env.example` names it, and compose passes it to the `app` and `test` containers only, never to `fetch`, the one app-image container with internet access (DESIGN.md R-SAN-6). A plain hash of a short value, such as a first name, could be reversed by hashing guesses. (human, 2026-10-07)
- **DOC-007.D3 (= SAN-001.D4):** **The ICC colour profile is kept**, with the file-structure tags (dimensions, encoding). Without it, wide-gamut images render with shifted colours (DESIGN.md R-SAN-2). (human, 2026-10-07)
- **DOC-007.D4 (= ING-002.D1):** **Thumbnails are `.work/thumbs/<source_hash>.webp`.** 8 hex chars collide on a big folder (DESIGN.md R-ING-5). (human, 2026-10-07)
- **DOC-007.D5 (= TST-005.D1):** **The worker whose task makes a recording commits it**, under `tests/recordings/<package>/`, from synthetic strings only. QA owns the recording format and the replay fixture, as DOC-004.D1 split the tests (CLAUDE.md §3, the roles table, and the QA and README briefs). (human, 2026-10-07)

## DOC-007 — Tasks

- [x] DOC-007.1 — CLAUDE.md (the exception, §3 recordings, the QA row), DESIGN.md (R-ING-5, R-SAN-2, R-SAN-6), the Makefile's `init`, `.env.example`, `docker-compose.yml`, and the QA and README briefs
- [x] DOC-007.2 — Review round 1 (PR #60): D1's limits in DESIGN.md (P-2, §5, the dry-run CSV) and in the Pipeline and API/UI briefs; DESIGN.md §12's QA line; the key on `app` and `test` only, not the shared env that `fetch` inherits; the count in Details

## DOC-007 — Results

- **Status:** DONE.
- **Triage:** small to medium. Rule and spec text, plus one generated secret wired through `init` and compose; no product code.
- **Review round 1 (PR #60), all findings fixed (DOC-007.2):**
  - D1's limits are now in the normative spec too: P-2, §5's `source_path` note, and the dry-run CSV under `results_root/reports/`. The Pipeline and API/UI briefs carry them as well.
  - DESIGN.md §12 matches CLAUDE.md on recordings.
  - `SANITIZE_LOG_KEY` is set on `app` and `test` only. `fetch`, on the egress network, no longer inherits it, and no longer fails to start without it.
  - The miscount in Details is fixed.
- **Tests:** the default tiers, 442 passed. `docker compose config` shows the key on `app` and `test` and not on `fetch`.
- **Self-rating:** 9/10, proud: yes. Gap: no unit test covers `init`'s key generation, as for the existing secrets; it was checked by hand.

---

## DOC-008 — Requirement (human, 2026-10-12)

**Objective:** carry the M3 G0 answers that change the spec, the rules or the desk briefs, in their own PR (RUN-007.D2).

**Details:** the human accepted all six decisions in `docs/plans/m3.md` (PR #104) as recommended, with one tweak to TST-008.D1. The lead records the rest in its journals: CLS-003.D1 (calibration scope B), CLS-003.D2 (values in `config.yaml` and migration `0004`) and TST-008.D2 (a `calibration-only` tag).

**Constraint:** human-side PR (RUN-002.D16); the index row is the lead's (RUN-002.D13).

## DOC-008 — Confirmed reading

- **DOC-008.D1 (= CLS-002.D10, option A):** **classify stores the SigLIP image vector** as `files.image_vec vector(1152)`, for `reclassify` and M6 to reuse (DESIGN.md §5). It stays in the local ledger. (human, 2026-10-12)
- **DOC-008.D2 (decision 6):** **the privacy checklist is in every worker's brief**: `.claude/roles/README.md`, as the plan front-loads it into every issue. `ml.md` names ML's ownership of `classifier/models/classify_rules.py`, and says calibrated values stay proposals until the human approves them (CLS-002.D1, CLS-003). CLAUDE.md's "Current phase" says M3. (human, 2026-10-12)
- **DOC-008.D3 (= TST-008.D1, with the human's tweak):** **what gate 3 and the calibration publish.** In public, a verdict per criterion, with a percentage rounded down to a whole percent for the format, topic and unrecognized criteria only. The adult and `suggestive-negative` criteria publish a **verdict only** (DOC-005.D1). There is no breakdown, confusion matrix or count anywhere public; per-category detail stays on the box console. (DESIGN.md §11, M3 row.) (human, 2026-10-12)

and then (the plan's merged version, PR #104 rounds 2 and 3, added three items and two spec edits; the human accepted all, 2026-10-12):

- **DOC-008.D4 (= CLS-002.D12, D2, D9):** recorded in DESIGN.md §13 as C-22 to C-24. **C-22:** an M3 dry run stops at `classified` (option A). **C-23:** R-CLS-6's fall-through never picks the runner-up. **C-24:** `nsfw.mode: separate` fails fast until specified. (human, 2026-10-12)
- **DOC-008.D5 (= CLS-003.D2's spec change):** R-CLS-8 now names where calibrated values land: `config.yaml` for per-axis defaults, and a seed-data migration after `0003` for overrides and prompt edits, committed only after the human approves the values. (human, 2026-10-12)
- **DOC-008.D6:** the M3 gate row's extra-samples clause is neutral: "rows tagged `calibration-only`", not a description of what the fixtures hold. The privacy auditor flagged the old wording while reviewing PR #104. (human, 2026-10-12)

## DOC-008 — Tasks

- [x] DOC-008.1 — DESIGN.md §5 (`image_vec`) and §11 (published results); CLAUDE.md "Current phase"; `ml.md`; the privacy checklist in `.claude/roles/README.md`
- [x] DOC-008.2 — DESIGN.md §13 C-22 to C-24 (D4), R-CLS-8 (D5) and the M3 gate row's clause (D6)
- [x] DOC-008.3 — Review round 1 (PR #105): CLAUDE.md's no-aggregates rule and README checklist items 1 and 10 carry D3's carve-out, so the three texts agree; the reason clauses after "verdict only" are removed (privacy)

## DOC-008 — Results

- **Status:** DONE.
- **Triage:** small. Spec, rule and brief text; no code.

---

## DOC-009 — Requirement (human-side, the M3 VLM re-plan, 2026-10-18)

- **Objective:** bring DESIGN.md and CLAUDE.md in line with the human's VLM decisions (CLS-004), in a PR from the human's own session (RUN-002.D16).
- **Details (the lead's list of what changes):**
  - **R-CLS-1:** the NSFW branch is a VLM level, `>= nsfw.min_level`, on scale A (CLS-004.D2, D3). Falconsai becomes a cross-check (D5).
  - **R-CLS-2:** scoring is one structured VLM call for format and topic (D1). SigLIP keeps `image_vec` only (D7).
  - **R-CLS-3 and 3a:** `min_score` and `margin` don't apply to VLM answers. `unsorted` is the format enum's "none fits", and no topic is `none`.
  - **§13:** C-5 (sigmoid/cosine scoring) is obsolete, and new lines are added for the VLM classifier, scale A and the single resident model.
  - **The `config.yaml` sketch (§6):** CFG-003's keys.
  - **§5:** `files.nsfw_level` (DB-004), and `nsfw_score`'s new meaning.
  - **§11, M3 row:** format ≥ 85% (D12), with the NSFW criteria judged by level at `min_level`. CLS-001.D5 is amended to match.
  - **§4.3:** the VLM-facing category wording the human set (3.3), stated as generic definitions.
  - **The findings (3.7):** the thinking build ignoring `think: false`, and the one CUDA runner crash under memory pressure.
  - **CLAUDE.md:** the "Current phase" line notes the M3 re-plan.
  - The triage block's `Branch:` line is not part of this: it is DOC-010 (PR #138).
- **Implements:** CLS-004's rule changes.

## DOC-009 — Tasks

- [x] DOC-009.1 — The human's PR with the DESIGN and CLAUDE.md edits above · human-side · acceptance: review only

## DOC-009 — Confirmed reading

- **DOC-009.D1 (= CLS-004.D1–D7):** DESIGN §4.3 is rewritten for the VLM classifier.
  - **R-CLS-1:** scale A and `nsfw.min_level`, with Falconsai as the cross-check.
  - **R-CLS-2:** the classify call, the sanitized-name hint, and the retry-then-`error` rule.
  - **R-CLS-3 and 3a:** the answer is used as given; `unsorted` and `none` are enum entries.
  - **R-CLS-3b:** a topic that repeats its format is dropped.
  - **R-CLS-4:** a nested category is its own enum entry.
  - **R-CLS-8:** the prompts and settings are versioned and approved by the human. No SigLIP thresholds are committed.
  - **The category tables** carry the classify prompt's descriptions, stated positively (what each category is), and say where they live (CLS-004.1). The scale-A definitions and the category descriptions are general policy here. Their full wording, including the human's clarifications from the spike, is in the prompt files, which get their own privacy read (CLS-004.D10). (human, 2026-10-17; the generic phrasing is provisional, taken in the human's session under the human's standing instruction for reversible choices, 2026-10-18)
- **DOC-009.D2:** §5 adds `files.nsfw_level`. `nsfw_score` is the cross-check, `format_scores` and `topic_scores` are SigLIP-era, and `review_reason` gains `nsfw_disagreement`. §3's pipeline line and stage table follow. (human, 2026-10-17)
- **DOC-009.D3 (= CLS-004.D7, the open part):** the §6 sketch **keeps** the SigLIP-era keys (`classify.score`, the per-axis `default_min_score`/`margin`, `nsfw.threshold`), marked as ignored on the VLM path, rather than dropping them. That's the reversible choice: nothing that reads them breaks, and dropping them later is a one-line DESIGN edit plus CFG work. **Provisional:** taken in the human's session under the human's standing instruction for easily reversible choices, 2026-10-18. The human confirms it or reverts it. The sketch also adds `nsfw.min_level: nudity` and `nsfw.cross_check` (values left to the human), and sets `models.vlm_safe` to `qwen3-vl:8b-instruct` (CLS-004.D8).
- **DOC-009.D4 (= CLS-004.D8, D9, RUN-016):** §8 adds R-MOD-1 (one resident model, one `num_ctx`) and R-MOD-1a (use the instruct builds, stated as general rules). The model table and the throughput line follow. (human, 2026-10-17)
- **DOC-009.D5 (= CLS-004.D12):** §11's M3 row moves to format ≥ 85%, with the NSFW criteria judged by level at `nsfw.min_level`. **CLS-001.D5 is amended to match** (the lead notes this in CLS-001's own block). §14 Q-8 follows. (human, 2026-10-17)
- **DOC-009.D6:** §13 marks C-5 and C-6 superseded, and adds **C-25** (the VLM classifier), **C-26** (scale A and `min_level`), **C-27** (one model, one `num_ctx`, the instruct builds) and **C-28** (the 85% format target). CLAUDE.md's "Current phase" names the re-plan. (human, 2026-10-17)

## DOC-009 — Results

- **Status:** DONE.
- **Triage:** medium. Spec and rule text across DESIGN §3, §4.3, §5, §6, §8, §11, §13 and §14, and CLAUDE.md; no code.
- **Privacy:** no counts, file names or per-category figures. The spike appears only as "passed every gate 3 criterion", per TST-008.D1.

---

## DOC-010 — Requirement (human, 2026-10-14)

**Objective:** stop desks writing an absolute worktree path in the triage block's `Branch:` line.

**Details:** the privacy auditor, reviewing PR #120, found host paths in the `Branch:` line of desks' plan comments on four issues, and a fifth was found later. The lead edited the comments to repo-relative paths, but GitHub keeps every earlier version of a comment in its public edit history, so each fix left the host path visible until the human deleted the old revision by hand. The template said `<worktree path>`, which desks filled with the absolute path. The lead suggested the fix as a human-side PR, since `CLAUDE.md` is the human's.

**Constraint:** human-side PR (RUN-002.D16); the index row is the lead's (RUN-002.D13).

## DOC-010 — Confirmed reading

- **DOC-010.D1:** **the triage block's `Branch:` line names the worktree by its repo-relative path** (for example `.agent-office/worktrees/<desk>`), never an absolute one, in `CLAUDE.md` §2.1 and in `.github/pull_request_template.md`. A host path in a comment can't be fully removed by editing it, because the edit history stays public. (human, 2026-10-14; the PR opened 2026-10-18 under the human's standing instruction to take easily reversible steps while away)

## DOC-010 — Tasks

- [x] DOC-010.1 — `CLAUDE.md` §2.1 and `.github/pull_request_template.md`: the `Branch:` line and one sentence on why

## DOC-010 — Results

- **Status:** DONE.
- **Triage:** small. Rule and template text; no code.

---

## DOC-011 — Requirement (human, 2026-10-18)

**Objective:** record the human's answers at the M3 re-plan checkpoint (CLS-004.D11) in the spec, and bring the docs still describing the SigLIP and threshold approach up to date.

**Details:** CLS-004.5's real run did not pass gate 3. The human answered the checkpoint, and a read-only review of the repo found docs that still describe the old approach as current.

**Constraint:** human-side PR (RUN-002.D16); the index row is the lead's (RUN-002.D13). The lead records the answers in `docs/plans/m3.md` and the CLS-004 block, and annotates CLS-001.D5 and D12 as superseded.

## DOC-011 — Confirmed reading

- **DOC-011.D1 (= CLS-004.D12, amended):** **gate 3 requires ≥ 80% format and ≥ 80% topic agreement**, each judged on a single run. Repeated runs of one setup give the same answers. DESIGN §11 (M3 row), C-28 and §14 Q-8 follow, and CLS-001.D5 is amended. (human, 2026-10-18)
- **DOC-011.D2 (= H8, answered as B′):** the human's own prompt wording stays local, in git-ignored `prompts/local/<prompt>.md` files, which **replace** the committed system text when present. The committed prompts stay generic, and the effective prompt version carries a short hash of the local file (DESIGN R-CLS-8). The loader change is a CLS-004 task. (human, 2026-10-18)
- **DOC-011.D3 (= H3):** the Falconsai cross-check values are `nsfw.cross_check.safe_above: 0.90` and `adult_below: 0.10`, shown in the DESIGN §6 sketch. Committing them to `config.yaml` is a CFG task. (human, 2026-10-18)
- **DOC-011.D4:** docs brought in line with the merged state.
  - **CLAUDE.md:** "Current phase", the model-client rule, the CLS row and the `gpu` tier row.
  - **`.claude/roles/ml.md`:** the VLM client, `prompts/local/`, no threshold calibration, and Adult meaning level ≥ `min_level`.
  - **DESIGN:** §6's `no_topic` comment, §11's `calibration-only` wording and §10's layout.
  - **README:** the status line.
  - **`docs/PLAN.md`:** a "historical" banner.

  (the human's session, 2026-10-18, from the repo review the human asked for)

## DOC-011 — Tasks

- [x] DOC-011.1 — DESIGN §6, §10, §11, §13 C-28, §14 Q-8 and R-CLS-8; CLAUDE.md; `.claude/roles/ml.md`; README; `docs/PLAN.md`
- [x] DOC-011.2 — Review round 1: `.claude/roles/qa.md`'s gate lines (80%, single run, DESIGN §11 as the source); R-CLS-8 says the loader appends until the replace mode lands

## DOC-011 — Results

- **Status:** DONE.
- **Triage:** small. Spec, rule and brief text; no code.
- **Privacy:** no counts, file names or per-image remarks. The checkpoint result appears only as "after the repo's checkpoint run".

---

## DOC-012 — Requirement (human, 2026-11-10)

**Objective:** bring DESIGN in line with the human's M3 follow-up decisions of 2026-11-10: categories described to the model at run time, and the cautious `traces` option for the NSFW level.

**Details:** the lead's issues DB-006.1 (#186), CLI-007.1 (#187), CLS-007.1 (#188) and CLS-007.2 (#189) build it; the lead asked the human's session for the spec change. It doesn't block the code.

**Constraint:** human-side PR (RUN-002.D16); the index row is the lead's (RUN-002.D13). The CLS-007, DB-006 and CLI-007 decisions themselves are recorded in the lead's journal blocks.

## DOC-012 — Confirmed reading

- **DOC-012.D1:** DESIGN follows the human's 2026-11-10 decisions as the lead's issues state them. (human, 2026-11-10)
  - **R-CLS-1:** the required `traces` answer and `nsfw.conservative_traces` (safe with traces counts as suggestive, never higher). The branch uses the effective level; the ledger keeps the raw level and `files.nsfw_traces`.
    The Falconsai cross-check compares against the raw level (CLS-007.D5, lead, provisional, 2026-11-10).
  - **R-CLS-2:** the `{format_definitions}` and `{topic_definitions}` slots, the fallback line for a category with no description, and neutralizing.
  - **R-CLS-7:** `add` requires `--description`, `edit --description`, `list` shows it, and the one-line, 200-character rule.
  - **R-CLS-8 and §4.3's closing paragraph:** the human's own category descriptions stay in the local database; the seeded defaults are the generic ones. The stale "until the replace mode lands" sentence now points at CLS-004.D17.
  - **§5:** `categories.description` and `files.nsfw_traces`. **§6:** `nsfw.conservative_traces: true`.

## DOC-012 — Tasks

- [x] DOC-012.1 — DESIGN R-CLS-1, R-CLS-2, R-CLS-7, R-CLS-8, §4.3, §5, §6 and §13 C-29
- [x] DOC-012.2 — Review round 1: the raw level in R-CLS-1's cross-check (CLS-007.D5), the CHECK wording in R-CLS-7, "effective" in §6's `min_level` comment, the C-29 row, and R-CLS-8 states only the SigLIP decision

## DOC-012 — Results

- **Status:** DONE.
- **Self-rating:** 9/10, yes; the CLS-007 decisions are cited as the lead's issues state them, and the lead's next docs PR records them in the CLS-007 block.
- **Triage:** small. Spec text only; no code.
- **Privacy:** generic wording only. No category description of the human's, no prompt text from the local files, and no result figures.

---

## DOC-013 — Requirement (human, 2026-11-10)

**Objective:** two follow-up lines to DOC-012, now that DB-006.1 (#193) and CLS-007.1 (#194) have merged.

**Constraint:** human-side PR (RUN-002.D16); the index row is the lead's (RUN-002.D13).

## DOC-013 — Confirmed reading

- **DOC-013.D1:** DESIGN R-CLS-7 says the database CHECK covers non-blank, the length, ASCII control characters and line breaks, and the CLI also refuses the C1 control characters (DB-006.1's CHECK refuses ASCII controls, not C1). R-CLS-2 names the front-matter key, `extra_slots`, and says the loader refuses any other slot, as CLS-007.1 merged it. (the human's session, 2026-11-10, at the lead's request)

## DOC-013 — Tasks

- [x] DOC-013.1 — DESIGN R-CLS-2 and R-CLS-7
- [x] DOC-013.2 — Review round 1: R-CLS-7 names the CHECK's ASCII controls and the CLI's C1 controls instead of "matches"

## DOC-013 — Results

- **Status:** DONE.
- **Self-rating:** 9/10, yes; round 1 caught an overstatement (C1 controls), now fixed and checked against migration 0006.
- **Triage:** small. Spec text only.
- **Privacy:** generic wording only.

---

## DOC-014 — Requirement (human, 2026-11-10)

**Objective:** `CLAUDE.md`'s "Current phase" describes the project after `m3-approved`.

**Constraint:** human-side PR (RUN-002.D16); the index row is the lead's (RUN-002.D13).

## DOC-014 — Confirmed reading

- **DOC-014.D1:** "Current phase" says M4 is being planned (DESIGN §4.8, §11, through the RUN-001.D5 localhost-only proxy), M1 to M3 are approved, the human's local prompt wording and category descriptions stay on the box (R-CLS-7, R-CLS-8, TST-013), and nothing is assigned before `status: approved`. (the human's session, 2026-11-10)

## DOC-014 — Tasks

- [x] DOC-014.1 — `CLAUDE.md` "Current phase"

## DOC-014 — Results

- **Status:** DONE.
- **Self-rating:** 10/10, yes; one paragraph, checked against `main`.
- **Triage:** small. Rule text only.
- **Privacy:** generic wording only.

---

## DOC-015 — Requirement (human, 2026-11-10)

**Objective:** DESIGN records the M4 G0 deviations from R-API-1, R-API-5 and R-API-6 in §13, with §4.8 edited in the same step (CLAUDE.md), as `docs/plans/m4.md` asks under "Decisions needed from the human".

**Constraint:** human-side PR (RUN-002.D16); the index row is the lead's (RUN-002.D13). R-API-1's own wording is changed in RUN-019.1 (#221).

## DOC-015 — Confirmed reading

- **DOC-015.D1:** §13 gains C-30 (R-API-1, through `ui-proxy`), C-31 (R-API-5: vendored htmx, latest 20 and no retry until M7/M8, the VLM's answers in the review queue, the thumbnail rules) and C-32 (R-API-6: `dry-run` takes the lock). R-API-5 and R-API-6 are edited to match. These follow the human's M4 G0 answers and "confirmed, keep going past G0 with the current answers" (2026-11-10, 23:30 COT). (human, 2026-11-10)

## DOC-015 — Tasks

- [x] DOC-015.1 — DESIGN §4.8 R-API-5 and R-API-6, §13 C-30 to C-32

## DOC-015 — Results

- **Status:** DONE.
- **Self-rating:** 9/10, yes; C-30 cites R-API-1's new wording, which landed with #221.
- **Triage:** small. Spec text only.
- **Privacy:** generic wording only.

---

## DOC-016 — Requirement (human, 2026-11-12)

**Objective:** the M4 UI uses no third-party JavaScript library. The human changed G0 answer 4 from "htmx, vendored" to plain JavaScript written in the repo ("go with option 2", 2026-11-12), after weighing the htmx download, which RUN-007.D1 doesn't allow, against the alternatives.

**Constraint:** human-side PR (RUN-002.D16): DESIGN, `docs/plans/m4.md`'s record of the human's answers, `.claude/roles/api-ui.md` and the RUN-021 journal block. The INDEX row and the `api_journal.md` wording are the lead's (RUN-002.D13). The code change to #241 is the API/UI desk's.

## DOC-016 — Confirmed reading

- **DOC-016.D1:** **the UI is server-rendered fragments plus `classifier/ui/app.js`**, plain JavaScript written in the repo, with no third-party library, no CDN and no build step. `app.js` loads each fragment with `fetch()` and refreshes them on each `/api/events` message. **RUN-021 (vendor htmx) is cancelled**, along with RUN-021.D1, so nothing is downloaded and RUN-007.D1 is unchanged. DESIGN R-API-5 and C-31 follow. (human, 2026-11-12)
- **DOC-016.D2 (what stays the same):**
  - the server-rendered fragments and their routes (`/ui/banner`, `/ui/grid`, `/ui/latest`, `/ui/errors`, `/ui/review`);
  - the D8 thumbnail markup and the single `is_adult` predicate, and the D9 review queue;
  - API-001.D13's CSP (`script-src 'self'`, no inline script; `connect-src 'self'` covers `fetch` and `EventSource`);
  - API-001.D3's event stream;
  - gate 4's criteria (TST-015.D5, D6).

  Only the browser-side loader changes. (the human's session, 2026-11-12)
- **DOC-016.D3 (the follow-up for #241, API/UI):** API-001.4.3 is replaced by a rework.
  - **Removed:** the `/ui/vendor/htmx.min.js` route and `VENDOR_HTMX`; the `<script src="/ui/vendor/htmx.min.js">` tag; every `hx-*` attribute.
  - **Added:** `data-fragment="<route>"` (plus a refresh group) on each section, read by `app.js` on load and on each SSE message.
  - **The "more" rows:** a same-origin `fetch` of the next page, triggered by an `IntersectionObserver` or a click, replacing the row. No `<form>` or `<button>`, so the write-marker tests hold.
  - **Tests:** the page's script list is exactly `["/ui/app.js"]`; no `hx-` remains; the D8/D9 markup is unchanged.

  Gate 4 (#230) needs no change unless it references the vendor route. (the human's session, 2026-11-12)

## DOC-016 — Tasks

- [x] DOC-016.1 — DESIGN R-API-5 and C-31, `docs/plans/m4.md` (answer 4, RUN-021.D1, API-001.D3, the work items and order), `.claude/roles/api-ui.md`, the RUN-021 journal block

## DOC-016 — Results

- **Status:** DONE.
- **Self-rating:** 9/10, yes; the code follow-up (DOC-016.D3) is the lead's to schedule on #241.
- **Triage:** small. Spec and rule text only.
- **Privacy:** generic wording only.

---

## DOC-017 — Requirement (human, 2026-11-14)

**Objective:** no personal handle in the public repo's current files.

**Constraint:** human-side PR (RUN-002.D16); the index row is the lead's (RUN-002.D13).

## DOC-017 — Confirmed reading

- **DOC-017.D1:** the personal handle is removed from DESIGN.md's status line and from `docs/PLAN.md`'s date line. Git history keeps the old text: rewriting public history would need a force-push, which the rules forbid, so that stays as it is unless the human decides otherwise. (human, 2026-11-14)

## DOC-017 — Plan

Remove the handle from the two lines that carry it, and quote it nowhere.

## DOC-017 — Tasks

- [x] DOC-017.1 — DESIGN.md line 3 and `docs/PLAN.md` line 5
- [x] DOC-017.2 — Review round 1: this block no longer quotes the handle

## DOC-017 — Results

- **Status:** DONE.
- **Self-rating:** 9/10, yes; a search of the current files finds the handle nowhere. Round 1 caught that this block first quoted it, which is now fixed.
- **Triage:** small. Two lines.
- **Privacy:** removes a personal handle; nothing added.

---

## DOC-018 — Requirement (human, 2026-11-15)

**Objective:** `CLAUDE.md`'s "Current phase" describes the project after `m4-approved`.

**Constraint:** human-side PR (RUN-002.D16); the index row is the lead's (RUN-002.D13).

## DOC-018 — Confirmed reading

- **DOC-018.D1:** "Current phase" says M5 (Name) is being planned (DESIGN §4.4, §4.6, §11), M1 to M4 are approved, the human's local prompt wording and category descriptions stay on the box (R-CLS-7, R-CLS-8, TST-013), the read-only UI is served through the localhost-only proxy (RUN-019), Q-1 is answered (DOC-019), and nothing is assigned before the human sets `status: approved`, matching the hard rule and the G0 row. (the human's session, 2026-11-15; round 1 dropped a "parts the human names" wording that the hard rule doesn't allow)
- **DOC-018.D2:** the "Before M5" line on `models.vlm_nsfw` now records Q-1's answer; agents still never pick or change a model tag. (round 1)

## DOC-018 — Plan

One paragraph and one bullet in `CLAUDE.md`, human-side; no code.

## DOC-018 — Tasks

- [x] DOC-018.1 — `CLAUDE.md` "Current phase" (`23c0f2e`; round 1 `011f488`)

## DOC-018 — Results

- **Status:** DONE.
- **Self-rating:** 10/10, yes; one paragraph, checked against `main`.
- **Triage:** small. Rule text only.
- **Privacy:** generic wording only.

---

## DOC-019 — Requirement (human, 2026-11-15)

**Objective:** DESIGN.md records the human's answer to Q-1, the adult caption model.

**Constraint:** human-side PR (RUN-002.D16); the index row is the lead's (RUN-002.D13). The config default (`config.yaml`, `classifier/config.py`) is MOD-004's, in M5.

## DOC-019 — Confirmed reading

- **DOC-019.D1:** Q-1 is answered: `models.vlm_nsfw` is the classifier model, `qwen3-vl:8b-instruct`, with its own adult caption prompt (R-CAP-2). The human chose it at M5 planning, after a box-only spike against the earlier candidate. DESIGN.md's §9 config block, §10 model table and §14 Q-1 row say so. (the human, 2026-11-15)

## DOC-019 — Tasks

- [x] DOC-019.1 — DESIGN.md §9, §10, §14 (`b862b1b`)

## DOC-019 — Results

- **Status:** DONE.
- **Self-rating:** 9/10, yes; three spec lines, checked against `main`. The role files' "never pick Q-1" lines stay as they are: no agent picked it.
- **Triage:** small. Spec text only.
- **Privacy:** generic wording only; no spike result is published.

---

## DOC-020 — Requirement (human, 2026-11-15)

**Objective:** record the human's M5 G0 approval, and give M5's name tests a box-only list of the human's real file names.

**Constraint:** human-side PR (RUN-002.D16); the index row and m5.md's answers section are the lead's (RUN-002.D13).

## DOC-020 — Confirmed reading

- **DOC-020.D1:** `docs/plans/m5.md` is `status: approved`. The human's words (2026-11-15): "proceed with all recommended decisions", which also confirms the lead's provisional defaults (NAME-001.D1–D3, NAME-002.D1/D2, CAP-001.D1–D4, CLI-010.D1, API-002.D1, TST-016.D1). (the human)
- **DOC-020.D2:** the human asked for their real file names, extension included, to be added to the names M5 tests. They live in `fixtures/names_local.txt` (one name per line, git-ignored, box only, read from the file names alone with no file opened); `fixtures/names_local.example.txt` holds synthetic placeholders. Like `fixtures/labels.csv`, the real list is never committed, printed or described in public, counts included. How the tests and gate 5 use it is TST-016's, and a box-only part publishes a verdict only. (the human, 2026-11-15)
- **DOC-020.D3:** the repo-local commit identity stays as it is, since the program is for the human's own use for now. (the human, 2026-11-15)

## DOC-020 — Plan

The status line in `docs/plans/m5.md`, one `.gitignore` line, and the example file. No code.

## DOC-020 — Tasks

- [x] DOC-020.1 — m5.md `status: approved`, the local name list's ignore line and example

## DOC-020 — Results

- **Status:** DONE.
- **Self-rating:** 9/10, yes; checked with `git check-ignore` that the real list is ignored and the example isn't.
- **Triage:** small. Plan status and ignore rules only.
- **Privacy:** no real name is committed; the example is synthetic.

---

## DOC-021 — Requirement (human, 2026-11-15)

**Objective:** two follow-ups to Q-1's answer (DOC-019): the Makefile's `OLLAMA_MODELS` comment and R-PIPE-1's batching sentence.

**Constraint:** human-side PR (RUN-002.D16); the index row is the lead's (RUN-002.D13).

## DOC-021 — Confirmed reading

- **DOC-021.D1:** the `OLLAMA_MODELS` comment no longer says the adult VLM waits for Q-1: the adult captions use the instruct build, so the model list is unchanged. R-PIPE-1 says the safe and adult caption batches run on the same model with different prompts, so nothing reloads between them. Gate 5 needs no Makefile rule of its own: the generic `gate-%` rule covers `scripts/gate_5.py` (TST-016's interface on #263). (the human's session, 2026-11-15)

## DOC-021 — Plan

One Makefile comment and one DESIGN.md sentence. No code.

## DOC-021 — Tasks

- [x] DOC-021.1 — the `OLLAMA_MODELS` comment and R-PIPE-1's wording

## DOC-021 — Results

- **Status:** DONE.
- **Self-rating:** 9/10, yes; checked against `main` and #263's interface.
- **Triage:** small. A comment and spec text.
- **Privacy:** generic wording only.

---

## DOC-022 — Requirement (human, 2026-12-02)

**Objective:** `CLAUDE.md`'s "Current phase" describes M5 being built, not planned.

**Constraint:** human-side PR (RUN-002.D16), written by the human's session; the index row is the lead's (RUN-002.D13). The guard's block on `CLAUDE.md` edits applies to the lead's and the workers' desks, not to the human's session, so this edit is the intended exception, not a workaround (RUN-002.D8).

## DOC-022 — Confirmed reading

- **DOC-022.D1:** "Current phase" says M5 (Name) is being built, its plan `docs/plans/m5.md` was approved by the human at G0 (`status: approved`, DOC-020), and the lead assigns its issues to desks, one issue per desk, and runs G1 when every M5 issue is closed. The "once written" and "nothing is assigned before `status: approved`" wording is dropped, because both are now past; the hard rule and the G0 row that require approval stay as written. The rest of the paragraph is unchanged. (the human's session, 2026-12-02)

## DOC-022 — Plan

One paragraph in `CLAUDE.md`, human-side; no code.

## DOC-022 — Tasks

- [x] DOC-022.1 — `CLAUDE.md` "Current phase" · the human's session · acceptance: `tests/unit/test_role_guard.py` (the rule text itself is checked by the lead's review)

## DOC-022 — Results

- **Status:** done (merged in PR #278, after the lead's review).
- **Self-rating:** 9/10, yes; one paragraph, checked against `main` (`14e9cd2`) and `docs/plans/m5.md`.
- **Triage:** small. Rule text only.
- **Privacy:** generic wording only.

---

## DOC-023 — Requirement (human, 2026-12-03)

**Objective:** Record the human's NAME-003 decision in DESIGN.md: a collision suffix the name node generates is re-checked by the deterministic rules only (#295, option a).

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1); the index row is the lead's (RUN-002.D13).

## DOC-023 — Confirmed reading

- **DOC-023.D1:** **R-SAN-7 and R-NAME-5 gain one exception (NAME-003.D3, the human's option a).** After the name node appends a collision suffix it generated itself (R-NAME-6), the final name is re-checked with the `literal` and `regex` rules only, not the `entity` model. Every character that comes from the file, a caption or a tag still goes through every rule, the entity model included, when the name is rendered, so nothing derived from the file is checked less. Why: the live entity model turns a numeric suffix after label words into one more label, so from the fifth row of a same-name group a full re-check never settles and the row ends `name_unstable` (diagnosed on #295 with made-up strings only). No other rule, criterion or threshold changes. (human, 2026-12-03: "go with (a) for NAME-003")
- **DOC-023.D2:** the human's SAN-005 decision (#296, option i: raise `num_predict` in the entity prompt, the value measured by the ML desk) needs no DESIGN.md change. It's recorded on #296 for the lead. (human, 2026-12-03: "(i) for SAN-005")

## DOC-023 — Plan

Two sentences in DESIGN.md, human-side; no code. NAME-003.1 builds the change once this merges.

## DOC-023 — Tasks

- [x] DOC-023.1 — DESIGN.md R-SAN-7 and R-NAME-5 · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py` (the spec text itself is checked by the lead's review)

## DOC-023 — Results

- **Status:** done (merged in PR #301, after the lead's review). The lead recorded the DOC-023 row, Next free and NAME-003.D3 = option (a).
- **Privacy:** generic wording only; no names, captions or counts from the human's images.

---

## DOC-024 — Requirement (human, 2026-12-12)

**Objective:** Record the human's NAME-005 decision in DESIGN.md: a rendered `{seq}` number, which the name node generates, is kept out of the entity model and checked by the deterministic rules only, like a collision suffix (#319, option A).

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1); the index row is the lead's (RUN-002.D13).

## DOC-024 — Confirmed reading

- **DOC-024.D1:** **R-SAN-7 and R-NAME-5 widen DOC-023.D1's exception from the collision suffix to every number the name node generates: a template's `{seq}` and a collision suffix (NAME-005.D2, the human's option A).** Everything else in the name, all of it derived from the file, a caption or a tag, still goes through every rule, the entity model included. The generated numbers are put in place afterwards, and the final name is re-checked with the `literal` and `regex` rules only. Why: the entity model reads a `{seq}` number after label words as one more entity, the replacement drops the digits, and the name is kept with no number (diagnosed on #319 with synthetic rows and the scripted text model only). How the name node keeps the numbers out (a trailing `{seq}`, or one placed elsewhere in a user template) is NAME-005.1's to build and test. No other rule, criterion or threshold changes. (human, 2026-12-12: "go with A")

## DOC-024 — Plan

Two sentences in DESIGN.md, human-side; no code. NAME-005.1 builds the change once this merges.

## DOC-024 — Tasks

- [x] DOC-024.1 — DESIGN.md R-SAN-7 and R-NAME-5 · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py` (the spec text itself is checked by the lead's review)

## DOC-024 — Results

- **Status:** done (merged in PR #326). The lead did the follow-ups in PR #328: the DOC-024 row, Next free and NAME-005.D2 = option A.
- **Privacy:** generic wording only; no names, captions or counts from the human's images.
- **Lead, at merge (PR #326, 2026-12-12):** Reviewer / Privacy auditor: APPROVE (full `reviewer`) / PASS at `520687f`. Merged. The lead recorded the DOC-024 row, Next free and NAME-005.D2 = option A in PR #328. NAME-005.1 (#319) builds it. DOC-024 is done.

---

## DOC-025 — Requirement (human, 2026-12-12)

**Objective:** Record the human's SAN-007 decision in DESIGN.md: an `entity` rule may carry a local entity keep list of words and phrases that are never redacted (SAN-007.D3, option 1, the local allow-list).

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1); the index row is the lead's (RUN-002.D13). The list's real entries stay in the git-ignored `sanitize.yaml` and never reach the repo.

## DOC-025 — Confirmed reading

- **DOC-025.D1: a new R-SAN-9.** An entity span whose whole text matches an entry of the entity keep list is dropped before replacement. Why: on the current text model, prompt wording that stops the entity rule from flagging words the human wants kept also costs recall on real names (SAN-007.1, #316, synthetic strings only). A deterministic, local list leaves recall on everything else unchanged. (human, 2026-12-12: "Local allow-list")
- **DOC-025.D2: what the list can and can't do.** It only drops `entity` matches, with either backend (`local` or `claude`), and the R-SAN-7 re-check applies the same list. The `literal` and `regex` rules run first over every word (R-SAN-4), so an entry never lets a literal or regex value through. It can fail open by design: a real name on the list passes unredacted, and the human owns the list. Its entries are rule values: never logged, committed or sent anywhere (R-SAN-6, R-CFG-1).
- **DOC-025.D3: left to the build (SAN-008, Pipeline).** The match details are a provisional default for the lead to propose: a whole-span match after the same casefold and whitespace collapse the names use; whether a span made only of entries counts; and where the key sits in `sanitize.yaml` (on the `entity` rule, named `keep`, distinct from the EXIF keep list). `sanitize.example.yaml` gains the key with placeholders in that task, since the example belongs to the sanitize system.
- No gate criterion, threshold or model tag changes. Gate 2 and gate 5 seed synthetic values, which the human's list doesn't contain.

## DOC-025 — Plan

One new rule and one clause in DESIGN.md, human-side; no code. The lead allocates the build task once this merges.

## DOC-025 — Tasks

- [x] DOC-025.1 — DESIGN.md R-SAN-9 and the public-repo split line · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py` (the spec text itself is checked by the lead's review)

## DOC-025 — Results

- **Status:** done (merged in PR #327). The lead did the follow-ups in PR #332: the DOC-025 row, Next free DOC-026, SAN-007.D3 = option 1, and the build task SAN-008 (#330).
- **Privacy:** generic wording only; no names, captions, titles or counts from the human's images.
- **Lead, at merge (PR #327, 2026-12-12):** Reviewer / Privacy auditor: APPROVE (full `reviewer`, after a re-review) / PASS at `36b08b2` (after a FAIL at `92d3ae7` on two wording points, fixed). Merged. The lead recorded the DOC-025 row, Next free DOC-026 and SAN-007.D3 = option 1, and allocated SAN-008 (#330), in PR #332. DOC-025 is done.

## DOC-026 — Requirement (human, 2026-12-14)

**Objective:** Record the human's new naming rules in DESIGN.md after the human's review of M5's names: (1) a generic word at most once per name; (2) no number unless the name is already taken, the first file bare and the next ones from `_002`; (3) a final check by a second model that can search the web for the character or element in the image, never for adult files (until it can run locally) or files flagged with personal data; (4) people and human-looking characters named by physical traits, not generic words.

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1); the index row and the build tasks are the lead's (RUN-002.D13). No pixels leave the box (P-3). No gate criterion, threshold or model tag changes.

## DOC-026 — Confirmed reading

- **DOC-026.D1: generic words once (R-NAME-9).** *(Amended by DOC-027.D2: placeholder words are now dropped entirely.)* Generic words are the placeholder words the sanitize rules write, read from the loaded rules, plus the human's `naming.generic_words` (empty by default). Later repeats are dropped after the R-NAME-5 re-check; whole `_`-separated words only. (human, 2026-12-14: "use your recommendations")
- **DOC-026.D2: no number unless taken (R-NAME-1, R-NAME-6).** `descriptive`, `reference` and `dated` lose their `{seq}`; `category-seq` keeps it, since the number is its point, and so does any user template that writes `{seq}`. A collision gives the first file the bare name and the next ones `_002`, `_003`, … This supersedes NAME-005's always-kept number for those three built-ins; R-SAN-7's exception for generated numbers is unchanged. (human, 2026-12-14: "use your recommendations")
- **DOC-026.D3: the final check (R-NAME-10 to R-NAME-13, M6).** It replaces the earlier idea of appending part of the original name to a generic name. A model the human chooses (Claude first, else the local VLM, D8) reviews each proposed name, may search the web with a text query through the web branch's backends, and may rename; the new name goes through the whole naming path again. It belongs with M6, because it reuses the web branch, the judge and the reference write-back. (human, 2026-12-14)
- **DOC-026.D4: physical traits (R-CAP-4).** Both caption prompts build the subject of a person or human-looking character from visible traits; a recognized name may go in the caption and tags but never stands alone as the subject. The human's wording goes in `prompts/local/`; the change ships with an `eval/` run and the `gpu` tier. (human, 2026-12-14: "keep your recommendation")
- **DOC-026.D5: adult files skip the check (R-NAME-11).** `final_check.nsfw: skip` is the only value built; `local_only` is reserved and fails fast until a milestone specifies it, likely with the M8 UI. (human, 2026-12-14)
- **DOC-026.D6: what counts as personal data (R-NAME-11, Q-10).** *(The separate call is folded into M5's privacy check by DOC-027.D5.)* Skipped: `has_sensitive_text`, any `literal`/`regex` redaction in the file's name or path, and a new conservative VLM flag from a dedicated call with its own prompt, like the NSFW-level call, so the gate-3-measured classify and NSFW prompts don't change (stored in `files.personal_data`): true when the picture shows anything that could be personal data, when unsure true, like the NSFW `traces` floor. Real people (topic `people`) are skipped too. An `entity` hit alone doesn't skip a file. (human, 2026-12-14: "use the provisional info, ... anything that could be considered should be flagged, similar to the nsfw work")
- **DOC-026.D7: confirmed names and the entity rule (R-SAN-7, Q-11).** A confirmed `references` name of kind `character`, `franchise` or `artwork` is kept out of the `entity` model in the rendered name; the deterministic rules still check it; `person-public` never gets the exception. (human, 2026-12-14: "use your recommendation")
- **DOC-026.D8: the final-check model (R-NAME-12, Q-9).** `final_check.backends: [claude, local]`, first available wins: Claude through the Anthropic API, text only, when the egress override is up and the `.env` holds a key, with the model id set by the human; else the VLM already used (`models.vlm_safe`). Read as the Anthropic API from the app's model client, not the Claude Code CLI. (human, 2026-12-14: "claude code or the same VLM used previously in that order of availability")
- **DOC-026.D9: the API key, the live tests and the $100 cap (R-NAME-12, CLAUDE.md §3).** The human set `ANTHROPIC_API_KEY` in the main checkout's `.env` (2026-12-14) for the M6 build and its tests. Live calls get their own opt-in `remote` tier (synthetic strings only, never at pre-push). The app caps its own Claude spend at `final_check.max_spend_usd: 100`, tracked per call in `api_usage` from token counts and the human's price setting; with no price set, Claude counts as unavailable. The `remote` tier runs on a throwaway `db-test`, so it isn't counted in `api_usage`; it has its own per-run cap, `final_check.test_max_spend_usd` (default 1), and gets the key only for `make test-remote`. The Console's account spend limit is the human's own backstop. (human, 2026-12-14: "add if possible a limit of $100 for the api calls")
- Reverse image search stays out of scope (§1, R-RAG-5): the search is text only.

## DOC-026 — Plan

Rule text in DESIGN.md (§3, §4.4, §4.6, §5, §6, §11, §13 C-33, §14 Q-9 to Q-11, answered), human-side; no code. Once it merges, the lead allocates the build tasks: M5 for D1, D2 and D4 (Pipeline: naming and the template migration; ML: the caption prompts), then a fresh readability check before `m5-approved`; M6 G0 for D3 and D5 to D9.

## DOC-026 — Tasks

- [x] DOC-026.1 — DESIGN.md naming, caption and final-check rules (05c901b)
- [x] DOC-026.2 — the human's answers to Q-9, Q-10, Q-11 in DESIGN.md; the API key, the `remote` tier (CLAUDE.md §3) and the $100 cap (D9) · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py` (the spec text itself is checked by the lead's review)

## DOC-026 — Results

- **Status:** done (merged in PR #337).
- **Privacy:** generic wording only; no names, captions or counts from the human's images.
- **Lead, at merge (PR #337, 2026-12-14):** Reviewer / Privacy auditor: APPROVE (full `reviewer`, a re-review of `3087afe..1461316`) / PASS at `1461316`, after REQUEST CHANGES (two major, six minor) and a privacy FAIL (a name-like example; free model text in `check_log`) at `3087afe`, all fixed in DOC-026.3 and DOC-026.4. Two minor spec points and one advisory are carried to M6 G0 in `docs/plans/m5.md`. Merged at `2cdcfd7`. The lead recorded the DOC-026 row and Next free DOC-027, and allocated NAME-006 (#338, #339), NAME-007 (#340) and CAP-004 (#341), unassigned until the human confirms them. DOC-026 is done.

## DOC-027 — Requirement (human, 2026-12-15)

**Objective:** Record the human's naming rules after the third readability review of M5's names failed. Names were left as a single placeholder word (`person`, `org`, `location`): over-redaction. The human asked for:
1. a name that describes something in the picture beyond the obvious: its colour palette, the clothing or the environment;
2. the original file name used as a reference;
3. for the privacy side, a check for real human faces and whether they are clear enough to identify, so that fictional characters can be told apart from real people.

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1); the index row and the build tasks are the lead's (RUN-002.D13). No pixels leave the box (P-3). No gate criterion, threshold or model tag changes. Nothing that leaves the box gets the new exception.

## DOC-027 — Confirmed reading

- **DOC-027.D1: the third readability check failed (human, 2026-12-15).** The dry run of `37caf08` (all four DOC-026 build tasks merged, gate 5 PASS) failed the human's spot-check. The lead records the verdict in `docs/plans/m5.md`.
- **DOC-027.D2: placeholders never carry a name (R-NAME-9, amending DOC-026.D1).** The sanitize rules' placeholder words are dropped from a name entirely, not kept once. The human's `naming.generic_words` still appear at most once. Cause: the caption model names what it recognizes, the `entity` rule replaces those names with placeholders in every caption field, and the once-only rule then left a name of one placeholder word. (human, 2026-12-15: "yes")
- **DOC-027.D3: at least 3 informative words (R-CAP-5, R-NAME-14).**
  - Both caption prompts return the visual fields `colors`, `clothing` (or the main object) and `setting`, never names (new `caption_*_v3` prompts, with an `eval/` run and the `gpu` tier).
  - A name with fewer than 3 informative words is filled from those fields, then from the first 15 characters of `original_sanitized`'s stem, cut at a whole word (a first word longer than 15 is cut at 15). An informative word has at least 2 letters and isn't a placeholder, a generic word, a camera-style word (`naming.camera_words`) or mostly digits. It passes the same re-check, and a name still too thin is flagged `needs_review` (`thin_name`).
  - Not for `category-seq`, `keep-original` or `hash`.
  - This brings the human's 2026-12-14 original-name rule back into M5 as a fixed fallback. DOC-026.D3 had left it to the M6 final check.
  - (human, 2026-12-15: "yes"; the 3-word floor, the order and the review flag are Claude's recommendation, which the human approved)
- **DOC-027.D4: fictional names on files the privacy check clears (R-SAN-7, R-SAN-10, R-NAME-1, R-NAME-7).**
  - The caption model puts a recognized fictional character, franchise or artwork name in a new `reference` field, never in `subject` or `detail`.
  - On a cleared file, `{reference}` is kept out of the `entity` model in the rendered name (the deterministic rules still apply), and `descriptive` becomes `{reference}_{subject}_{detail|max=40}`. An empty reference renders nothing, so the migration only changes the built-in row.
  - From M6, a confirmed `references` row wins over it.
  - A file that isn't cleared keeps today's rules.
  - `naming.fictional_names: false` turns it off.
  - (human, 2026-12-15: "consider for the privacy check, if the image contains real human faces and if the face is clear enough to identify")
- **DOC-027.D5: the privacy check (R-SAN-10, R-NAME-11, P-2).**
  - **The call:** one dedicated local VLM call in the classify node (`prompts/privacy_v1.md`, temperature 0), separate from the classify and NSFW prompts so gate 3 isn't affected. It answers `real_face` (`none | real | identifiable`; unsure or failed → `identifiable`; a cosplay photo is a real face) and `personal_data`. This folds DOC-026.D6's planned separate M6 personal-data call into it.
  - **Cleared** means: `real_face = none`, `personal_data = false`, topic not `people`, no sensitive text, and no `literal`/`regex` redaction in the name or path.
  - **The original name:** for a cleared file, the caption node builds the original stem with only the deterministic rules applied, **in memory**, and gives it to the **local** caption model in place of `original_sanitized`. It is never stored, logged, shown or part of a name. This amends P-2 and the matching CLAUDE.md hard rule. (human, 2026-12-15: "Don't store it")
  - **The call** receives the image only, runs after the topic is decided, records its prompt version (`files.privacy_prompt_version`), and is rerun by `reclassify`. Photorealistic faces, renders and AI images included, count as real; a masked real person is `real`.
  - On a file that isn't cleared, the caption's `reference` is discarded before storage.
  - **Fail-open risk:** the one path is `reference`: a real name the caption model wrongly puts there on a cleared file would pass into the local name, like the entity keep list (R-SAN-9). That is why the face answer errs towards `identifiable`.
  - **The risk is accepted (human, 2026-12-15: "Accept the risk").** A drawing whose original name holds a real person's name that no `literal` rule lists can put that name in the local output name and UI through `reference`. It never leaves the box, and adding the name to a `literal` rule blocks it. The lead offered two alternatives: running the entity check on `reference`, which would also tag character names as people, and dropping the file-name hint. The human kept the hint.
  - (the human's face-check idea; the call's shape and the clearing conditions were Claude's recommendation, now confirmed by the human's acceptance of the risk)
- **DOC-027.D6: Q-12 is open.** Does a real face that isn't identifiable block fictional names? Provisional: yes, in the spirit of Q-10's "anything that could be considered should be flagged".
- **DOC-027.D7: the original-name fill gets the full check (R-NAME-14).** The fill always uses `original_sanitized` and passes the full `entity` re-check, with no exception; only the caption's `reference` keeps one. (human, 2026-12-15: "Fill gets full check")
- **DOC-027.D8: exempt words never leave the box (R-NAME-11, R-NAME-12).** The M6 final check withholds a cleared file's `reference` words from the web query and from every `claude` call, which see only fully checked text. (human, 2026-12-15: "Withhold those words")
- **What doesn't change:** the M6 final check still runs on top (R-NAME-10); it now counts as "too generic" any name that R-NAME-14 had to fill. Gate criteria, thresholds and model tags are unchanged.

## DOC-027 — Plan

Rule text in DESIGN.md (P-2, §3, §4.2 R-SAN-7 and R-SAN-10, §4.4 R-CAP-1, R-CAP-2, R-CAP-4 and R-CAP-5, §4.6 R-NAME-1, R-NAME-2, R-NAME-5, R-NAME-7, R-NAME-9, R-NAME-10, R-NAME-11 and R-NAME-14, §5, §6, §11, §13 C-34, §14 Q-12), human-side; no code.

Once it merges, the lead allocates the M5 build tasks:
- **ML:** the privacy prompt and call, and the v3 caption prompts with the visual and reference fields, each with an `eval/` run on synthetic and labelled fixtures and the `gpu` tier.
- **Pipeline:** the ledger columns and the migration for `descriptive`; the placeholder drop, the fill and the entity exception in naming; the in-memory original-name hint in the caption node.

Then a fresh readability check before `m5-approved`.

## DOC-027 — Tasks

- [x] DOC-027.1 — DESIGN.md rules for placeholders, thin names, visual fields, the privacy check and fictional names (dc6fc2e) · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py` (the spec text itself is checked by the lead's review)
- [x] DOC-027.2 — the review fixes (7a6596b): the original name held in memory only, the fill's full check, exempt words withheld off the box, `thin_name`, the minor points, generic public wording, and the CLAUDE.md hard rule (D5, D7, D8)
- [x] DOC-027.3 — the last privacy wording (R-SAN-10, C-34) and the human's acceptance of the `reference` fail-open risk (D5)

## DOC-027 — Results

- **Status:** in review.
- **Privacy:** generic wording and synthetic examples only; no names, captions or counts from the human's images.

## DOC-028 — Requirement (human, 2026-12-15)

**Objective:** Record who made each image and where it comes from. The sorter finds this by itself from every clue it can, and the human controls the result.
1. An artist's original character often has no name or references, so the author or the source is the useful label.
2. The sorter should find it on its own, from the file name or any sign in the picture, with a web search to confirm, so it stays independent and quick to understand.
3. The face check keeps its own job, deciding whether a character's or person's name may be used. Attribution is separate, and it gets naming conditions: a template that adds the author or source for certain images.
4. The local VLM gets a visual test of reading clues: a title, a name, a signature, anything that helps.
5. An option to send the image to an external AI is recorded as a future milestone only. Everything stays local for now.

**Constraint:**
- This is a human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1). The index row and the build tasks are the lead's (RUN-002.D13).
- No pixels leave the box (P-3).
- Real handles and names live only in the git-ignored `sanitize.yaml` and the local database, never in the repo.
- No gate criterion, threshold or model tag changes.

## DOC-028 — Confirmed reading

- **DOC-028.D1: the record (R-NAME-15, M5).** *(Amended: M6 instead of M5, D9.)* A new `attribute` node writes one local `attributions` row per file. It holds the author, the source, the source ID, a title, the evidence kinds, a confidence, and from M6 the author reference. It is never logged or committed. The API and UI may show it. (human, 2026-12-15: "consider adding the artist's name, source or author more specifically to any picture")
- **DOC-028.D2: clues from the file (R-NAME-16, M5).** *(Amended: M6, and read by the `attribute` node itself, D9.)* Configurable file-name patterns with named groups, generic in the repo, the human's own in a git-ignored file. Also the original's creator metadata (EXIF, XMP, IPTC), read before stripping. Both are held in memory for the `attribute` node only. (human: "either through the file name, or any sign of information")
- **DOC-028.D3: the clue pass (R-NAME-17, M5).** *(Amended: M6, D9.)* A dedicated local VLM call (`prompts/clues_v1.md`, image only). It returns a title, a signature, handles, sites and logos, each empty when nothing is legible, and never guesses from style. It is evaluated visually on synthetic pictures with drawn clues and on decoys, for recall and for invented clues. Its raw text is never stored or named (R-SAN-5). (human: "add a visual test for the local VLM to read the image for any clue")
- **DOC-028.D4: the privacy split (R-NAME-18).** *(Amended: no `entity` exemption on cleared files, D9.)*
  - **Cleared files:** any evidence counts, and the author and source get the `entity` exemption in the name.
  - **Real-face or otherwise uncleared files:** only strong evidence counts, which means the human's `known` or `allow` lists or a strong file-name pattern. Metadata authors count only when listed, and nothing is looked up outside the box.
  - **`personal_data` or `people`:** only the lists count.
  - The `block` list always wins.
  - A low-confidence author is recorded but not named, unless a rule asks for it.
  - (human: "the face check is to find the character or person in the image ... however, there should also be a way to ... add the author's or source name")
- **DOC-028.D5: lookup and lists (R-NAME-19).** *(Amended: narrower lookup text, D9; Q-13 answered.)*
  - **Lookup (M6):** the local `author` and `source` references are checked first, then a web search with the handle or ID text alone. The judge confirms, and the result is written back.
  - **Where it may go:** `attribution.web_lookup: searxng` is the default (human: "allow via searxng"). `any` also allows `brave` and `claude` through egress (human: "add the option to allow handles to be sent to the outside"). `off` keeps everything on the box.
  - **The lists:** `block`, `allow` and `known` live in the git-ignored `sanitize.yaml` (human: "black/whitelist certain ones specifically by the user's needs"; "add known tags").
  - **Review:** every author and source found is listed for review (human: "a control for the artist but that has to be retrieved first").
  - This is the one exception to DOC-027.D8.
  - Q-13, whether adult files' handles may be looked up, is open. Provisional: not looked up.
- **DOC-028.D6: naming by condition (R-NAME-20, R-NAME-1).** *(Amended: Q-14 answered, D12.)* `naming.rules` is an ordered list of `{when, template}` entries, and the first match wins. A condition can test the author or source and its confidence, a known author, the topic, format and branch, or clearing. New tokens: `{author}`, `{source}`, `{source_id}`, `{title}`, also usable in folder layouts. `descriptive` becomes `{reference|or={author}}_{subject}_{detail|max=40}`. Q-14, whether to carry both names, was open here, with the character only as the provisional default. *(Superseded by D12: the names carry both, and R-NAME-1 holds the current template.)* (human: "a template for renaming certain images or files")
- **DOC-028.D7: writing the record into copies (R-NAME-21, R-SAN-8, M7).** `attribution.write_metadata: false` by default. When it's on, the copy gets XMP `dc:creator` and `dc:source`.
- **DOC-028.D8: external AI vision is parked (R-NAME-21, P-3, Q-15).** *(Amended: the switch is now `external.send_images`, D13.)* It is a future, unscheduled milestone. `attribution.external_vision` accepts only `off`. Building it takes the human's rule change to P-3 and CLAUDE.md first. (human: "allow for an option to pass the image to an external AI ... for now just keep that option as a milestone and keep everything local")
- **What doesn't change:** the face check and its clearing conditions; the accepted `reference` fail-open risk (DOC-027.D5), which doesn't extend to an author: one that isn't on the human's lists passes the `entity` rule, on a cleared file too (D9); and everything else that leaves the box still passes the full `entity` rule.

- **The 2026-12-22 round** answers #363's review and changes D1 to D6 as follows. Where they differ, D9 to D15 win.
- **DOC-028.D9: the review decisions** (human, 2026-12-22: "keep the other recommendations").
  - **Storing (A):** CLAUDE.md gets a narrow exception for the local `attributions` table.
  - **Names (B):** an author or source that isn't on the `known` or `allow` list passes the full `entity` rule. This replaces D4's exemption on cleared files, so the accepted `reference` risk (DOC-027.D5) does not extend to authors.
  - **Lookups (C):** only a handle-shaped word, or a site plus an ID, after every rule. DOC-027.D8's withholding covers author and source words everywhere else.
  - **Signatures (D):** the next privacy prompt stops counting signatures, watermarks, site marks and artist handles on an artwork as personal data. It also stops counting a face, which `real_face` covers; otherwise D10 would have no effect.
  - **Precedence (E):** `block`, then `off`, then `allow` and `known`. Matching ignores case, accents and a leading `@`, and includes aliases.
  - **Milestone (F):** all of attribution is M6. M5's approved scope is unchanged, migration `0012` stays as merged, and gate 5 seeds no author paths. A later migration adds `{author}` to `descriptive`.
  - **Q-13:** adult files aren't looked up yet; the setting is reserved. **CAP-005.D9** is confirmed: each visual field may be empty.
- **DOC-028.D10: real faces and the people-privacy setting (Q-12, R-SAN-10, R-SAN-11).**
  - A real face that isn't recognizable has no effect on a name. (human, 2026-12-22: "a real face doesnt do anything")
  - With `people.privacy: on`, the default, a recognizable face is never identified. Claude's reading of "ignored completely": the person isn't identified, and the file stays uncleared as today, so a caption model's guess can't become a name.
  - `off` is reserved. It would allow naming from people the human added and from names already written in the file. (human: "the AI can search for who that person is or check local info about an person added to the application")
  - Claude's limit on that: a search uses written text only, never the face, because pixels don't leave the box (P-3). How a local match works is Q-16.
  - It covers real human faces only. Drawn and stylized faces keep their own setting, `naming.fictional_names`. (human, 2026-12-22: "it only applies to real human faces")
- **DOC-028.D11: choices are settings (R-CFG-2).** Sorting, moving and renaming behavior gets a named setting with a safe default, shown in the dashboard from M8. The hard rules are not settings. (human: "consider keeping it as an option, so the user can choose how they want to sort, move and rename their files")
- **DOC-028.D12: character and author both, by default (Q-14, R-NAME-1, R-NAME-20).** `attribution.names` can make the author a fallback or turn it off. (human: "Character and author")
- **DOC-028.D13: one switch for sending images off the box (R-NAME-21, Q-15).** `external.send_images` replaces D8's `attribution.external_vision` and covers every use, not only attribution. It stays disabled and unbuilt; the lead proposes where and when it goes. The hard rule against sending pixels is unchanged until the human changes it with that milestone. (human, 2026-12-22: "consider adding a new option to send images off the PC, for now keep it disabled")
- **DOC-028.D14: a real face hides the raw file name (R-SAN-10).** D10 lets a file with an unrecognizable real face be cleared, which would have opened DOC-027.D5's accepted `reference` risk to photos of real people. So such a file never gets the in-memory original-name hint; the caption model sees `original_sanitized` only. What remains is a name the model reads in or recognizes from the picture. (human, 2026-12-22: "hide the file name, but consider the meta data that could be sent alongside the picture")
  - The metadata half is a planning input for `external.send_images` (Q-15): which checked descriptive fields could go with an image. It is disabled and unbuilt.
- **DOC-028.D15: `allow` follows `web_lookup` (R-NAME-19).** An allow-listed handle or ID never goes to a backend the setting excludes. (human, 2026-12-22: "Follow the setting (Recommended)")

## DOC-028 — Plan

The rule text goes in DESIGN.md: §1, §3, R-SAN-5, R-SAN-8, R-SAN-10, R-SAN-11, R-NAME-1, R-NAME-2, R-NAME-5, R-NAME-11, R-NAME-15 to R-NAME-21, R-CFG-2, §5, §6, §11, C-35, and Q-12 to Q-16; and in CLAUDE.md's hard rules (D9). It is a human-side change, with no code.

The lead plans the build tasks at each milestone's G0:
- **M6:**
  - the `attributions` table and the `attribute` node, with the file-name patterns and metadata clues; `naming.rules`, the new tokens and the `descriptive` migration; the relaxed clearing and the `people.privacy` setting (Pipeline);
  - the clue-pass prompt with its visual eval, and `privacy_v2` with its eval (ML);
  - the lookup, the `author` and `source` references, the lists and the `refs` commands;
  - author and metadata values in the sanitized-name test's synthetic draw, and the local patterns file in `.gitignore` before it can exist;
  - the committed generic `filename_patterns` list, each pattern tested on synthetic names.
- **M7:** writing the record into copies.
- **M8:** the settings page and the author review.
- **Unscheduled:** `external.send_images` (D13). The lead proposes its milestone and limits at M6 G0.

## DOC-028 — Tasks

- [x] DOC-028.1 — DESIGN.md artist rules, first draft (4b9a3ef) · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py` (the spec text itself is checked by the lead's review)
- [x] DOC-028.2 — attribution rewrite: author and source, the record, file-name and metadata clues, the clue pass and its visual eval, the privacy split, the lookup and lists, naming by condition, the M7 and future options (739bc13)
- [x] DOC-028.3 — the human's decisions on #363's review, and the answers to Q-12 to Q-14: D9 to D12 (9ba7b4f)
- [x] DOC-028.4 — people privacy for real faces only, and one disabled switch for sending images (D10, D13) (8b04199)
- [x] DOC-028.5 — the privacy re-audit: no original-name hint with a real face (D14), `allow` follows `web_lookup` (D15), M6 markers, D1 to D8 annotated

## DOC-028 — Results

- **Status:** in review.
- **Privacy:** generic wording and synthetic examples only; no handles, names, captions or counts from the human's images.

## DOC-029 — Requirement (human, 2026-12-18)

**Objective:** Fix how the R-NAME-14 fill's words reach the `entity` model. TST-020.1's gate-5 coverage check covers the fill completing a thin name. A live check of the configured text model showed the mechanism. It used synthetic strings only, and its method is posted on #356 as kinds and positions. When the re-check sends the appended words joined to each other or to the name's other file-derived words, the model can tag the joined run as one name, and every word in it is wiped. (Synthetic: `zorp_teal_poncho` sent as one run may come back tagged whole, while `teal` sent alone doesn't.)

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1); the index row and the build task are the lead's (RUN-002.D13). DOC-027.D7 stands: the fill still gets the full `entity` rule with no exception. No gate criterion, threshold or model tag changes.

## DOC-029 — Confirmed reading

- **DOC-029.D1: one word per `entity` call for the fill (R-NAME-14 step 3, R-SAN-7).**
  - Each word the fill appends goes to the `entity` model on its own. It is never joined to another appended word, nor to the words already in the name.
  - A tagged word is replaced as usual and then dropped by R-NAME-9, and the rest stay. The informative count is taken after that.
  - A "word" is a `_`-separated word of the appended text. A multi-word field is checked word by word but appended whole (NAME-008.D5). The name's own file-derived words keep the joined check.
  - The `literal` and `regex` rules still run over the whole name first (R-SAN-4).
  - This changes only the call's granularity. DOC-027.D7's full check, with no exception, is unchanged.
  - **Known cost, accepted:** a word the model tags on its own is dropped. (Synthetic: a clothing word such as `poncho` could be tagged alone and dropped, while `teal` stays.)
  - The human was offered two alternatives: trusting the caption's already-sanitized visual words (which reverses D7 for them), and checking each word and then the joined result (which brings most of the wipe-out back).
  - (human, 2026-12-18: "Check each word alone (Recommended)")
- **DOC-029.D2: the split-name gap is accepted (R-NAME-14 step 3, §13 C-36).**
  - One word per call narrows what the `entity` model sees. A multi-word name split across appended words, or across the join with the name's own words, is checked only word by word.
  - **The limit:** every appended word has already passed the full sanitize in context. The visual fields were checked as caption fields (R-CAP-5), and the original-name words in `original_sanitized` (R-SAN-3). This second check is missing some context, but nothing goes unchecked.
  - The privacy auditor raised it on #368. The other option offered was a joined check that only logs and never drops. It would add a call per thin name, and nothing would act on the log.
  - (human, 2026-12-18: "Accept and record it (Recommended)")

## DOC-029 — Plan

Rule text in DESIGN.md (§4.2 R-SAN-7, §4.6 R-NAME-14 step 3, §13 C-36), human-side; no code. Once it merges, the lead assigns the pipeline fix in `classifier/naming/` with a regression test that fails with the joined-span behaviour. Then TST-020.1's gate-5 run resumes.

## DOC-029 — Tasks

- [x] DOC-029.1 — DESIGN.md: the fill's words go to the `entity` model one word per call (625e097) · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py`
- [x] DOC-029.2 — the review fixes: the split-name gap accepted (D2, §13 C-36), the replace-then-drop order and the word unit, synthetic-only wording
- [x] DOC-029.3 — the privacy re-audit wording: the mechanism, not check outcomes

## DOC-029 — Results

- **Status:** in review.
- **Privacy:** synthetic wording only; no names, captions or counts from the human's images.

## DOC-030 — Requirement (human, 2026-12-22)

**Objective:** Keep plain colour, clothing and setting words from being removed when a caption is stored. The `entity` model can tag words standing together in one field as a single name, the mechanism DOC-029 handled in the name node, one step earlier. The method, on synthetic strings only, is posted on #356 as kinds and positions.

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1); the index row and the build task are the lead's (RUN-002.D13). It covers the three visual fields of R-CAP-5 only. No gate criterion, threshold or model tag changes.

## DOC-030 — Confirmed reading

- **DOC-030.D1: whole field, then words (R-CAP-5).**
  - `literal` and `regex` run over the whole field first. A placeholder they leave is never sent to the `entity` model.
  - The model then sees the field's remaining words in one call. When it tags two or more, as one span or as several, each tagged word is asked again alone, and only a word tagged alone is replaced.
  - A single tagged word is replaced with no second question. `subject`, `detail` and `caption` keep the single check.
  - The human was offered two alternatives: asking every word alone from the start (stricter, but more calls), and leaving the check as it was (names keep losing plain words).
  - (human, 2026-12-22: "Whole field, then words")
- **DOC-030.D2: the accepted gap (R-CAP-5, §13 C-37).**
  - A multi-word name that the caption model wrongly puts in a visual field stays if no word of it is tagged alone. DOC-029.D2 relied on these fields having been checked in context, so its limit is weaker for them, and R-NAME-14 now says so.
  - **The limits that remain:** the caption prompts ask for no names in these fields, the `literal` and `regex` rules still run over the whole field, and names stay on the box.
  - The human was told this before choosing.

## DOC-030 — Plan

Rule text in DESIGN.md (§4.4 R-CAP-5, §4.6 R-NAME-14 step 3, §13 C-37), human-side; no code. The lead assigns the pipeline fix, with regression tests for a group tagged as one span, a group tagged as several spans, and a placeholder beside a colour. TST-020.1 also adds rows with no seeded value to its draw, and its marker check stays as strict as it is.

## DOC-030 — Tasks

- [x] DOC-030.1 — DESIGN.md: the visual fields' second look when a group is tagged, and the accepted gap · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py`

## DOC-030 — Results

- **Status:** in review.
- **Privacy:** synthetic wording only; no names, captions or counts from the human's images.

## DOC-031 — Requirement (human, 2026-12-22)

**Objective:** Make a filled name say what is in the picture before its colours, and stop a name from starting or ending with a joining word.

**Details:** the order of the R-NAME-14 fill; a trim of joining words at both ends of a name; pictures with a real face as a future sending option; the original-name hint's condition in CLAUDE.md; the wording of two DOC-028 entries that later decisions left behind.

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1); the index row and the build tasks are the lead's (RUN-002.D13). No gate criterion, threshold or model tag changes. The `entity` rule isn't loosened anywhere.

## DOC-031 — Confirmed reading

- **DOC-031.D1: clothing, then setting, then colors (R-NAME-14 step 1).** It replaces DOC-027.D3's order, in which up to three colors can make a name long enough alone, and clothing and setting are then never used. The stop rule, the skipping of held words and the one-word-per-call check (DOC-029.D1) are unchanged.
- **DOC-031.D2: no joining word at either end (R-NAME-9).**
  - The list is a setting, `naming.joining_words`, in line with R-CFG-2: a, an, and, at, by, for, from, in, of, on, or, the, to, with. An empty list turns the trim off.
  - Only file-derived words are dropped. A title in `{reference}` and a template's fixed text are kept, because a title may start with a joining word.
  - The trim is R-NAME-9's last step, after the placeholder and generic-word drops, so it runs before the informative count and again on the filled name. The deterministic rules run once more after a drop, as for the other R-NAME-9 drops (NAME-007.D6). R-NAME-9 now states that re-run for every drop, which makes NAME-007.D6, provisional until then, part of the spec.
- **DOC-031.D3: a lone colour word can be tagged as a name, accepted (R-CAP-5, R-NAME-14).** The live `entity` model can tag a single plain colour word (seen on synthetic words only, method on #356). What decides it, the loaded rules or the run itself, is still being measured there. The word is then replaced and the name goes without it. The human was offered a fixed list of colour words exempt from the rule, and it was not adopted. TST-020.1's draw uses only words the model is not seen to tag alone; its marker check stays as strict as it is.
- **DOC-031.D4: the name's own words keep the joined check (R-SAN-7).** One `entity` call sees `subject` and `detail` together, so a name split across them is seen whole (PR #329's privacy review). A wide tag can also remove plain words beside it. The human was offered the "whole, then words" method of DOC-030.D1 here, with the note that a name made of ordinary words could then stay, and kept the stricter check. (human, 2026-12-22: "Only the other three")
- **DOC-031.D5: real faces and the web are the user's choice, later (R-SAN-11, R-NAME-21, Q-15).** The real-face check is an option like the others: once `external.send_images` is built, a user may choose to send pictures with a real face for review. Claude's reading: it takes both settings, `people.privacy: off` and `external.send_images`, so neither one alone sends a face. Both keep their safe defaults, both stay unbuilt, and the hard rule against sending pixels is unchanged until the human changes it with that milestone. (human, 2026-12-22: "in the future, the real face privacy check is also an option")
- **DOC-031.D6: CLAUDE.md matches DOC-028.D14.** The hard rule's exception for the original-name hint now names its `real_face = none` condition, as R-SAN-10 does. It narrows the text to the rule already decided. (human, 2026-12-22: "yes, add the correction to CLAUDE.md")

## DOC-031 — Plan

Rule text in DESIGN.md (§4.4 R-CAP-5, §4.6 R-NAME-9 and R-NAME-14, §6 `naming.joining_words`, §13 C-38; R-SAN-11, R-NAME-21 and Q-15 for D5) and CLAUDE.md's hard rules (D6), human-side; no code. The lead assigns the build: the fill order, the trim with its setting, and TST-020.1's draw. Suggested regression tests: a joining word at each end, several in a row, one inside the name, a title that starts with one, a template's fixed text, a trailing `{seq}`, a dropped placeholder that leaves a joining word at the end, a name made only of joining words, and an empty list.

## DOC-031 — Tasks

- [x] DOC-031.1 — DESIGN.md: the fill order, the joining-word trim and the accepted colour gap; the DOC-028 wording · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py`
- [x] DOC-031.2 — CLAUDE.md: the hint's condition; DESIGN.md: real faces as a future sending option (D5, D6) · same session and acceptance

## DOC-031 — Results

- **Status:** in review.
- **Privacy:** synthetic wording only; no names, captions or counts from the human's images.

## DOC-032 — Requirement (human, 2026-12-22)

**Objective:** Let the human judge M5's names on real results from several image sets, instead of a synthetic word count stopping gate 5 first.

**Details:** gate 5 reports missing fill words and no longer fails on them; the human's review is the deciding check for the names, for now.

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1); the index row and the gate change are the lead's to allocate (RUN-002.D13). The leak criterion, the thresholds, the model tags and the sanitize rules don't change.

## DOC-032 — Confirmed reading

- **DOC-032.D1: a missing fill word is a reported result, not a failure (§11 M5, §13 C-39).**
  - It covers the marker words of the thin synthetic rows, filled from the visual fields or from the original name.
  - The gate prints, per shape, how many markers were kept and lost, and splits the losses into those with a recorded `entity` redaction and those without. Synthetic rows only.
  - The human was offered a narrower change, in which a loss without a recorded redaction would still fail, and chose to remove the failure condition. (human, 2026-12-22: "remove the failure condition for missing words")
- **DOC-032.D2: what still fails the gate.** Any sensitive value in the 500 names; no thin row filled at all; a fictional name missing from a cleared row or present in another row (R-SAN-10).
- **DOC-032.D3: the human is the evaluator, for now.** The human compares the proposed names with the images, over more than one image set. Those runs are dry runs with the source read-only. Their names, files and counts stay on the box and never go in an issue, PR or journal. (human, 2026-12-22: "I can verify if the naming corresponds to the actual image")
- **DOC-032.D4: provisional.** The human said "for now", so the failure condition is looked at again after that review.
- **DOC-032.D5: the sanitize rules stay as they are.** The human was also offered a second question for a single tagged word in a visual field (R-CAP-5) and didn't take it.

## DOC-032 — Plan

Rule text in DESIGN.md (§11 M5, §13 C-39), with two wording follow-ups from #375's review (R-NAME-9's heading, Q-15's status), human-side; no code. The lead allocates the change to `scripts/gate_5.py` and its tests: a lost marker with and without a recorded redaction is reported and passes, and every condition in D2 still fails.

## DOC-032 — Tasks

- [x] DOC-032.1 — DESIGN.md: missing fill words are reported, and the human's review decides · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py`

## DOC-032 — Results

- **Status:** in review.
- **Privacy:** synthetic wording only; no names, captions or counts from the human's images.

## DOC-033 — Requirement (human, 2026-12-30)

**Objective:** Stop two harmless image settings from leaving a file without a name.

**Details:** the strip's read-back fails a PNG with a `cICP` chunk and a GIF with a pixel aspect ratio, because neither tag is on the file-structure allow-list. The human approved adding both.

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1), docs only. The lead allocates the code change and the index row (RUN-002.D13).

## DOC-033 — Confirmed reading

- **DOC-033.D1: two more file-structure tags are kept (R-SAN-2, §13 C-40).**
  - PNG `cICP`: `ColorPrimaries`, `TransferCharacteristics`, `MatrixCoefficients`, `VideoFullRangeFlag`. GIF: `PixelAspectRatio`. Nothing else is added.
  - All five are numbers or fixed codes that say how to show the pixels, like the ICC profile (SAN-001.D4) and Adobe APP14 (SAN-001.D13). None can hold text.
  - The read-back check stays as strict as it is: any tag off the list, in these groups too, still fails the file closed (SAN-001.D2).
  - (human, 2026-12-30: "Add both settings and continue")
- **DOC-033.D2: wording that catches up with what was built.**
  - The `naming.joining_words` example quotes `"on"`, as `config.yaml` does: YAML can read a bare `on` as true.
  - C-39 says "per shape", that a shape that loses every word is reported, not a failure, and that "no thin row filled at all" is judged for each source on its own: the visual fields and the original name. The lead settled this when building TST-020.1.5; it narrows nothing in DOC-032.D2.

## DOC-033 — Plan

Rule text in DESIGN.md (R-SAN-2, §6 `naming.joining_words`, §13 C-39 and C-40), human-side; no code. The lead allocates the allow-list change with synthetic tests: a PNG and a GIF with these tags pass, and an unknown tag in each group still fails closed.

## DOC-033 — Tasks

- [x] DOC-033.1 — DESIGN.md: keep the PNG `cICP` and GIF pixel-aspect tags; the wording fixes · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py` · aade63b

## DOC-033 — Results

- **Status:** merged (#385).
- **Privacy:** synthetic wording only; nothing about the human's images.

## DOC-034 — Requirement (human, 2026-12-31)

**Objective:** Names keep what the picture shows, and a file's title isn't blocked by a date in its name.

**Details:** the human reviewed M5's names and found them not ready yet. They approved the fixes the human's session proposed, and answered its two questions with "go with both of your recommendations".

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1), docs only. The lead allocates the code changes and the index row (RUN-002.D13).

## DOC-034 — Confirmed reading

- **DOC-034.D1: image extensions inside a name aren't checked (R-SAN-3, C-42).** An extension is never personal, and a short literal value can match inside one. Literal matching itself doesn't change.
- **DOC-034.D2: a date or an id doesn't block clearing (R-SAN-10, C-42).** The number is still redacted. Runs of 9 to 15 digits that aren't a date still block, because they can be a phone number.
- **DOC-034.D3: ordinary descriptive words are kept (R-SAN-12, C-41).** (human, 2026-12-31) It replaces DOC-031.D3's "no list of colour words is exempt" and narrows the strict check on a name's subject and detail. The human's own keep list stays empty.
- **DOC-034.D4: `|max=N` ends at a phrase (R-NAME-2, C-43).** The default template keeps `max=40`. The 1.5 factor is provisional until the human has read the new names.
- **DOC-034.D5: `privacy_v2` is a rewording in M5 (R-SAN-11).** M6's planned change becomes `privacy_v3`. **A realistic-looking game character still counts as a real face** (human, 2026-12-31).

## DOC-034 — Plan

Rule text in DESIGN.md (R-SAN-2, R-SAN-3, R-SAN-10 to R-SAN-12, R-CAP-5, R-NAME-2, §11, §13 C-41 to C-43), human-side; no code. The lead allocates the code with synthetic tests in both directions: the false alarm is gone, and a real phone number, name and face are still caught. No gate criterion changes.

## DOC-034 — Tasks

- [x] DOC-034.1 — DESIGN.md: descriptive words, dates and ids, phrase cuts, the `privacy_v2` rewording · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py` · 6b78911

## DOC-034 — Results

- **Status:** merged (#391).
- **Privacy:** synthetic wording only; nothing about the human's images.

## DOC-035 — Requirement (lead's review of #391, 2026-12-31)

**Objective:** Say where the descriptive-word list applies when a name is filled, and settle the review's minor points.

**Constraint:** human-side PR (RUN-002.D16), from the human's session's own worktree (RUN-023.D1), docs only.

## DOC-035 — Confirmed reading

- **DOC-035.D1: the list covers the visual fields' part of the fill, not the original name's part (R-SAN-12, R-NAME-14, C-36).** The human approved keeping ordinary descriptive words in names (DOC-034.D3). A word from the original file name can be someone's name, so it keeps the full check. (human's session, under the human's instruction to work independently)
- **DOC-035.D2: wording.** R-SAN-10: the match is digits and separators, and the id around it may hold letters. A date still keeps a file out of the final check. R-NAME-2: separators count. R-SAN-3: the extension list is a fixed one. R-SAN-12 now follows R-SAN-11.
- **DOC-035.D3: a listed word that is also a common surname needs a companion (R-SAN-12),** as the surname colours do. It narrows the list, so two such words side by side can't let a name through. (human's session)
- **DOC-035.D4: the edges of DOC-034.D1 and D2, from the reviews of the code.** A value that spans an inner image extension isn't matched whole (accepted). A date counts only with separators throughout or as one run of 8, 12 or 14 digits, so a mixed form still blocks clearing. Up to two short digit groups may follow a full date and time, for milliseconds and counters; two groups shaped like a local phone number still block (SAN-013.4). Accepted: a last group of 3 or 6 digits doesn't block, and milliseconds followed by a 4-digit counter do. (lead, from the review of #393)
- **DOC-035.D5: `{reference}` needs evidence (R-CAP-1).** More files can carry a title now (DOC-034.D2), so a guessed one matters more. Stricter only: a title may be left out, never added. (human's session)

## DOC-035 — Plan

Rule text in DESIGN.md, human-side; no code. The `privacy_v1` mentions are updated by CAP-006 when `privacy_v2` lands.

## DOC-035 — Tasks

- [x] DOC-035.1 — DESIGN.md: the fill and the word list, and the review's minor points · the human's session, from its own worktree · acceptance: `tests/unit/test_role_guard.py`

## DOC-035 — Results

- **Status:** in review.
- **Privacy:** synthetic wording only; nothing about the human's images.
