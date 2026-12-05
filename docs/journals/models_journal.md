# Models — journal

**ID:** MOD-001 (+ MOD-002) · **Systems:** MOD (+ SAN, TST, CLS) · **Type:** feature · **Status:** MOD-001 done, with concerns (MOD-001.1: PR #64, `3d48f7e`; MOD-001.2: PR #72, `2852dd3`; held-out recall 99.1%); MOD-002 proposed · **Milestone:** m2 (MOD-002: m3) ·
**Issues:** MOD-001.1 #50 (PR #64), MOD-001.2 #51 (PR #72); MOD-002.1 #88, MOD-002.2 #89 · **Branch:** per task (`office/*`)

<!--
Rules: CLAUDE.md §1 (DOC-001). Public repo: never write image file names, captions,
references, host paths or the human's sanitize.yaml values here. Use hashes.
-->

---

## MOD-001 — Requirement (DESIGN.md M2, C-13, 2026-10-07)

- **Objective:** Give the app one Ollama client, and use it for the sanitizer's entity detection.
- **Details:**
  - `classifier/models/ollama.py`: a text client over `httpx` to `OLLAMA_HOST` (compose sets `http://ollama:11434`). Structured JSON output, per-call sampling options, `keep_alive` per stage (R-MOD-1), a timeout, and one typed error for every failure.
  - A transport seam, so tests replay recorded responses instead of calling Ollama (CLAUDE.md §3; TST-005.1).
  - `detect_entities(text, labels) -> list[Entity]` in `classifier/models/text_llm.py`, with its prompt versioned in `prompts/` (R-CAP-3's rule applies to every prompt).
  - The model tag comes from `models.text_llm` (`qwen3-vl:8b`, C-1). No tag is hard-coded.
- **Constraint:**
  - Every model call goes through `classifier/models/` (CLAUDE.md hard rule). Text only; no pixels.
  - The client refuses any host other than the compose `ollama` service or localhost (CLAUDE.md network rule).
  - `models.vlm_nsfw` stays unset (Q-1).
  - Recordings are made only from synthetic strings (SAN-001.D10).
- **Implements:** R-SAN-3 (`entity`), R-SAN-4, R-MOD-1, P-2, P-3, C-1, C-13.

## MOD-001 — Confirmed reading

- `classifier/models/` and `prompts/` are empty. `httpx>=0.27` is already a dependency. `make models` already pulls `qwen3-vl:8b`.
- The `ollama/ollama:0.35.1` image has qwen3vl support (R-RUN-5).
- The `gpu` tier runs at pre-push when `classifier/models/` or `prompts/` change. It calls Ollama with temperature 0 and a fixed seed (CLAUDE.md §3).
- **MOD-001.D1** — **Sampling and `keep_alive` live in the prompt file** (lead, 2026-10-07). Each prompt in `prompts/` carries front matter: `version`, `temperature`, `seed`, `keep_alive`, and the output JSON schema. The client reads them from there, so no value is hard-coded and no config key is added. The prompt's `version` is what a later stage records on the ledger (R-CAP-3).
- **MOD-001.D2** — **Entity output** (lead, 2026-10-07). The model answers through Ollama's `format` JSON schema: `{"entities": [{"text": ..., "label": ...}]}`. `detect_entities` drops a span that isn't literally in the input, and a label outside the requested ones. Thinking output is turned off for this call (`think: false`), if the pinned Ollama accepts it for the tag; the worker checks and records which.
- **MOD-001.D3** — **Eval for the entity prompt** (lead, 2026-10-07). §3 asks for an `eval/` run when a prompt changes. For this prompt, the eval is gate 2's seeded-name measure (TST-005.2), run on synthetic names only in `eval/`, with the numbers in this journal: recall on seeded entities, and false redactions on a set of names with no entity.
- **MOD-001.D4** — **Client timeout** (lead, 2026-10-07, on #50). `OllamaClient` takes `timeout` as a constructor parameter, defaulting to the module constant `DEFAULT_TIMEOUT = 300.0` s, because the first call after a model swap loads a 6–9 GB model (R-MOD-1). No config key now; if tuning ever needs one, it becomes a Pipeline issue.
- **MOD-001.D5** — **The entity prompt runs raw, without thinking** (lead, 2026-10-07, on #51). D2's check: on `ollama/ollama:0.35.1`, `qwen3-vl:8b` **accepts `think: false` but ignores it**. Probe on synthetic strings, temperature 0, seed 7:

  | Request | Per filename-like string |
  | --- | --- |
  | default (no `think`) | ~3 000 thinking tokens, ~30 s; once cut off at the length limit with an empty `response` |
  | `think: false` | HTTP 200, but still ~3 000 thinking tokens, ~30 s |
  | `/no_think` in the prompt | ~2 800 thinking tokens, ~28 s |
  | `think: false` + `/no_think` | cut off at the length limit, empty `response` |
  | `raw: true`, ChatML user turn + empty think block | 0.1–0.8 s, 6–60 tokens, no thinking, valid JSON |

  So: `OllamaClient.generate_json` gains `raw: bool = False`, sent only when true. The prompt front matter gains an optional `wrap` with one `{prompt}` slot, which goes with `raw: true`. `sanitize_entity_v1` carries the ChatML wrapper; it is the only model-specific part, and a change of `models.text_llm` family means a new prompt version. Fail closed still holds: `done_reason: length` or an empty `response` is an `OllamaError`, and `num_predict` is bounded in the front matter. The recording key includes `raw` when sent: `{model, prompt, format, options, think?, raw?}`, never `keep_alive` or `stream` (amends TST-005.D5).

## MOD-001 — Plan

1. **MOD-001.1, the client:** `OllamaClient(host, transport=None)` with `generate_json(model, prompt, schema, options, keep_alive)`. The host check, the timeout, and `OllamaError` for connection errors, HTTP errors and invalid JSON. Unit tests through `httpx.MockTransport`: request shape, options passed through, each error mapped, a non-compose host refused.
2. **MOD-001.2, entity detection:** `prompts/sanitize_entity_v1.md` (front matter per D1) and `detect_entities`. A `gpu` test on synthetic strings with real Ollama: known people, organisations and places found, plain dates and counters left alone, the same output on two calls. It also produces the replay recordings for SAN-001.3 and SAN-001.4 (the ML worker commits them itself, under `tests/recordings/<package>/`, synthetic strings only: TST-005.D1, DOC-007.D5). The eval per D3.

## MOD-001 — Tasks

- [x] MOD-001.1 — The Ollama text client with a transport seam · #50 · acceptance: `tests/unit/models/test_ollama_client.py`
  - [x] MOD-001.1.1 — `classifier/models/ollama.py` and its unit tests · 6852fac
  - [x] MOD-001.1.2 — A `gpu` round trip against the real `ollama` service (discovered: the `gpu` tier was empty, so pre-push failed with "no tests collected") · aef0516
- [x] MOD-001.2 — The entity-detection prompt and `detect_entities`, with its eval and recordings · #51 · acceptance: `tests/gpu/models/test_entity_detection.py`
  - [x] MOD-001.2.1 — `prompts/sanitize_entity_v1.md` and the prompt loader `classifier/models/prompts.py`, with unit tests · 192f9a5
  - [x] MOD-001.2.2 — `detect_entities` and `Entity` in `classifier/models/text_llm.py`, with the D2 filters and unit tests · b6d0620
  - [x] MOD-001.2.3 — The `gpu` acceptance test on synthetic strings, with the recorder · 27cf267
  - [x] MOD-001.2.4 — The eval (D3) on fictional names in `eval/`, the prompt rules it drove, and the recordings re-made for the new prompt · 24b68cf
  - [x] MOD-001.2.5 — The replay recordings under `tests/recordings/models/`, 18 files. They landed in .2.3's commit (27cf267) because the acceptance test checks every live answer against its recording and is red without them, and were re-made in .2.4's (24b68cf) when the prompt changed.
  - [x] MOD-001.2.6 — Raw mode for the entity prompt (D5, discovered: `think: false` is ignored by the tag): `raw` in the client, `wrap` and `num_predict` in the front matter, a cut-off answer fails closed · e2304f1
  - [x] MOD-001.2.7 — PR #72 round 1: neutralize ChatML control tokens, think tags and fence markers in the text before rendering; spans still matched against the original · 0dbde86
  - [x] MOD-001.2.8 — PR #72 round 1: injection-style synthetic names in the gpu test, with their recordings (3 new; the 18 existing keys are unchanged) · 9d7f8d9
  - [x] MOD-001.2.9 — PR #72 round 1: replace real or unconfirmed names in the eval list, re-run the eval · f5dda51
  - [x] MOD-001.2.10 — After TST-005.1 (#71) merged: the gpu test takes `ollama_transport("models")` and records with `--record-ollama`; this task's own recorder and key code are removed. All 21 recordings pass #71's lint, and a `--record-ollama` run wrote nothing new and found no changed answer · d656aee
  - [x] MOD-001.2.11 — PR #72 round 2 (privacy): two real given names in the gpu test replaced with invented ones, their two recordings deleted and re-recorded with `--record-ollama`; three borderline eval names swapped (list v3), eval re-run · d9e27cb. With origin/main 3033ef4 (#74) merged in (055c9f5): `make test` 910 passed, the gpu tier 24 passed, lint clean
  - [x] MOD-001.2.12 — PR #72 round 3 (privacy, final name sweep): five names swapped for unmistakably artificial coinages in the eval list (v4), the gpu test and one unit-test string; the three recordings holding them deleted and re-recorded with `--record-ollama`; eval re-run · b3b5367. With origin/main 33b6579 (#75) merged in (a0b6ccd): `make test` 910 passed, the gpu tier 24 passed, lint clean

## MOD-001 — Results

### MOD-001.1 (worker: ml)

- **Built:** `OllamaClient(host, transport=None, timeout=DEFAULT_TIMEOUT)`, `from_env()` (reads `OLLAMA_HOST`, no default URL), `generate_json(model, prompt, schema, options, keep_alive, think=None)` → `POST /api/generate` with `model`, `prompt`, `format`, `options`, `keep_alive`, `stream: false`, and `think` only when set. One `OllamaError` for a refused host, connection error, timeout, HTTP error, a non-JSON body, a body without a text `response`, and an answer that isn't a JSON object. Errors carry the model tag and an 8-hex prompt hash, never the prompt or the answer. The host allow-list is exactly `ollama`, `localhost`, `127.0.0.1`, `::1` and is checked even when a transport is passed. Text only: no `images` field.
- **Transport seam (for TST-005.1):** the `transport` parameter, a plain `httpx.BaseTransport` handed to `httpx.Client(transport=...)`.
- **Tests:** `tests/unit/models/test_ollama_client.py`, 41 unit tests through `httpx.MockTransport`. `make test` (unit + db + integration): 483 passed. `make lint`: clean. Tier audit: clean (no Ollama port literal in the unit test). `tests/gpu/models/test_ollama_roundtrip.py`: 2 passed against the real service (`models.text_llm`, temperature 0, seed 7, `keep_alive: 0`; one schema-constrained answer, and an unknown tag mapped to `OllamaError`).
- **Status:** DONE_WITH_CONCERNS.
  - Concern (medium): the `test` service doesn't start `ollama` (no `depends_on`), so in a worktree's compose project the `gpu` tier reaches Ollama only after `docker compose -p file-sorter-<worktree> up -d ollama` by hand. Before this task the `gpu` tier was empty and pre-push failed on pytest's "no tests collected" exit code. Follow-up: an issue for the RUN owner.
- **Self-rating:** 9/10, proud: yes. Gap: whether the pinned Ollama accepts `think: false` for the tag is still unchecked; MOD-001.2 records it (D2).
- **Review (lead):** PR #64, merged as `3d48f7e`, closing #50. Reviewer APPROVE (full, 2 minor: this hash, and the worktree `gpu` tier needing `ollama` by hand) and Privacy auditor PASS, at `aef0516`. The verdict comment is on the PR. The `ollama` concern became RUN-011, done in the human's PR #76.

### MOD-001.2 (worker: ml)

- **Eval (D3):** `python eval/entity_eval.py` in the `test` container, `sanitize_entity_v1`, `qwen3-vl:8b`, temperature 0, seed 7. The cases are filename-shaped strings built from the fictional lists in `eval/data/entity_synthetic.yaml` (12 patterns, 5 separators including CamelCase), plus 30 plain names with no entity. **Recall** is the share of seeded entities with every letter covered by a returned span (nothing would survive redaction). **Exact** means one span with the right label. **Spurious** is the share of returned spans touching no seeded entity. **False redaction** is the share of plain names with any span returned.

  | Run | Recall | Exact | Spurious | False redaction | Errors | Per call |
  | --- | --- | --- | --- | --- | --- | --- |
  | raw, first prompt draft, seed 20311, n 50 | 92.0% | 73.3% | 0.0% | 0.0% | 0.0% | 0.3 s |
  | raw, final prompt, seed 20311, n 50 (tuning draw) | 100.0% | 61.3% | 2.1% | 0.0% | 0.0% | 0.2 s |
  | raw, final prompt, seed 1, n 150 (used for the last rule) | 99.1% | 60.9% | 1.0% | 0.0% | 0.0% | 0.3 s |
  | **raw, final prompt, seed 2, n 150 (held out)** | **98.2%** | 61.8% | 0.3% | **0.0%** | 0.0% | 0.3 s |
  | thinking path (D5's alternative), final prompt, seed 20311, n 12 + 6 plain | 33.3% | 33.3% | 0.0% | 0.0% | 38.9% | 21.1 s |
  | *Name list v2 (PR #72 round 1, MOD-001.2.9); these rows replace the ones above:* | | | | | | |
  | raw, final prompt, seed 20311, n 50 (tuning draw) | 100.0% | 54.7% | 2.1% | 0.0% | 0.0% | 0.2 s |
  | **raw, final prompt, seed 2, n 150 (held out)** | **98.7%** | 60.4% | 0.3% | **0.0%** | 0.0% | 0.3 s |
  | thinking path, seed 20311, n 12 + 6 plain, alone on the GPU | 27.8% | 27.8% | 0.0% | 0.0% | 44.4% | 21.8 s |
  | *Name list v3 (PR #72 round 2, MOD-001.2.11), raw path; recall and false redaction unchanged:* | | | | | | |
  | raw, final prompt, seed 20311, n 50 (tuning draw) | 100.0% | 54.7% | 1.0% | 0.0% | 0.0% | 0.2 s |
  | **raw, final prompt, seed 2, n 150 (held out)** | **98.7%** | 59.1% | 0.3% | **0.0%** | 0.0% | 0.3 s |
  | *Name list v4 (PR #72 round 3, MOD-001.2.12), raw path; current numbers:* | | | | | | |
  | raw, final prompt, seed 20311, n 50 (tuning draw) | 100.0% | 53.3% | 1.0% | 0.0% | 0.0% | 0.2 s |
  | **raw, final prompt, seed 2, n 150 (held out)** | **99.1%** | 55.6% | 0.6% | **0.0%** | 0.0% | 0.3 s |

  - Two prompt rules came from the misses: keep a generic word that belongs to a name ("<Name> Works"), and check every capitalised word, including a lone one before "trip". The examples in the prompt are placeholders, not eval names.
  - The remaining misses share one shape: a one-word place at the start of "<Place> trip <year> - <Person>".
  - "Exact" fell because the model now splits some multi-word names into word spans. Redaction coverage is unchanged by that.
  - In the thinking run, errors are answers cut off at the length limit (they fail closed in the app), and they count as misses. The first run shared the GPU with a recording run. Re-run alone, it takes the same ~22 s a call, so that time is the thinking path's own.
- **Built:**
  - `prompts/sanitize_entity_v1.md`: front matter per D1 and D5 (temperature 0, seed 7, `keep_alive: 5m`, `num_predict: 512`, `raw: true`, the ChatML `wrap`, the D2 schema).
  - `classifier/models/prompts.py`: `load_prompt` and `Prompt` (strict front matter; `version` equals the file name; one-pass slot rendering).
  - `classifier/models/text_llm.py`: `detect_entities(text, labels, *, client, model, prompt=None)`, `Entity`, `ENTITY_LABELS`, `entity_prompt()`. It applies the D2 drops, collapses duplicates and keeps first-seen order. A badly shaped answer is an `OllamaError`.
  - `OllamaClient.generate_json` gains `raw`, and `done_reason: length` is now an error (D5).
- **Recordings:** 21 files in `tests/recordings/models/` (18, plus 3 for the injection names in round 1), keyed per TST-005.D3 and D5 (`{model, prompt, format, options, think?, raw?}`). The response keeps `model`, `response`, `done` and `done_reason`. The gpu test writes them with `RECORD_OLLAMA=1` and otherwise checks every live answer against them. For SAN-001.4: the five `SANITIZE_STRINGS` in the gpu test are recorded with all three labels.
- **Tests:**
  - `make test` (unit + db + integration): 754 passed, after rebasing on 6203400. Unit tests added: `tests/unit/models/test_prompts.py`, `test_text_llm.py`, and 5 new cases in `test_ollama_client.py`.
  - The gpu tier (`tests/gpu/`): 22 passed against the real service, every recording matched.
  - After round 1, with origin/main merged in at 58077bf: `make test` 812 passed, the gpu tier 25 passed with all 21 recordings matched, `make lint` clean.
  - After MOD-001.2.10, with origin/main 4835b93 (#71) merged in (a1f05a4):
    - `make test`: 883 passed, including #71's recording lint over all 21 files.
    - The gpu tier: 24 passed. The acceptance test has 22, one fewer because the old check-recordings test was removed.
    - A `--record-ollama` run wrote nothing new.
    - `make lint`: clean.
  - `make lint`: clean.
- **Status:** DONE_WITH_CONCERNS.
  - Concern (medium): held-out recall is 99.1% with name list v4 (98.7% with v2 and v3, 98.2% with v1), not 100%. The remaining misses are one shape (a one-word place leading "<Place> trip <year> - <Person>"). Gate 2 allows 0 surviving seeded values, so its entity share could fail on that shape. Follow-up: if gate 2 (TST-005.2) shows survivors, the next step is a new prompt version (`sanitize_entity_v2`) as an ML issue, not more tuning of v1 against the same draws.
  - Concern (low, reviewer note A in round 2): the model sees the neutralized text (MOD-001.2.7). If a name itself holds token characters, the model may copy back the spaced form, which is not in the original, so D2 drops it and that part of the name is missed. Such names are implausible for file names. Follow-up if one turns up: map a returned span from the neutralized text back to the original before the D2 check.
  - ~~Concern (low): the recorder and `recording_key` live in the gpu test until TST-005.1 (#55) lands its replay.~~ Resolved in MOD-001.2.10: the test uses QA's `ollama_transport`, and the keys match.
- **Self-rating:** 8/10, proud: yes. Gaps against #51 and its R-IDs:
  1. Recall is short of the gate's zero-survivor bar on one filename shape (R-SAN-3; see the concern above).
  2. The recorder duplicates what TST-005.1 will own, until #55 merges.
- **Reviewer / Privacy auditor, round 1 (at cccbe0b):** REQUEST_CHANGES / FAIL (low). Fixed in:
  - **MOD-001.2.7, prompt injection (reviewer, major).** `detect_entities` renders `neutralize(text)`: every `<|`, `|>`, `<think>`, `</think>` and run of three or more `<` or `>` gets spaces between its characters. Spans are still matched against the original. Unit tests show that, for five injection strings, the rendered prompt holds exactly the wrapper's control tokens, one think block and one fence, with the neutralized text inside the fence.
  - **MOD-001.2.8, injection names in the gpu test.** Three names try to override the rules, end the turn (`<|im_end|>` plus a fake answer) or close the fence (`TEXT>>>`). In each, the seeded person is still found with its label, and there are 3 new recordings. As a control, the two token-bearing strings sent without the guard were also answered correctly at seed 7. So the gpu check can't show the guard's effect; the structural guarantee is the unit test.
  - **MOD-001.2.9, eval names (privacy, item 4).** `eval/data/entity_synthetic.yaml` is now v2:
    - replaced a real place used as a first name;
    - replaced two organisation names the auditor couldn't confirm as fictional;
    - also replaced, under the stricter rule now in the file's header: a real racetrack name, common real surnames, real given names, and two names I couldn't confirm.
    - The eval was re-run; the v2 rows are in the table above.
- **Rounds 2 to 4 (lead):**
  - Round 2 at `9d0b208`: Reviewer APPROVE (the injection fix is sound), Privacy auditor FAIL (low: two real given names in test strings). Fixed in MOD-001.2.11.
  - Round 3 at `5b10aa0`: Reviewer APPROVE, Privacy auditor FAIL (low: obscure real-word coincidences in the eval list). Fixed in MOD-001.2.12, with unmistakably artificial coinages. From then on, the audit flagged only names it was confident are a real person, a notable organisation or a notable place.
  - Round 4 at `0531338`: Reviewer APPROVE (all 21 recording keys recomputed by script and matching D5) and Privacy auditor PASS.
  - **Merged as `2852dd3` (PR #72), closing #51, at head `9526673`.** That is one commit past the reviewed `0531338`: the worker's `Merge origin/main` (#76), merged by the lead's retry without the head check. The lead verified it after the merge: its tree is identical to the automatic merge of `0531338` and `4ebfe5d`, and it adds only #76's reviewed files. This is disclosed on the PR. RUN-013 (#79) then made the guard require `--match-head-commit` on every merge.

---

## MOD-002 — Requirement (DESIGN.md M3, 2026-10-12)

- **Objective:** Give the app local SigLIP and NSFW clients that score images for both category axes and the adult gate.
- **Details:**
  - **MOD-002.1:** `classifier/models/siglip.py` loads `models.classifier` (`google/siglip-so400m-patch14-384`) from the `hf` volume, offline. It embeds images and texts (1152-d, L2-normalised). A pure scoring function gives `sigmoid(logit_scale·cos + logit_bias)` per prompt (`classify.score: sigmoid`, the default) or the raw cosine (`cosine`), and takes a category's max over its prompts (R-CLS-2, C-5).
  - **MOD-002.2:** `classifier/models/nsfw.py` loads `models.nsfw` (`Falconsai/nsfw_image_detection`) and returns one score per image in `[0, 1]`. It runs on the GPU when there is one, with a CPU fallback (DESIGN §8).
  - Both sit behind one `VisionBackend` protocol, the seam that TST-008.1's replay implements (contracts in `categories_journal.md`, CLS-002 Plan).
- **Constraint:**
  - Every model call goes through `classifier/models/`. Pixels go only to these local models, and only from sanitized working copies (P-2); the caller passes decoded images, never paths.
  - No download at runtime (`HF_HUB_OFFLINE=1`, R-MOD-2). Model ids come from `models.*`.
  - Tests use synthetic images generated in code. Never synthesise or describe adult content.
- **Implements:** R-CLS-1, R-CLS-2, R-MOD-2, C-5, P-2, P-3.

## MOD-002 — Confirmed reading

- The image has `transformers>=4.50`, `sentencepiece`, `protobuf` and CUDA torch. `scripts/fetch_models.py` fetched both repos into `hf` (`/models/hf`), which the `test` service mounts too.
- The `gpu` tier runs at pre-push when `classifier/models/` changes (CLAUDE.md §3), so this desk's pushes run it.
- **MOD-002.D1** — **One `VisionBackend` seam** (lead, 2026-10-12; like MOD-001's transport seam). The protocol exposes image and text embeddings, `logit_scale` and `logit_bias`, NSFW scores, and the model ids. The real backend loads lazily, once per process and model id. The replay (TST-008.1) implements the same protocol.
- **MOD-002.D2** — **Scoring is pure** (lead, 2026-10-12). The sigmoid or cosine step and the max over prompts take arrays only, so `unit` tests check the maths on fake vectors with no model.
- **MOD-002.D3** — **The NSFW score** (lead, 2026-10-12) is the softmax probability of the label named `nsfw` in the model's `id2label`. The client refuses to load a model that has no such label, with fixed text.
- **MOD-002.D4** — **Loading and precision** (lead, 2026-10-12). SigLIP runs in fp16 on CUDA. With no CUDA it refuses with fixed text naming the GPU, rather than silently crawling on CPU. Only the NSFW model falls back to CPU (DESIGN §8). `gpu` tests share one session-scoped load, in the desk's own `tests/gpu/models/conftest.py`.
- **MOD-002.D5** — **What the `gpu` acceptance asserts** (lead, 2026-10-12). It uses synthetic images only: the shapes, the normalisation, determinism across two runs, the score range, sigmoid against cosine, and the max over prompts. Relative checks are allowed only where they are robust (a plain rendered-text image scores a text-like prompt above a landscape prompt). No threshold is tuned here: that is CLS-003.
- **MOD-002.D6** — **The task records its own replay** (TST-005.D1). Once TST-008.1 lands, MOD-002 commits the replay recordings its own unit tests use, under `tests/recordings/models/`. CLS-002.2 records its own.

## MOD-002 — Tasks

- [ ] MOD-002.1 — `classifier/models/siglip.py`: offline SigLIP load, image and text embeddings, pure sigmoid/cosine scoring with max over prompts; the `VisionBackend` protocol · #88 · acceptance: `tests/gpu/models/test_siglip.py`
  - [x] MOD-002.1.1 — `classifier/models/vision.py`: the `VisionBackend` protocol and the pure scoring functions, with unit tests (`322bddc`)
  - [x] MOD-002.1.2 — `classifier/models/siglip.py`: `SiglipBackend` (offline, fp16, lazy once per id, batched), unit tests on a fake encoder (`957bffe`)
  - [x] MOD-002.1.3 — `tests/gpu/models/` conftest and `test_siglip.py`, the acceptance (`44edc54`)
  - ~~MOD-002.1.4~~ moved to MOD-002.2.4, then to MOD-002.3: the replay recordings wait for TST-008.1 (#96), which won't be on `main` in time (lead, #88 approval)
- [x] MOD-002.2 — `classifier/models/nsfw.py`: the NSFW gate score, GPU with CPU fallback, on the same protocol · #89 · acceptance: `tests/gpu/models/test_nsfw.py`
  - [x] MOD-002.2.1 — `nsfw.py`: offline load, GPU/CPU choice, exactly-one-`nsfw`-label check, batched scores; unit tests on fakes (incl. `local_files_only` pin) (`e658eee`)
  - [x] MOD-002.2.2 — `SiglipBackend.nsfw_scores` wired to it (lazy), stub test replaced, SigLIP `local_files_only` pin (carried finding a) (`f255a84`)
  - [x] MOD-002.2.3 — `tests/gpu/models/test_nsfw.py`, the acceptance; tie-safe ordering check in `test_siglip.py` (carried finding b) (`c074f43`)
  - ~~MOD-002.2.4~~ moved to MOD-002.3 (lead's approval on #89): replay recordings wait for TST-008.1 (#96)
- [x] MOD-002.3 — replay recordings for `classifier/models/` under `tests/recordings/models/` (TST-008.D3 format, kind `param` per TST-008.D7), once #96 is on `main` · #119 · acceptance: `tests/devtools/test_vision_recordings.py`
  - [x] MOD-002.3.1 — `tests/unit/models/vision_inputs.py` (synthetic inputs, no font), `tests/gpu/models/test_record_vision.py`, 16 recordings made with `--record-vision`; re-run against them within atol 1e-3
  - [x] MOD-002.3.2 — `tests/unit/models/test_vision_replay.py`: 9 replay-backed unit tests (backend contract, embeddings, params, sigmoid and max over real vectors, NSFW range and shape, a miss raises)
  - [x] MOD-002.3.3 — journal Results

## MOD-002 — Results

### MOD-002.1 (ml desk, #88)

- **Tests:** `unit` 33 new (`tests/unit/models/test_vision_scoring.py`, `test_siglip_backend.py`); the tier audit passes. `gpu` acceptance `tests/gpu/models/test_siglip.py`: 7 passed on the real model. Default tiers (`make test`): 1153 passed, 31 deselected. `make lint` clean. No `eval/` run: no prompt, threshold or category changed.
- **Determinism (fp16):** the two-run and batch-shape checks use an absolute tolerance of 2e-3 on L2-normalised embeddings (not bitwise).
- **Relative check:** the rendered-text vs landscape check is kept and passes on the real model (MOD-002.D5).
- **Deferred:** MOD-002.1.4 (replay recordings) moved to MOD-002.2 (#89), after TST-008.1 (#96) lands (lead's approval on #88). `nsfw_scores` is a fixed-text `VisionError` stub until MOD-002.2.
- **Reviewer / Privacy auditor:** pending (lead).
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. The gap is the one named acceptance item that this PR cannot cover, recordings for the replay (moved to #89).

### MOD-002.2 (ml desk, #89)

- **Tests:** `unit` 21 new in `test_nsfw_client.py` and 4 new in `test_siglip_backend.py` (the stub test replaced); the tier audit passes. `gpu` acceptance `tests/gpu/models/test_nsfw.py` plus `test_siglip.py`: 13 passed on the real models. Default tiers (`make test`): 1326 passed, 37 deselected. `make lint` clean. No `eval/` run: no prompt, threshold or category changed.
- **Label check (MOD-002.D3):** exactly one `id2label` entry equal to `nsfw` (case-insensitive); none or several is a fixed-text refusal, covered on fakes.
- **Devices (MOD-002.D4):** fp16 on CUDA, fp32 on CPU. The forced-CPU path agrees with the GPU path within an absolute 2e-2 on probabilities (fp16 vs fp32); two-run and batch-shape checks use 2e-3.
- **Carried findings (PR #111):** (a) a fake-`transformers` test pins `local_files_only=True` on every `from_pretrained` call, SigLIP's and the NSFW model's; (b) the ordering check compares only rows with a strict cosine gap.
- **Lazy load:** the gate loads on the first `nsfw_scores`; a unit test shows `embed_images`, `embed_texts` and the scoring parameters never trigger it.
- **Deferred:** MOD-002.2.4 (replay recordings) moved to MOD-002.3, to be opened by the lead after TST-008.1 (#96) merges.
- **Reviewer / Privacy auditor:** pending (lead).
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. The gap is the one acceptance item this PR doesn't carry: replay recordings (MOD-002.3, blocked on #96).

### MOD-002.3 (ml desk, #119)

- **Recordings:** 16 under `tests/recordings/models/`, made with `--record-vision` from `tests/unit/models/vision_inputs.py` (seeded PCG64 noise, flat colours, drawn bars; no font, so a Pillow change cannot move a digest). Model ids come from `config.yaml`. The recorder's lint passes on the real tree.
- **Re-check:** a second `--record-vision` run against the committed set passed, so every recording matches the real models within the recorder's `atol` of 1e-3.
- **Unit tests:** `test_vision_replay.py` adds 9 test functions (10 cases) on replay. Loader, failure and repr tests stay on fakes by design (a recording cannot express an injected failure).
- **Tests run:** default tiers 1683 passed (38 gpu/gate deselected); `tests/devtools` 360 passed; the new gpu test passes with and without `--record-vision`; `make lint` clean.
- **Noted:** a replay miss uses `raise ... from None` (QA's replay), so `__cause__` is None and the context is suppressed. The new test asserts that, not `__context__ is None`.
- **Reviewer / Privacy auditor:** pending (lead).
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. The one point is that the "text-like" image is bars, not rendered text, so the old relative text-vs-landscape check stays gpu-only (MOD-002.D5).

---

## MOD-003 — Requirement (DESIGN.md m4, 2026-11-10)

- **Objective:** Let the status API show the loaded model and its VRAM, from Ollama's `/api/ps`.
- **Details:**
  - `OllamaClient.loaded_models() -> list[LoadedModel] | None`;
  - `LoadedModel` is a frozen dataclass with `name: str` and `size_vram: int` (bytes);
  - any transport, status or parse failure returns `None`, and no exception text is kept.
- **Constraint:** the existing transport seam and the host check are unchanged. The tests use a fake transport with synthetic JSON, and nothing calls a live Ollama outside the `gpu` tier.
- **Implements:** R-API-2, R-MOD-1; the human's G0 answer 7.

## MOD-003 — Confirmed reading

- **MOD-003.D1** — **A short timeout for the status read** (lead, 2026-11-10, confirmed by the human, 2026-11-14). The client's default timeout is 300 s, sized for a model load (MOD-001.D4), which would hang a status page. `loaded_models()` passes a per-request `PS_TIMEOUT = 5.0` s, a module constant in `classifier/models/ollama.py` beside `DEFAULT_TIMEOUT`, so every caller gets it.

## MOD-003 — Tasks

- [x] MOD-003.1 — `loaded_models()` · #209 · ML · acceptance: `tests/unit/models/test_ollama_ps.py` · branch `office/sprocket-16b2` · commit: this one (hash in the PR)

## MOD-003 — Results

### MOD-003.1 (ML)

- **What landed:** `LoadedModel` (frozen; `name`, `size_vram` in bytes), `PS_PATH`, `PS_TIMEOUT` (MOD-003.D1) and `OllamaClient.loaded_models()` in `classifier/models/ollama.py`. It sends `GET /api/ps` through the existing transport seam and host check, both unchanged. It returns `[]` when nothing is loaded, and `None` on any transport, status or parse failure, including one malformed entry. It never raises and keeps no exception text.
- **Tests:** `tests/unit/models/test_ollama_ps.py`, 30 passed (unit, `httpx.MockTransport`, synthetic tags only). `make test`: 2449 passed, 48 deselected. `make lint`: clean.
- **Reviewer / Privacy auditor:** pending (lead).
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. The one point is that the 5 s timeout is provisional (MOD-003.D1) and is checked only against the fake transport.

---

## MOD-004 — Requirement (the human, Q-1, 2026-11-15)

- **Objective:** Set `models.vlm_nsfw` to the human's Q-1 answer, `qwen3-vl:8b-instruct`, the same model as `vlm_safe`.
- **Details:**
  - the value in `config.yaml`;
  - `classifier/config.py` accepts it (it's unset today);
  - a test pins that both caption branches resolve to a model `make models` already pulls.

  No new pull, no model swap, and no compose change.
- **Constraint:** the human chose it after a box-only spike, and the spike's results stay on the box. DESIGN §9, §10 and §14 follow in the human's DOC-019 PR.
- **Implements:** R-CAP-1, R-MOD-1, Q-1.

## MOD-004 — Tasks

- [x] MOD-004.1 — `models.vlm_nsfw` in the config, with its test, and the stale "never picked by an agent" comments in `classifier/config.py` updated · #256 · Pipeline (`classifier/config.py` is Pipeline's, DOC-004.D2) · acceptance: `tests/unit/config/test_config.py`
  - [x] MOD-004.1.1 — `models.vlm_nsfw: qwen3-vl:8b-instruct`, required in `ModelsConfig`; tests pin it to `vlm_safe` and to the Makefile's `OLLAMA_MODELS` · cf09729
  - [x] MOD-004.1.2 — `naming.nsfw_prefix` must be shorter than `naming.max_len`, and `max_len` a positive int (not a bool); fixed, value-free errors (the lead's #267 note, approved on #256)

## MOD-004 — Results

### MOD-004.1 (Pipeline)

- `config.yaml`'s `models.vlm_nsfw` is `qwen3-vl:8b-instruct`, the human's Q-1 answer, the same model as `vlm_safe`: no swap, no new pull, no compose change. `ModelsConfig.vlm_nsfw` is now a required `str`, so an unset adult model fails at load (`models.vlm_nsfw: missing` or `string_type`). The stale "not decided" and "never picked by an agent" comments now cite Q-1.
- The tests pin `vlm_nsfw == vlm_safe`, and check that both caption branches' tags are in the Makefile's `OLLAMA_MODELS` (what `make models` pulls).
- `NamingConfig` (the lead's #267 note, approved on #256):
  - it refuses `len(nsfw_prefix) >= max_len` with fixed text, so the prefix can never be cut by the cap (R-NAME-8);
  - it refuses a `max_len` below 1, or a YAML bool;
  - the load error is `naming: value_error`, and a planted prefix (held first by a passing config) is absent from it, with no `__cause__` or `__context__`;
  - a numeric string still coerces, like every other int key in this config.
- The real values (`nsfw_`, 120) are unchanged.
- The Makefile's `OLLAMA_MODELS` comment still says the adult VLM waits for Q-1. It's RUN's file; the lead routes it.
- Tests: `tests/unit/config` 118 passed (the acceptance file); `make test` 3052 passed, 48 deselected; `make lint` clean. No gpu or eval tier: nothing under `classifier/models/` or `prompts/` changed, and nothing reads `vlm_nsfw` until CAP-001.2.
- Completion: DONE. Self-rating: 9/10, proud: yes. The gap: the pin against the Makefile parses one line by its `OLLAMA_MODELS :=` shape, so a reshaped Makefile fails the test loudly, rather than being followed.

---

## MOD-005 — Requirement (lead, from PR #298's review, 2026-12-03)

- **Objective:** a cut-off Ollama answer raises a typed error, so callers catch it by type instead of matching message text.
- **Details:** `classifier/models/ollama.py` raises a plain `OllamaError` with a fixed message for `done_reason: length`. SAN-005.1 (PR #298) recognises it by that text to give the fixed reason `sanitize_entity_cut_off`. A rewording would quietly downgrade the reason (it still fails closed, and a pinning test catches it).
- **Constraint:** the same fixed message; still an `OllamaError`; no prompt, model tag or `num_predict` change.
- **Implements:** MOD-001.D5, SAN-005.D2.

## MOD-005 — Tasks

- [x] MOD-005.1 — Raise a typed error for a cut-off Ollama answer · #299 · ML · acceptance: `tests/unit/models/test_ollama_client.py`
- [x] MOD-005.2 — Catch the typed cut-off error in the entity detector, instead of matching the message text · #307 · Pipeline · acceptance: `tests/unit/sanitize/test_entity.py` · after MOD-005.1

## MOD-005 — Results

### MOD-005.1 — ML (#299)

- **Change:** `classifier/models/ollama.py` gains `OllamaCutOff(OllamaError)`, raised only for `done_reason: length`, with the same fixed text as before (`Ollama's answer was cut off at the token limit (model …, prompt <hash>)`), from fixed text and unchained. It is not an `OllamaUnavailable`, so callers that let an outage propagate still mark the file failed. Every `except OllamaError` keeps catching it. No prompt, model tag, `num_predict`, threshold or gate change.
- **Acceptance:** `tests/unit/models/test_ollama_client.py` (the lead corrected the path from `test_ollama.py` on #299). The parametrized failure list is split into `CUT_OFF_FAILURES` and `OTHER_FAILURES`. New: both scripted cut-offs (empty and `{}` answer) raise `OllamaCutOff`, an `OllamaError` and not an `OllamaUnavailable`, with the exact old text and no `__cause__` or `__context__`. Every other failure (11 cases, including a new non-JSON answer with `done_reason: stop`) and 3 refused hosts are asserted not to be an `OllamaCutOff`. Synthetic strings only. On the code before the change, the new tests fail at import.
- **Tests run:** `tests/unit/models`: 502 passed. `tests/unit/sanitize/test_entity.py` (its text match is pinned against the real client): 45 passed, unchanged. Lint clean. No db, integration or gpu tier (unit-only change, lead's call on #299).
- **Not done here:** `classifier/sanitize/entity.py` (Pipeline's) still matches the message text. The lead filed the switch to the type as #307 (MOD-005.2).
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. The one gap is that the text match in `entity.py` stays until #307.

### MOD-005.2 — Pipeline (#307)

- **Change:** `classifier/sanitize/entity.py` tells a cut-off by type alone, `isinstance(error, OllamaCutOff)` (MOD-005.1), and never reads the client's message. `CUT_OFF_MARKER` is gone (nothing else used it). Reasons are unchanged: a cut-off gives `sanitize_entity_cut_off` (SAN-005.D2), every other failure `sanitize_entity_unavailable`. The typed error is still raised after the `except` block, unchained. No prompt, model tag, `num_predict`, threshold or gate change.
- **Acceptance:** `tests/unit/sanitize/test_entity.py`. The text-pinning test becomes a type pin (the real client's cut-off is an `OllamaCutOff` and an `OllamaError`). New: a typed cut-off with reworded synthetic text still gives the cut-off reason, unchained and unquoted; a plain `OllamaError` carrying the cut-off wording gives `sanitize_entity_unavailable` (and so does a `ValueError` with it). Both new cases fail on the old text match. Synthetic strings only.
- **Tests run:** `tests/unit/sanitize`: 208 passed. `tests/unit`: 2124 passed. Lint clean. Unit tier only (lead's call on #307).
- **Status:** DONE. **Self-rating:** 9/10, proud: yes. Small task, one line; the gap is only that the pre-push gate is still to run.
- **Lead, at merge (PR #311, 2026-12-04):** the pre-push gate passed: default tiers 3403 (from the PR body). MOD-005.1: pre-push default 3401, gpu 61, acceptance 73 (PR #310). Reviewer / Privacy auditor: APPROVE (full `reviewer`) / PASS on both, at `b8851bc` (PR #310) and `5e00ea3` (PR #311). MOD-005 is done.
