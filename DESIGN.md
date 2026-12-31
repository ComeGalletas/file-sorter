# DESIGN.md — Image Classification Bot (MVP)

Status: **confirmed** — every §13 change reviewed by the human on 2026-10-05; §14 open questions remain · Oct 5, 2026
Source: `docs/PLAN.md`, a copy of `Design Plan — Image Classification Bot (MVP).md`. The original is archived at the workspace root, `file-sorter-full\`.

**How to use this file.** `docs/PLAN.md` is the narrative and rationale. This file is the normative spec: what to build, in what order, and how it is tested. Requirement IDs (`R-SAN-3`) are cited in issues, plans and acceptance tests. Where this file and the plan disagree, this file wins **once its status line says `confirmed`**; every deviation is listed in §13.

---

## 1. Goal and scope

A local bot on the RTX 5080 box watches one images folder. For each image it:

1. sanitizes sensitive values;
2. classifies the image into a **format** (required) and a **topic** (optional) from configurable lists, with adult content mirrored under `Adult/`;
3. names the file from its content and, where possible, a resolved reference;
4. copies the result into a `<Topic>/<Format>/` folder.

The source folder is **read-only**: the bot never moves, modifies or deletes an original. Everything it produces goes to a separate **results** folder.

**In scope (MVP):** jpg, jpeg, png, webp, gif, bmp, heic, tiff; the CLI; a local status UI; Postgres ledger; pgvector reference store; Docker Compose runtime.
**Target folder profile.**

- One flat folder of images, plus some non-image files that ingest skips. Its size, file-type mix and content are not recorded in this public repo (DOC-005.D1); the git-ignored labelled copy in `fixtures/` stands in for it.
- Source and results are sibling folders on the same Windows drive, bind-mounted into Docker Desktop containers.
- Real paths live only in the git-ignored `.env`.

**Out of scope (MVP):** other file types (separate plan after M6 is stable on the real folder), pixel blurring, reverse image search, sending an image off the box, e.g. to an external AI (a future, unscheduled milestone; R-NAME-21), UI auth, UI deletion, network exposure beyond `127.0.0.1`.

## 2. Principles (non-negotiable)

| ID | Principle |
| --- | --- |
| P-1 | **Non-destructive, read-only source.** No sorting step ever writes to, moves, modifies or deletes anything in `source_root`; it is mounted read-only. Sorted copies are written to `results_root`. Deletion exists only as `purge-sources` and `delete`, which are separate, explicit CLI commands, **disabled by default** (`deletion.enabled: false`). |
| P-2 | **Sanitize first.** No classification, captioning or naming model sees unredacted metadata or filenames. No model ever receives the source path or the raw file name, only `files.original_sanitized` (ING-001.D2), and one exception from M5: for a file the privacy check clears, the **local** caption model may also receive the original name's stem with only the deterministic rules applied. It is built in memory when the caption node runs, and is never stored, logged or sent off the box (R-SAN-10; DOC-027.D5). |
| P-3 | **Local first.** No egress by default except SearXNG (outbound search) and model pulls. Every remote backend is opt-in by config. This governs the app runtime. Host-side process tooling (hooks, host scripts, the desks' `gh` use) is limited by CLAUDE.md's hard rule to GitHub metadata, plus download-only, build-time access to a fixed list of registries (RUN-007.D1, D5). |
| P-4 | **Idempotent and resumable.** The ledger is the checkpoint. A known hash is skipped, and a crash resumes from the last recorded status. |
| P-5 | **Config over code.** Categories, prompts, templates and rules are editable from the CLI or YAML without a code change. |
| P-6 | **Unrecognized is an outcome, not a guess.** A format below threshold → `Unsorted/`, flagged for review. A topic below threshold → no topic (`General/<Format>/`). |
| P-7 | **Adult content is first-class.** It uses the same formats and topics, mirrored under `Adult/`, with models that do not refuse. |

## 3. Pipeline — execution order

The plan numbers stages by topic. **Execution order differs:** naming consumes `{reference}`, so retrieval runs before naming.

```
ingest → sanitize → classify (embed + VLM format/topic + VLM NSFW level + Falconsai cross-check + VLM privacy check) → caption → attribute (M6) → retrieve → name → final check (M6) → fileops
```

| Node | Plan stage | Writes |
| --- | --- | --- |
| `ingest` | — | hash, source path, mtime, ext, `animated` flag, thumbnail; skip known hashes and non-images |
| `sanitize` | 1 | sanitized working copy, sanitized original name, `sanitize_log` |
| `classify` | 2 | SigLIP vector, NSFW level and branch, Falconsai score (cross-check), chosen format (or unsorted) and topic (or none); from M5 the privacy check's `real_face`, `personal_data` and prompt version (R-SAN-10) |
| `caption` | 3 (input) | subject, detail, caption, tags, and from M5 reference, colors, clothing, setting (safe or adult VLM by branch; R-CAP-1, R-CAP-5) |
| `attribute` | — | from M6: the image's author and source, the evidence and a confidence, in `attributions` (R-NAME-15 to R-NAME-21), and the lookup |
| `retrieve` | 4 | reference id / name, verdict, `retrieval_log` |
| `name` | 3 | rendered filename |
| `final_check` | — | from M6: a checked (and possibly improved) filename, `check_log` (R-NAME-10 to R-NAME-13) |
| `fileops` | 5 | result file in `results_root`, final status |

**Batching (R-PIPE-1).** Nodes run as **per-stage batches**, not per-file: embed and gate the whole batch, then caption the safe batch, then the adult batch (`vlm_safe` and `vlm_nsfw` are the same model since Q-1, so only the prompt changes and nothing reloads), then judge with the text LLM. The ledger `status` after each node is the checkpoint, and a resumed run selects files by status. Only `fileops` is a per-file transaction.

**Dry run (R-PIPE-2).** `dry-run` runs every node except `fileops`. It ends at status `proposed` and writes `source → proposed output` to CSV and to the ledger, so the UI can review it. The CSV goes to `results_root/reports/`, on the box only, and carries `source_path` beside `sanitized_name` (ING-001.D2). **Milestones M3–M6 operate in dry-run only. Before M7, `results_root` holds only empty category folders from `sync-folders`, plus `.work/` and `reports/`; no image is written there.**

## 4. Functional requirements

### 4.1 Ingest

- **R-ING-1** Hash: SHA-256 of the source bytes. This `source_hash` is the dedup key. `short_hash` = its first 8 hex chars.
- **R-ING-2** A `source_hash` already in the ledger (any status except `error`) is skipped with no side effects.
- **R-ING-3** A non-image or unreadable file → status `skipped` with a reason. It stays untouched in the source folder.
- **R-ING-8** OS metadata files (`desktop.ini`, `Thumbs.db`, `.DS_Store`) are ignored silently: no ledger row, no log line.
- **R-ING-7** The same `source_hash` at a second path is not re-processed; the extra path is appended to `files.duplicate_paths`.
- **R-ING-4** Capture source mtime at ingest. It is the fallback for `{date}` and `{time}`.
- **R-ING-5** Generate a 256 px thumbnail from the **sanitized** copy into `.work/thumbs/<source_hash>.webp`: the full hash, because 8 hex chars collide on a big folder (ING-002.D1). The UI never reads originals.
- **R-ING-6** A file with several frames or pages is read from its first one: the first frame of a GIF, WebP or APNG, the first page of a TIFF, the first image of an MPO JPEG or a HEIC sequence. HEIC is decoded via `pillow-heif`.
- **R-ING-9** `animated` is **derived, never classified** (CLS-001.D3). It is `true` only for a GIF, WebP or APNG with more than one frame: Pillow's format is `GIF`, `WEBP` or `PNG`, **and** `is_animated` is true. Pillow also reports `is_animated` for other multi-image files, such as a multi-page TIFF, an MPO JPEG (some camera and phone photos) or a HEIC sequence; those are **not** animated (ING-001.D3). It feeds the `{animated}` token and the optional `Animated/` subfolder.

### 4.2 Sanitize (`sanitize.yaml`)

- **R-SAN-1** Runs on the working copy in `.work/`, never on the source.
- **R-SAN-2** EXIF/XMP/IPTC: `strip_all` by default except an allow-list (default `Orientation`, `DateTimeOriginal`). The ICC colour profile and the file-structure tags (dimensions, encoding) are kept: they describe how to render the image, not who or where (SAN-001.D4). They include a PNG's `cICP` colour-coding chunk (`ColorPrimaries`, `TransferCharacteristics`, `MatrixCoefficients`, `VideoFullRangeFlag`) and a GIF's pixel aspect ratio (DOC-033.D1). A tag that isn't on the list still fails the file closed.
- **R-SAN-3** Rule types are `literal`, `regex`, `entity` (`PERSON`/`ORG`/`LOCATION` via LLM) and `exif_field`. Rules apply to the original filename and path segments before they are used as a naming hint or stored. **An image extension is never checked (DOC-034.D1):** a dot-separated piece of a file name that is exactly a known image extension (the fixed list ingest uses) stays out of the rules wherever it stands, because a short literal value can match inside it. (Synthetic: in `zorp.jpg.quib.png`, only `zorp` and `quib` are checked.) The pieces on either side of an extension are checked apart, so a value that spans one isn't matched whole (accepted, DOC-035.D4).
- **R-SAN-4** Order: `literal` → `regex` → `entity`. The Claude backend only ever receives text that has already passed literal and regex rules, and **never pixels**.
- **R-SAN-5** OCR of visible text is optional and off by default. Matches set `has_sensitive_text`, and naming never copies OCR text into a name. The M6 clue pass (R-NAME-17) is a separate, local VLM call with its own switch: its raw text is never stored or copied into a name either, and it doesn't set `has_sensitive_text`. Only the author, source and title it yields enter attribution, under R-NAME-18's rules.
- **R-SAN-6** Every redaction writes `sanitize_log(source_hash, rule_id, field, before_hash, after_value)`. Original values are never stored in plain text. `before_hash` is HMAC-SHA256 keyed with `SANITIZE_LOG_KEY` from the local `.env` (generated by `make init`), so a short value can't be recovered by hashing guesses; the log stays checkable on the box with the key (SAN-001.D5).
- **R-SAN-7** The rendered final filename is re-run through all rules (see R-NAME-5). **One exception: the numbers the name node generates itself**, a template's `{seq}` and a collision suffix (R-NAME-6), are kept out of the `entity` model. The rest of the name goes through every rule; the generated numbers are then put in place, and the final name is re-checked with the deterministic rules only (`literal`, `regex`). The numbers carry nothing from the file, and the live entity model rewrites a numeric suffix after label words: a full re-check of a collision suffix never settles (NAME-003.D3, DOC-023), and a rendered `{seq}` can lose its number (NAME-005.D2, DOC-024). **From M6, a second exception: a confirmed reference name.** The words of a `{reference}` (or a subject) taken from a `references` row of kind `character`, `franchise` or `artwork` that the judge confirmed (R-NAME-13, R-RAG-2) are kept out of the `entity` model, and only the deterministic rules check them. A `person-public` reference never gets the exception. (Q-11, DOC-026.D7) **From M5, the same exception for a fictional reference** on a file the privacy check clears: the words of the caption's `{reference}` are kept out of the `entity` model, and only the deterministic rules check them (R-SAN-10; DOC-027.D4). The words the R-NAME-14 fill appends still get the full `entity` rule, but one word per call (R-NAME-14 step 3; DOC-029.D1).
- **R-SAN-8** Results are metadata-stripped, except, from M7 and only when the human turns it on, the author and source the sorter recorded (R-NAME-21). The full metadata survives in the original in the read-only source folder (P-1). It is lost only if the human enables deletion and runs `purge-sources`.
- **R-SAN-9** An `entity` rule may carry an **entity keep list** (its `keep` key): words or phrases the human chooses to keep, set in the local config. An entity span whose whole text matches an entry is dropped before replacement, with either backend (`local` or `claude`), and the R-SAN-7 re-check of the rendered name applies the same list. The entity rule is the only rule an entry weakens: the `literal` and `regex` rules still run over every word first (R-SAN-4), so an entry never lets a literal or regex value through. **It can fail open by design:** a real name put on the list passes unredacted, and the human owns the list. It lives in the git-ignored `sanitize.yaml` only; `sanitize.example.yaml` shows the key with placeholders. Like every rule value, its entries are never logged, committed or sent anywhere (R-SAN-6). The match details are DOC-025.D3's. (SAN-007.D3, DOC-025)
- **R-SAN-10** **Real faces decide whether fictional names may pass (M5; DOC-027.D4, D5).** The `entity` rule can't tell a fictional character or a franchise from a real person or company, so it replaces both with a placeholder (R-SAN-3; DOC-027). A **privacy check** separates the two by looking for real human faces first.
  - **The call.** One dedicated VLM call per file in the classify node (`models.vlm_safe`, its own prompt file `prompts/privacy_v1.md`, temperature 0), like the NSFW-level call. It runs after the topic is decided, and **receives the image only**: never a file name, hint or caption. It answers two required fields:
    - `real_face`: `none` (no photographed or photorealistic human face: a drawing, an anime, cartoon or game character, a render, a statue, a mask, or no figure at all), `real` (a real human face that isn't clear enough to identify someone: too small, blurred, turned away or covered) or `identifiable` (a real human face clear enough to recognize the person). A cosplay photo is a real face. So is any photographed or **photorealistic** face, renders and AI-generated images included: the model can't tell a convincing synthetic face from a real person, so it counts as `real` or `identifiable`. A real person whose face is masked or covered is `real`, never `none`. A face counts as `none` only when it is plainly drawn, painted, stylized or sculpted. **When unsure, or when the call fails, `identifiable`.**
    - `personal_data`: R-NAME-11's conservative flag, which this call now answers from M5. It replaces the separate `prompts/personal_data_v1.md` call that DOC-026.D6 planned for M6.

    Both are stored on the ledger (`files.real_face`, `files.personal_data`), with the prompt version (`files.privacy_prompt_version`, R-CAP-3). A `reclassify` runs the call again, so the clearing is recomputed. Being its own call, it leaves the classify and NSFW prompts and their schemas unchanged, so gate 3 isn't affected. The prompt ships with an `eval/` run and the `gpu` tier (CLAUDE.md §3).
  - **A file is cleared** when all of these hold: `real_face = none`; `personal_data = false`; topic isn't `people`; `has_sensitive_text = false` (R-SAN-5); and no `literal` or `regex` rule redacted anything in the file's name or path (`sanitize_log`), **except a number that is plainly a date or an id (DOC-034.D2)**. Anything else keeps today's rules. A `regex` match in the name or path doesn't block when the match itself holds only digits and separators, and all of its digits belong to one of these in the original text (the match may be only a piece of the id around it): a valid calendar date, with or without a time, written either with separators throughout or as one unbroken run of 8, 12 or 14 digits, and after a full date and time up to two short counter groups that don't have a local phone number's shape; a UUID; a hexadecimal id of at least 16 characters; or an unbroken run of at least 16 digits, longer than any phone number. **The match is still redacted.** A shorter run that isn't a date, a `literal` match, and any doubtful case still block. This is about clearing only: any `literal` or `regex` redaction, a date's included, still keeps a file out of M6's final check, which can leave the box (R-NAME-11). **From M6 (Q-12, answered; DOC-028.D10), `real_face = real` no longer blocks:** a real face that isn't recognizable has no effect on a name, and only `identifiable` does. Until M6 builds it, a `real` face still blocks.
  - **What a cleared file gets** (`naming.fictional_names: true`, the default; `false` turns all of it off):
    - **The caption's `{reference}`** (R-CAP-1): a fictional character, franchise or artwork name that the caption model recognizes in the picture, reads in it (a logo, a title), or finds in the file's original name. R-SAN-7 keeps it out of the `entity` model in the rendered name, so only the `literal` and `regex` rules check it. Every other caption field still passes the full sanitize, `entity` included (CAP-001.D1). **On a file that isn't cleared, `{reference}` is discarded before storage**, never stored even sanitized.
    - **The original name as a hint (P-2's one exception).** When the caption node runs on a cleared file, it reads the stem of the original name (without its extension) from `source_path`, applies only the `literal` and `regex` rules (R-SAN-4), and gives the result to the **local** caption model in place of `original_sanitized`. **Only a file with `real_face = none` gets this hint:** from M6, a cleared file with a real face (Q-12) keeps `original_sanitized`, so its `{reference}` can come only from the picture and never from a real person's name in the file name (DOC-028.D14). It is held in memory for that call only: **never stored, logged or shown, and never part of a name.** The R-NAME-14 fill and everything that leaves the box use only text that passed every rule, `entity` included (R-NAME-11, R-NAME-12, R-NAME-14).
  - **A real person is never named.** The `entity` rule still runs over every caption field except `{reference}`, and over the whole name of a file that isn't cleared, apart from an author or source on the human's own `known` or `allow` list (R-NAME-18). The one fail-open path is `{reference}`: a real name the caption model wrongly puts there on a cleared file would pass into the local name and the UI, for instance from an original name holding a real person's name that no `literal` rule lists. **The human accepts this risk** (2026-12-15, DOC-027.D5): it stays on the box, and adding the name to a `literal` rule blocks it. This can fail open, like the entity keep list (R-SAN-9), which is why the face check errs on the side of `identifiable`.
- **R-SAN-11** **The people-privacy setting (DOC-028.D10).** `people.privacy` says what the sorter may do with a recognizable real face (`real_face = identifiable`). **It covers real human faces only.** Anime, cartoon and other stylized faces (`real_face = none`) are never affected by it: their character names have their own setting, `naming.fictional_names` (R-SAN-10). A photorealistic render still counts as real, because the model can't tell it from a photo.
  - **`on` (the default, and the only value built):** the face is ignored. The sorter never tries to work out who it is, never looks the person up and never puts a guessed name in a file name. The file isn't cleared (R-SAN-10), so its other words get the full `entity` rule.
  - **`off` (reserved; fails fast until a milestone specifies it, Q-16):** the person may be named, for better sorting, from two local sources: **people the human added to the application**, and **a name already written** in the file's name, metadata or picture. A written name may be looked up as text under R-NAME-19's limits, to confirm a public figure (`person-public`).
  - **Neither value sends the picture anywhere.** That is a separate setting, `external.send_images`, which is off and not built (R-NAME-21). Once it is built, a picture with a real face may be sent for review only when the user has turned both on: `people.privacy: off` and `external.send_images` (DOC-031.D5). A face that matches nobody the human added stays unnamed.
  - **In M5, `prompts/privacy_v2.md` rewords the check only (DOC-034.D5):** it tells a game's interface and its stylized characters from a photo, a document or an account screen. The answers mean what they meant in `privacy_v1`: when unsure, `identifiable`, and a photorealistic render counts as real.
  - The privacy prompt gets another version in M6 (`prompts/privacy_v3.md`, with an `eval/` run and the `gpu` tier; DOC-028.D9). `personal_data` stops counting a face, which `real_face` already covers, and stops counting a signature, watermark, site mark or artist handle **on an artwork**. Account and chat screens, documents, addresses, phone numbers, emails and licence plates still count, and so does anything unsure.
- **R-SAN-12** **Ordinary descriptive words aren't names (M5; DOC-034.D3).** The `entity` model can take a visible trait for a person's name, and the trait is then lost from the file name. So an entity span is **not replaced when every word in it is on a fixed list of ordinary descriptive words**, committed in the repo: colours, hair, eyes, ears, body, clothing, animals and plain kinds of figure. Words are split on spaces, `_` and `-`.
  - **A word that is also a given name or a place is never on the list** (e.g. `rose`, `amber`, `violet`, `hazel`).
  - **A colour that is also a common surname** (`black`, `white`, `brown`, `green`, `gray`, `grey`, `silver`, `gold`) counts only when the same span also holds a body, clothing or animal word. (Synthetic: `silver-haired` stays; `brown` alone, or `black white`, is replaced.)
  - **Any other listed word that is also a common surname** (e.g. `long`, `short`, `fox`, `knight`) works the same way: it needs a word beside it that is neither a surname word nor a surname colour (DOC-035.D3). (Synthetic: `long hair` stays; `brown long` is replaced.)
  - **One word off the list and the whole span is replaced**, as before.
  - It applies to the caption's fields and to the rendered name, the visual fields' part of the R-NAME-14 fill included. **It never applies to the original file name or path**, where a plain word may well be someone's name, **nor to the fill's words from the original name** (DOC-035.D1).
  - The `literal` and `regex` rules still run first and over every word. The human's entity keep list (R-SAN-9) stays separate and empty by default.
  - **Accepted risk:** a real name made only of listed words would pass. The caption prompts ask for no names in these fields, and the name stays on the box. On a cleared file, whose original name the caption model sees as a hint (R-SAN-10), a listed word it repeats from that name can stay too; that falls under the risk already accepted for cleared files.

### 4.3 Classify

- **R-CLS-0** **Two axes (CLS-001).** Every image gets exactly one **format** (what kind of image it is) and at most one **topic** (what it is about). The two axes are scored independently. The adult flag (R-CLS-1) and the reference (R-RAG) sit on top of both.
- **R-CLS-1** **NSFW level (CLS-004.D2, D3).** A dedicated VLM call (`models.vlm_safe`) rates every image on **scale A**, picking the **highest** level that applies, in any art style (photo, anime, cartoon, chibi):
  - `safe`: nothing sexualized.
  - `suggestive`: sexualized but not nude: revealing clothing, swimwear, underwear or lingerie, partial exposure, sexualized poses or products, innuendo.
  - `nudity`: exposed female breasts or bare buttocks, without genitals and without sexual activity.
  - `explicit`: visible genitals, or a depicted sexual act.

  The prompt file (`prompts/nsfw_level_v1.md`) holds the full wording of these definitions.

  **Text in the image never raises the level.** Captions, chat text and descriptions don't count; only what the picture shows. An animated image is rated on its first, middle and last frames too, and the highest level wins. The NSFW call never sees the file name. `branch = nsfw` when the level ≥ **`nsfw.min_level`** (`suggestive | nudity | explicit`; the human's value is `nudity`), else `safe`. The level is stored on the ledger (`files.nsfw_level`), so changing `min_level` re-files through `reclassify` without re-running the model.
  - **Traces and the conservative floor (CLS-007.D2, D3).** The NSFW answer also carries a required boolean, `traces`: true when anything in the picture is even slightly sexualized or nude-looking, even if the level is `safe`. With **`nsfw.conservative_traces: true`** (the human's value, 2026-11-10), a `safe` level with `traces` true counts as `suggestive`. The floor never raises a level above `suggestive`, so at the human's `min_level` of `nudity` it never changes the branch. The branch uses this effective level; the ledger stores the model's raw level (`files.nsfw_level`) and `files.nsfw_traces`, so the floor can be turned off or re-applied without re-running the model. Setting the flag to `false` reverts it.
  - **Falconsai is a cross-check only (CLS-004.D5).** `Falconsai/nsfw_image_detection` still scores every image (`files.nsfw_score`) but never decides the branch. A strong disagreement sets `needs_review = true, review_reason = nsfw_disagreement`: the model's raw level (before the traces floor) is `safe` while the score is ≥ `nsfw.cross_check.safe_above`, or the model's raw level is ≥ `min_level` while the score is ≤ `nsfw.cross_check.adult_below`. Both values are hand-tuned (CLAUDE.md §1.7). The Falconsai cross-check compares the raw level (CLS-007.D5), so a `safe` image lifted to `suggestive` by the traces floor can still trip the first condition.
- **R-CLS-2** **VLM classification (CLS-004.D1, D6).** One structured VLM call per image (`models.vlm_safe`, temperature 0) returns the format and the topic. A JSON schema built from the `categories` table at run time constrains the answer: the format enum ends with `unsorted` ("none of these fits"), and the topic enum with `none`. The call gets the pixels of the sanitized working copy (P-2) and, as a hint, the **sanitized** file name (`files.original_sanitized`), fenced like the entity prompt's input. A missing or failed name gives no hint (fail closed), and the raw name and `source_path` never reach a model. An answer that fails or doesn't parse is retried once; then the row goes to `error` with `classify_vlm_unanswered` (CLS-004.D4). It is never filed as `safe` or `unsorted` silently.
  - **Every category is described to the model (CLS-007.D1).** Two run-time slots, `{format_definitions}` and `{topic_definitions}`, render one `- <name>: <description>` line per category from `categories.description`, in table order, with `unsorted` and `none` last. A category without a description renders as `- <name>: a category the user added; use it when its name fits the image`. Descriptions are neutralized like the file-name hint before they reach the prompt. The committed classify body keeps its own generic wording; its front matter declares the two slots in `extra_slots`, so a local replacement file (R-CLS-8) may use them, and the loader refuses any other slot.
  - **SigLIP is no longer the classifier (CLS-004.D7).** It still writes `files.image_vec` (CLS-002.D10) for `reclassify` and M6. The SigLIP scoring keys (`classify.score`, the per-axis `default_min_score` and `margin`, `categories.min_score`) don't decide anything on the VLM path.
- **R-CLS-3** **Format** is required. The VLM's format answer is used as given. `unsorted` sends the image to `Unsorted/` with `needs_review = true, review_reason = unsorted`. The topic is still recorded.
- **R-CLS-3a** **Topic** is optional. A `none` answer means **no topic**: the image goes to `General/<Format>/`, and this is *not* a review case.
- **R-CLS-3b** **A topic never repeats its format** (CLS-001.D10). `memes` and `documents` exist on both axes. As a topic they mean the image's meaning (a real photo with a joke meaning → `Memes/Photos/`; a screenshot showing a document → `Documents/Screenshots/`). The classify prompt says so. If the answer's topic still equals its format, the image gets no topic (CLS-002.D3).
- **R-CLS-4** **Nested categories:** a user-added category under another (e.g. `videogames/racing` under `videogames`) is its own entry in the schema's enum. The VLM picks one entry, and its pick stands. The margin rule this replaced belonged to SigLIP's ranked scores.
- **R-CLS-5** **Folder layout `<Topic>/<Format>/` (CLS-001.D2):** e.g. `Videogames/Screenshots/`, `Anime/Memes/`. With no topic, the image goes to `General/<Format>/`. With no format, it goes to `Unsorted/`.
  - Mirror mode: the branch changes only the root (`Adult/<Topic>/<Format>/`, `Adult/Unsorted/`) and the VLM used. Prompts, thresholds and templates are identical.
  - With `folders.animated_subfolder: true`, animated images (R-ING-9) go one level deeper (`…/<Format>/Animated/`). The default is `false`.
- **R-CLS-6** Per-category `branch`, on both axes: `any` (default, mirrored), `safe` (adult images fall through: a format to `Adult/Unsorted/`, a topic to no topic), or `nsfw` (adult-only).
- **R-CLS-7** Category CLI: `list`, `add --axis format|topic --description "…"`, `edit`, `remove`, `sync-folders`. A new category **requires** a description, `edit --description` changes it, and `list` shows it (CLI-007). A description is one line, not blank, at most 200 characters, with no control characters (CLI-007.D1). The database CHECK covers non-blank, the length, ASCII control characters and line breaks (DB-006.D1); the CLI also refuses the C1 control characters. It's the user's own wording, so it never appears in an error or a log line. Removing a category never deletes folders or files. `sync-folders` creates the `<Topic>/<Format>` grid lazily (only for pairs that are actually filed) plus `General/<Format>/`. It runs before every sort unless `folders.auto_create: false`.
- **R-CLS-8** **Prompts and settings.** The classify and NSFW prompts are versioned files (`prompts/classify_v1.md`, `prompts/nsfw_level_v1.md`; R-CAP-3 style), and every Ollama call pins the same `num_ctx` (4096) in its prompt file (CLS-004.D9, D10). They are measured against `fixtures/labels.csv` (CLS-004.5) and committed once the human approves them (CLAUDE.md §1.7). The committed files hold generic definitions only. The human's own wording lives in git-ignored local prompt files on the box, `prompts/local/<prompt>.md` (RUN-017), which **replace** the committed system text when present (the human's decision B′, 2026-10-18; CLS-004.D17, which superseded the earlier addendum mode, CLS-004.D16). Likewise, the human's own category descriptions live only in the local database, set with `classifier categories edit --description`; the repo carries only the generic ones (CLS-007). The effective prompt version carries a short hash of the local file, so a local edit is traceable without publishing it. SigLIP thresholds are not committed (CLS-003.2 dropped).

**Default formats** (required; folder = second level). `game-screenshots` is a capture taken **inside** a game, on PC, console or any source. `screenshots` is a computer or phone capture of an app, website or chat, even when its content is about games (CLS-001.D9):

| Format | Folder | Description (the classify prompt, CLS-004) |
| --- | --- | --- |
| photos | `Photos/` | a real-world photograph taken with a camera or phone camera, not a capture of a screen |
| game-screenshots | `Game Screenshots/` | a capture taken **inside** a video game: the game world, a game HUD, or a menu rendered by the game, on any platform |
| screenshots | `Screenshots/` | a capture of a computer or phone screen showing an app, website, chat, social media post or OS interface, even when its content is about games |
| memes | `Memes/` | **a joke**: an image made or shared as a joke, in any style (a captioned picture, a meme template, a funny drawing or photo, an edited image) |
| artwork | `Artwork/` | a drawing, digital illustration, anime or cartoon art, concept art, 3D render or abstract graphic |
| documents | `Documents/` | a scanned or photographed document, receipt or form |

**Default topics** (optional; folder = first level). The vocabulary comes from the human's labels (DOC-002 Q-8 sample):

| Topic | Folder | Description (the classify prompt, CLS-004) |
| --- | --- | --- |
| videogames | `Videogames/` | video games: game captures, game characters, game interfaces |
| anime | `Anime/` | anime characters or manga-style art |
| cartoons | `Cartoons/` | western cartoon characters or comics |
| pc-equipment | `PC Equipment/` | computer cases, PC hardware and components |
| animals | `Animals/` | animals, pets |
| people | `People/` | real people, faces, groups of people |
| landscapes | `Landscapes/` | landscapes, beaches, cityscapes, views |
| music | `Music/` | music: song lists, music players, artists' albums |
| tv-shows | `TV Shows/` | stills or scenes from TV shows or films |
| software | `Software/` | software: code editors, app screens, programs |
| memes | `Memes/` | **a joke**: the image's meaning is a joke, humor or irony (its meaning, not its form) |
| documents | `Documents/` | documents, receipts, forms, lists of text, as its subject |

`unsorted` is the fallback format (`Unsorted/`, the format enum's "none of these fits"), and `none` is the topic enum's "no topic". The plan's `products` and `landscapes` formats are gone: `landscapes` is now a topic, and `products` was dropped (it can be re-added with the CLI). The sanitized file name is passed as a hint to the classify call (R-CLS-2) and to the caption step, since Windows screen captures are named `Screenshot <date>` by default. The descriptions above are the generic defaults. The committed classify prompt (`prompts/classify_v1.md`) holds them, and migration `0006` seeds them into `categories.description` (DB-006). Every category in the table, user-added ones included, reaches the model with its description through the definition slots (R-CLS-2), and a user-added category gets its description when it's added (R-CLS-7). The SigLIP prompts that migration `0003` seeded into `category_prompts` no longer score anything (CLS-004.D7).

### 4.4 Caption

- **R-CAP-1** Safe branch → `models.vlm_safe`. Adult branch → `models.vlm_nsfw`. Both produce `{subject}` (1–3 words), `{detail}`, `{caption}` and `{tags}`, and from M5 the visual fields `{colors}`, `{clothing}` and `{setting}` (R-CAP-5) and an optional `{reference}` (R-SAN-10; DOC-027). **`{reference}` needs evidence (DOC-035.D5):** a title written in the picture, one in the file name, or a character recognized with certainty by its own distinctive design. A style or a common look is never evidence; in doubt the field is empty, and an answer that only says there is no title counts as empty (`caption_*_v4`).
- **R-CAP-2** The adult caption prompt requires **neutral, non-graphic** descriptors and includes a character or franchise if recognizable (in `{caption}`, `{tags}` and `{reference}`; R-CAP-4 sets the subject).
- **R-CAP-3** Prompts live in `prompts/` as versioned files. The prompt version is recorded on the ledger row.
- **R-CAP-4** **People and characters are described by how they look (DOC-026.D4).** When the main subject is a person, an anime or cartoon character, or any human-looking figure, both caption prompts (safe and adult) must build `{subject}` and `{detail}` from visible physical traits: hair colour and style, eye colour, clothing, distinctive features (e.g. `pink_hair_blue_eyes`), never a generic word such as "person", "character" or "woman" on its own. A recognized character or franchise name goes in `{reference}` (and may go in `{caption}` and `{tags}`), never in `{subject}` or `{detail}`: there the entity rule turns it into a placeholder (R-SAN-3). Only a file the privacy check clears keeps it in the name (R-SAN-10). Confirming it against the web is the M6 final check's job (R-NAME-10). The committed prompts carry generic wording for this; the human's own wording goes in `prompts/local/` (R-CLS-8). Like every prompt change, it ships with an `eval/` run and the `gpu` tier.
- **R-CAP-5** **Visual fields: what's actually in the picture (M5; DOC-027.D3).** Both caption prompts also return three required fields, from what is visible and never from a name:
  - `{colors}`: the 1–3 main colors of the picture (e.g. `teal_gold`);
  - `{clothing}`: the main clothing or outfit, or the main object when there is no figure (e.g. `white_kimono`, `glass_side_panel`);
  - `{setting}`: the environment or background (e.g. `night_sky`, `beach`, `plain_background`).

  None of them may be a generic word such as "person", "image", "picture" or "background" on its own. They pass the full sanitize like every caption field (CAP-001.D1), **with a second look when the `entity` model tags a group (DOC-030.D1)**, because it can tag plain words standing together as one name:
  1. The `literal` and `regex` rules run over the whole field first. A placeholder they leave is never sent to the `entity` model.
  2. The `entity` model sees the remaining words of the field in one call. A word it doesn't tag is kept.
  3. When it tags two or more words, as one span or as several, each tagged word is asked again alone. A word tagged alone is replaced as usual, and the others stay. When it tags only one word, that word is replaced with no second question.

  (Synthetic: `teal gold` may come back tagged whole, while neither word is tagged alone, so both stay.) The keep list (R-SAN-9) applies to both calls, a failed call fails closed as before, and `sanitize_log` records only the final replacements. `subject`, `detail` and `caption` keep the single check. R-SAN-12's descriptive words are kept in every field. **Accepted gap (DOC-030.D2):** a multi-word name that the caption model wrongly puts in one of these fields stays if no word of it is tagged alone. **A single plain word can also be tagged alone (accepted, DOC-031.D3):** the model can take a lone word for a name, and the word is then replaced, unless R-SAN-12 keeps it. R-NAME-14 uses these fields to fill a name that has too few informative words. They ship with the new caption prompt versions (`caption_*_v3`; `caption_*_v4` since DOC-035.D5 changes the `{reference}` wording only), with an `eval/` run and the `gpu` tier.

### 4.5 Retrieve (RAG before web)

- **R-RAG-1** Query local pgvector first: the image vector (SigLIP) plus a text vector (caption + tags, `bge-m3`), top-k=5 each, union, rerank.
- **R-RAG-2** The judge (text LLM) returns `MATCH <id>`, `NO_MATCH` or `AMBIGUOUS`, plus a one-line reason. A `MATCH` below `rag.min_similarity` (image 0.80, text 0.75) is downgraded to `AMBIGUOUS`.
- **R-RAG-3** `MATCH` → fill `{reference}` and increment `hit_count`. `AMBIGUOUS` → fill it and set `needs_review = true, review_reason = ambiguous_reference`. `NO_MATCH` → web branch.
- **R-RAG-4** The web branch is a text query only. Backends: `searxng` (default), `brave`, or `claude` (only valid when `sanitizer.backend: claude`). The judge re-reads the results, and only a `MATCH` is ingested.
- **R-RAG-5** Adult branch: `rag.web_for_nsfw: text_only` (default) or `false` (strictly local). Reverse image search is never used (phase 2, safe branch only).
- **R-RAG-6** Write-back: a web `MATCH` creates a `references` row (`created_from: web`, 2–3-sentence summary, source URL, both embeddings, the current image as first exemplar). A later RAG `MATCH` adds an exemplar (max 10).
- **R-RAG-7** Embedding rows record their model id and version. On a model change, embeddings are recomputed on start.
- **R-RAG-8** Gate property: a franchise resolved via the web once is resolved locally on the next image with `web_called = false`.

### 4.6 Name

- **R-NAME-1** Built-in templates: `descriptive` (default, `{reference}_{subject}_{detail|max=40}`, and from M6 `{reference}_{author}_{subject}_{detail|max=40}`: the character or franchise name, then the author, both when both are known (Q-14); an empty token renders nothing and the separators collapse; DOC-027.D4, DOC-028.D6), `reference` (`{reference|or={subject}}`), `dated` (`{date}_{subject}`), `category-seq` (`{category}_{seq:4}`), `keep-original`, `hash`. User templates come from the CLI, assignable globally or per category, with `preview --sample N`, and from M6 by condition (R-NAME-20). **Only `category-seq` numbers every file**, because the number is its point; the other built-ins carry no `{seq}` (DOC-026.D2, superseding NAME-005's always-kept number for them).
- **R-NAME-2** Tokens: `{subject} {detail} {caption} {tags} {colors} {clothing} {setting} {reference} {date} {time} {year} {format} {topic} {category} {animated} {branch} {ext} {original_sanitized} {short_hash} {seq[:width]}`, and from M6 `{author} {source} {source_id} {title}` (R-NAME-20).
  - `{category}` = `{topic}_{format}`, or `{format}` when there is no topic.
  - `{animated}` renders `animated` or nothing.
  - Filters: `|title`, `|max=N`, `|or=<fallback>`.
  - **`|max=N` ends at the end of a phrase (DOC-034.D4).** Phrases are the parts of the value between commas or semicolons. Whole phrases are added while they fit in N characters, separators included, here and in the 1.5 × N limit. The phrase that crosses N is kept whole when the total stays within 1.5 × N, and left out otherwise. When the first phrase alone is longer than 1.5 × N, the value is cut there at a word boundary. A value that fits in N is unchanged. (Synthetic, `max=20`: `teal poncho, holding a zorp lamp` → `teal poncho`; `teal poncho, zorp lamp` → both phrases.)
- **R-NAME-3** `{date}`/`{time}`/`{year}` come from EXIF `DateTimeOriginal` if kept, else the source mtime captured at ingest.
- **R-NAME-4** Adult files use **the category's own template**, the same as safe files. `naming.nsfw_template` is an optional override and is **unset by default**.
- **R-NAME-5** Normalize: lowercase, ASCII-fold, replace non-`[a-z0-9]` with `_`, collapse repeats, cap the stem at 120 chars. Then re-run the sanitize rules on the result: all of them on everything except the numbers the node generates (`{seq}` and a collision suffix), which only the deterministic rules check (R-SAN-7), a cleared file's `{reference}` (R-SAN-10), and from M6 an author or source on the human's `known` or `allow` list (R-NAME-18). Then drop placeholder words and repeated generic words (R-NAME-9), and fill a name that is too thin (R-NAME-14).
- **R-NAME-6** **No number unless the name is taken (DOC-026.D2).** Collisions are checked in the target folder: the names already there in `results/` plus the run's earlier proposals, compared case-insensitively (NTFS). The first file keeps the bare name; the next ones get `_002`, `_003`, … in arrival order, so `name`, `name_002`, `name_003`. A template that carries its own `{seq}` (`category-seq`, or a user template) increments that number instead, as before. A re-run or `reclassify` of a file never collides with its own earlier proposal: that proposal is dropped from the taken names before the file is named again. Never overwrite.
- **R-NAME-9** **Placeholders never carry a name, a generic word appears at most once, and a name never starts or ends with a joining word (DOC-026.D1, amended by DOC-027.D2 and DOC-031.D2).** After the R-NAME-5 re-check:
  - **Placeholder words are dropped entirely**: the words the sanitize rules write in place of a redaction (e.g. the entity rule's `person`, `location`, `org`), read from the loaded rules. A placeholder says only that something was removed, so it never describes the picture.
  - **The human's generic words appear at most once**: for the list `naming.generic_words` in `config.yaml` (empty by default), every later occurrence is dropped and the first kept.
  - **A name never starts or ends with a joining word (M5; DOC-031.D2).** The words on `naming.joining_words` (default: a, an, and, at, by, for, from, in, of, on, or, the, to, with) are dropped from the start and the end of the name, repeatedly, until a word that isn't on the list is reached. A joining word inside the name stays. The start and the end are those of the name's own text: the `nsfw_` prefix and generated numbers (`{seq}`, a collision suffix) are passed over and kept. **Only file-derived words are dropped.** The words of `{reference}` (and from M6 `{author}`, `{source}` and `{title}`) and a template's own fixed text are kept and stop the trim, so a title such as a synthetic `the_zorp` stays whole. **The trim is the last step of R-NAME-9**, after the placeholders and repeated generic words are dropped, so a dropped placeholder can't leave a joining word at an end. It therefore runs before the R-NAME-14 count, so a dropped word never counts as informative, and again when the filled name passes R-NAME-9. An empty list turns it off. (Synthetic: `in_zorp_with_quib_of_person` → `zorp_with_quib`.)

  The separators collapse again (synthetic: `person_zorp_location_quib_person` → `zorp_quib`). Only whole `_`-separated words match. Dropping words removes text and adds none, so it needs no new `entity` pass; the `literal` and `regex` rules run once more on the shorter name, because a drop can bring two words together (NAME-007.D6). R-NAME-14 then fills a name left too thin, and the collision check (R-NAME-6) runs on the final name.
- **R-NAME-8** Adult files get `naming.nsfw_prefix` (default `nsfw_`) prepended to the rendered stem, e.g. `nsfw_zelda_link_horseback.png`. It is configurable, and an empty string disables it. It is applied before the 120-char cap and counts toward it.
- **R-NAME-7** From M5, `{reference}` is the caption's fictional reference on a file the privacy check clears (R-SAN-10), and empty otherwise. From M6, a confirmed `references` row wins over it (R-RAG-2). A built-in template that uses it must either declare an `|or=` fallback or let it render nothing (`descriptive`, R-NAME-1).
- **R-NAME-14** **Every name carries at least 3 informative words (M5; DOC-027.D3).** An informative word is a whole `_`-separated word with at least 2 letters that isn't a placeholder, isn't on `naming.generic_words` or `naming.camera_words`, isn't the `nsfw_` prefix and isn't a generated number. A word made only of digits, or mostly digits with at most one letter (e.g. `2022`, `0001`, `p1`), is never informative. When the name left by R-NAME-9 has fewer than `naming.min_informative_words` (`3`):
  1. **Visual fields first.** Append the caption's `{clothing}`, then `{setting}`, then `{colors}` (R-CAP-5; the order is DOC-031.D1's), skipping any word the name already holds, and stop after the field that brings it to enough. Colors come last because they say the least about a picture on their own.
  2. **Then the original name.** If it is still short, append the first `naming.original_fallback_chars` (`15`) characters of `original_sanitized`'s stem, without its extension, on every file, cleared or not. The characters are counted after normalizing (R-NAME-5). The cut is moved back to the last whole word, unless the first word alone is longer, in which case it is cut at 15 characters.
  3. **Then the usual path.** The appended text passes the R-NAME-5 re-check and R-NAME-9 again, like any file-derived text, **with the full `entity` rule** (DOC-027.D7). The one exception is R-SAN-12: a listed descriptive word from the visual fields stays, and a word from the original name gets no exception (DOC-035.D1). **The `entity` model sees the appended words one word per call (DOC-029.D1).** A "word" is a `_`-separated word of the appended text. A multi-word field is checked word by word but appended whole (NAME-008.D5). No appended word is ever joined to another, or to the words already in the name, because the model can tag a joined run as one name and wipe every word in it. (Synthetic: `zorp_teal_poncho` sent as one run may come back tagged whole, while `teal` sent alone doesn't.) A tagged word is replaced as usual and then dropped by R-NAME-9, and the informative count is taken after that. The name's own file-derived words keep the joined check, and the `literal` and `regex` rules still run over the whole name. **Accepted gap (DOC-029.D2):** a multi-word name split across appended words, or across the join with the name's own words, is checked only word by word. Every appended word has already passed the full sanitize in context: the visual fields as caption fields (R-CAP-5, with its own accepted gap, DOC-030.D2), and the original-name words in `original_sanitized` (R-SAN-3). A name that is still short after this is kept as it is, with `needs_review = true` and `review_reason = thin_name`.

  This applies to `descriptive`, `reference`, `dated` and user templates. It doesn't apply to `category-seq`, `keep-original` or `hash`, whose content is the point of choosing them. (Synthetic: a thin `zorp` with colors `teal_gold` and clothing `white_kimono` becomes `zorp_white_kimono`.)

**Final check (M6; DOC-026.D3).** A last pass reviews each proposed name and tries to make it more accurate, using Claude or the local VLM and, where it helps, a web search.

- **R-NAME-10** **What it does.** The `final_check` node runs after `name` on every eligible file (R-NAME-11). It reads the caption, the tags and the proposed name, and may look at the sanitized working copy when its model runs locally. When the name is **too generic** (R-NAME-14 had to fill it, or it is still under `naming.min_informative_words` informative words) or the image shows a character, franchise, product or artwork, it searches the web for the character or element and proposes a better `{subject}`/`{detail}` or a `{reference}`. The new name is rendered through the whole naming path again (R-NAME-5, R-NAME-9, R-NAME-6), so it passes the same sanitize re-check, with one exception for confirmed names (R-SAN-7, Q-11). It returns `KEEP` or `RENAME` with a reason code from a fixed list, written to `check_log`; the model's own wording is never stored. A failed or unparsable answer keeps the proposed name and logs `FAILED`/`call_failed`: the check never blocks a file. **Every file that reaches the node moves to `checked`**, including a skipped one (R-NAME-11) and one with no backend available, each with a `SKIPPED` row, so a resumed run selects files by status correctly.
- **R-NAME-11** **What it never sees.**
  - **Adult files are skipped** (`branch = nsfw`) for now, because the search sends text outside the box (C-14). `final_check.nsfw: skip` is the only value built; `local_only` (the check runs on a local model with no web search) is reserved and fails fast with a message naming the key until a milestone specifies it, likely with the M8 UI.
  - **Files that may hold personal data are skipped, erring on the side of flagging (Q-10, DOC-026.D6).** There is no strict personal-data check yet, so anything that could be personal data counts, in the spirit of the NSFW `traces` floor (R-CLS-1). A file is skipped when any of these holds:
    - `has_sensitive_text = true` (R-SAN-5);
    - a `literal` or `regex` rule (the human's own list of personal values) redacted something in the file's name or path, per `sanitize_log`;
    - the VLM's **personal-data flag** is true: the `personal_data` field of the M5 privacy check (R-SAN-10, `prompts/privacy_v1.md`; DOC-027.D5 folded DOC-026.D6's separate call into it). It is a required boolean, true when the picture shows **anything that could be** personal data, even slightly: a readable name, handle, address, phone number, email, account or chat screen, an ID, card or other document, a licence plate, or a real person's face. From M6, `privacy_v3` leaves out faces and an artwork's own signature or artist handle (R-SAN-11). It is stored in `files.personal_data` and set conservatively: when unsure, or when the call fails, true. It runs on every file in the classify node, because the fictional-name exception needs it too. Being its own call, it leaves the classify and NSFW prompts and their schemas unchanged, so gate 3 isn't affected.
    - `real_face` isn't `none` (R-SAN-10). This stays stricter than the clearing, because the check's text leaves the box.

    An `entity` hit alone doesn't skip a file, because it mostly catches character and franchise names, the case the check is for.
  - **Real people are skipped** (topic `people`): the check identifies characters and things, never a person (DOC-026.D6).
  - **No pixels leave the box, ever** (P-3, R-SAN-4). The web search is a text query through the web branch's backends (R-RAG-4: `searxng` by default; `brave`/`claude` only through the egress override, R-RUN-2). The query text is built only from the caption, the tags and the proposed name, and it passes the `literal`, `regex` and `entity` rules again before it leaves. **Words exempt from the `entity` rule never leave** (DOC-027.D8): a cleared file's `{reference}` words (R-SAN-10) are withheld from the query and from every `claude` call, and those calls see only text that passed the full re-check, with no exception. Reverse image search stays out of scope (§1).
- **R-NAME-12** **The model: Claude first, then the local VLM (Q-9, DOC-026.D8).** `final_check.backends` is an ordered list, `[claude, local]` by default, and the check uses the first one available at the start of a run:
  - **`claude`** (the Anthropic API, through a client in `classifier/models/`): available when the egress override is up (R-RUN-2) and the local `.env` sets `ANTHROPIC_API_KEY` (git-ignored; `.env.example` gets the empty key with the build task). It receives **text only**, never pixels: the caption, the tags and the proposed name, and **all of it passes the `literal`, `regex` and `entity` rules first** (R-SAN-4), like the web query, with the exempt words withheld (R-NAME-11). The model id is `final_check.claude_model`, which **the human sets**; no agent picks it.
  - **`local`**: the VLM already used for classify and captions (`models.vlm_safe`), through Ollama, with its own final-check prompt. It may look at the sanitized working copy. It runs as its own per-stage batch, so R-MOD-1's single resident model holds.

  - **Spend cap ($100, the human, 2026-12-14; DOC-026.D9).** Every Claude API call the app makes records its input and output tokens and its cost in USD on the ledger (`api_usage`: time, caller, model id, tokens, cost; no prompt or answer text). The cost uses `final_check.claude_price_usd_per_mtok` (input and output, set by the human with the model id). Before each call the client checks the running total against `final_check.max_spend_usd` (`100`); a call that would pass it is not made, and the check falls through to `local` for the rest of the run, with one warning naming the key. With the price unset, `claude` counts as unavailable, so the cap is never unenforced. The account's own spend limit in the Claude Console is the hard backstop and is the human's to set; this cap stops the app before it.
  - **Live tests have their own limit.** The `remote` test tier (CLAUDE.md §3) runs against a desk's throwaway `db-test`, so its spend is **not** counted in `api_usage`. Each run caps itself at `final_check.test_max_spend_usd` (default `1`) and stops at the cap. The Console's account limit is the shared backstop for the app and the tests together.
  - **The key (DOC-026.D9).** `ANTHROPIC_API_KEY` is set in the main checkout's `.env` (the human, 2026-12-14), so the M6 build and its live tests can use it. It is read only by the Claude client, never logged or printed, and `make init` copies it to the desks with the rest of `.env`. It reaches the `app` container only with the egress override, and a `test` container only for `make test-remote`; every other test run gets no key.

  The backend used is recorded per file in `check_log`. With no backend available, the check is skipped (`SKIPPED`/`no_backend`) and names stay as proposed.
- **R-NAME-13** **Write-back.** A confirmed identification goes through the judge (R-RAG-2) and is written back as a `references` row like a web `MATCH` (R-RAG-6), so the next image of the same character resolves locally (R-RAG-8).

**Attribution: who made it and where it comes from (DOC-028).** The face check decides whether a character's or person's name may go in a name (R-SAN-10). Attribution is a separate job: it records **the author** (an artist, photographer or studio) and **the source** (a site, account, game or publisher) of every image it can, from every clue it can find. The goal is a sorter that works this out by itself, so a name says at a glance what the image is, even for an original character with no name. The human controls the result: what is named, what is looked up outside the box, and which images get which template.

- **R-NAME-15** **The record (M6; DOC-028.D1).** The `attribute` node writes one `attributions` row per file it processes (§5): `author`, `source`, `source_id` (e.g. a post or work number), `title` (the work's own title, when the picture shows one), the `evidence` kinds that support them, a `confidence`, and an `author_reference_id`. All are null when nothing is found.
  - **Local only (DOC-028.D9).** The values may come from the file's name or metadata, so this table is a named exception in CLAUDE.md. It is never logged, committed, or sent off the box except as the lookup R-NAME-19 allows. The local UI may show it.
  - **Resuming.** The node adds no `files.status` value. A captioned file with no row is processed, and one with a row is skipped. `reclassify` replaces the row.
  - **Confidence.** `high`: a `known` entry, a strong file-name pattern, a confirmed lookup, or two kinds of evidence that agree. `medium`: one legible signature, handle or site mark, or metadata alone. `low`: a weaker file-name match or a logo alone.
- **R-NAME-16** **Clues from the file (M6; DOC-028.D2).** The `attribute` node reads both from `source_path` (read-only) when it runs, so a resumed run has them too. They are held in memory for that file only and never stored as read.
  - **File-name patterns.** `attribution.filename_patterns` is an ordered list of regular expressions with named groups (`author`, `source`, `source_id`, `title`), matched against the original name's stem. It covers common download names (a site and a post number, `by_<author>`, `@<handle>`, `<author>_art`). The committed list is generic. The human's own patterns go in a git-ignored file (`attribution.local_patterns_file`), with only its `*.example*` counterpart committed. A full match of a pattern that names a site and an ID is **strong** evidence.
  - **Metadata.** EXIF `Artist` and `Copyright`, XMP `dc:creator`, `dc:rights` and `dc:source`, and IPTC `By-line`, when `attribution.read_metadata: true` (the default).
- **R-NAME-17** **The clue pass: the local VLM reads the picture (M6; DOC-028.D3).** One dedicated call per file in the `attribute` node (the branch's own caption model, `models.vlm_safe` or `models.vlm_nsfw`; its own prompt `prompts/clues_v1.md`; temperature 0). It **receives the image only**, like the privacy check, and returns any visible text or mark that could identify the work:
  - `title`: a title or caption written on the picture;
  - `signature`: a signature or watermark;
  - `handles`: account handles (e.g. `@name`);
  - `sites`: site names or URLs;
  - `logos`: logos of a game, series, studio or publisher.

  Each field is empty when nothing is legible. The model never guesses from style. The answers feed R-NAME-18; their raw text is never stored or copied into a name (R-SAN-5). It is on by default because finding the author without the human's help is its purpose; `attribution.clue_pass: false` turns it off. The prompt ships with a **visual eval**: synthetic pictures with drawn titles, signatures, handles, site marks and logos, plus decoys with none, measured for recall and for invented clues. It runs with the `gpu` tier, like every prompt (CLAUDE.md §3).
- **R-NAME-18** **Deciding the author and source, and the privacy split (M6; DOC-028.D4).** The node combines the clues from R-NAME-16, R-NAME-17 and the human's lists (R-NAME-19), strongest first: a `known` entry, a strong file-name pattern, a legible signature or handle, metadata, a weaker file-name match. Every value passes the `literal` and `regex` rules (R-SAN-4), and the human's `block` list always wins.
  - **In a name, on every file:** an author or source passes the full `entity` rule like any other word, **unless it is on the human's `known` or `allow` list**. So a private person's name found in metadata is recorded locally but redacted from the name, while handles usually pass (DOC-028.D9).
  - **On a cleared file** (R-SAN-10), any evidence counts.
  - **On a file that isn't cleared**, only the lists or a strong file-name pattern count, because a photo's metadata author is often the camera owner. Nothing is looked up outside the box.
  - **On a file flagged `personal_data` or with topic `people`**, only the lists count.
  - **`title`** passes the full `entity` rule on every file, and `{title}` is empty on a file that isn't cleared.

  A low-confidence author is recorded but not used in names unless a rule asks for it (R-NAME-20).
- **R-NAME-19** **Lookup and the human's lists (M6; DOC-028.D5).**
  - **Lookup.** The node first checks the local `references` rows of kind `author` or `source`, matching names and aliases. Only when none matches does it search the web, and only for a file that is cleared, isn't adult, and isn't skipped by R-NAME-11. The judge confirms (R-RAG-2), and the result is written back as a `references` row (`created_from: web`; R-RAG-6), so the next image resolves locally (R-RAG-8).
  - **What may leave the box:** only a handle-shaped word (no spaces), or a site name plus a post ID. It must first pass the `literal`, `regex` and `entity` rules; an entry on the `known` or `allow` list skips only the `entity` rule. No caption, tags, name or other file text goes with it, and never pixels. This is the one exception to R-NAME-11's withholding (DOC-027.D8), which also covers author and source words in every other outbound text.
  - **Where it may go,** `attribution.web_lookup`:
    - `searxng` (the default, the human's choice, 2026-12-15): only the local SearXNG proxy, which forwards the query text (C-14);
    - `any`: also the opt-in `brave` and `claude` backends, through the egress override (R-RUN-2);
    - `off`: nothing leaves the box.
  - **Adult files** (Q-13): `attribution.nsfw_lookup: off` is the only value built. `on` is reserved and fails fast until a milestone specifies it. Adult files still get local attribution.
  - **The human's lists** live in the git-ignored `sanitize.yaml` under `attribution:`. `sanitize.example.yaml` shows the keys with placeholders. Like every rule value, the entries are never logged or committed, and are sent nowhere except as the lookup query they allow (R-SAN-6, R-SAN-9).
    - `block`: never named, never looked up, never stored. It is treated as a `literal` value.
    - `allow`: may be named on any file, and may be looked up under `web_lookup`'s setting. It never widens where a lookup goes (DOC-028.D15).
    - `known`: authors and sources the human already knows, each with a display name and aliases. They are seeded as `references` rows (`created_from: manual`) and resolve with no lookup.
  - **Precedence:** `block` first, then `web_lookup: off`, then `allow` and `known`. `off` always wins over `allow`. Entries match case-insensitively after ASCII-folding, without a leading `@`, and include their aliases.
  - **Every author and source the sorter finds is listed for review.** The human can confirm, rename, merge aliases or block it, with the `refs` CLI (M6) and the UI (M8). Finding comes first, control second.
- **R-NAME-20** **Naming by condition (M6; DOC-028.D6).** `naming.rules` is an ordered list of `{when, template}` entries, and the first match wins. It is checked before the template assignments; without a match, those apply (R-NAME-1, R-NAME-4). All keys of one `when` must hold, and an unknown key fails at load:
  - `author`, `source`: `present`, `absent`, `known`, or one entry's name;
  - `min_confidence`: `low`, `medium` or `high`, in that order;
  - `topic`, `format`, `branch` (`safe`/`nsfw`);
  - `cleared`: `true` or `false`.

  A rule that names a particular author or source goes in `sanitize.yaml` under `attribution.rules` (same form, checked first), so no real name is committed. Synthetic examples: `{when: {author: known}, template: "{author}_{reference|or={subject}}_{detail|max=30}"}`, and `{when: {source: present, topic: art}, template: "{source}_{author}_{subject}"}`. The tokens `{author}`, `{source}`, `{source_id}` and `{title}` also work in user templates and in `folders.layout` with an `|or=` fallback, for per-author folders. Every rule's output still goes through R-NAME-5 to R-NAME-14 and R-NAME-6.
  - **The author in `descriptive`** is a setting, `attribution.names`: `with_reference` (the default: character and author both; Q-14), `fallback` (the author only when there is no character) or `off`. It doesn't affect a user template or a rule that uses `{author}`.
- **R-NAME-21** **Later options.**
  - **Writing the record into the copy (M7, off by default; DOC-028.D7).** With `attribution.write_metadata: true`, the copy in `results/` gets XMP `dc:creator` and `dc:source` from the record. Nothing else is written back (R-SAN-8).
  - **Sending images off the box (future, unscheduled milestone; DOC-028.D8, D13).** The human wants an option to send an image to an outside service, such as an external AI, to work out what it shows, its author or its source. `external.send_images` is one switch for every such use, separate from `people.privacy` and `attribution.web_lookup`: neither can turn it on. **It isn't built and stays disabled:** it only accepts `off`, any other value fails fast, and no pixels leave the box (P-3, R-SAN-4; CLAUDE.md). Building it takes its own milestone and the human's rule change to P-3 and CLAUDE.md. That plan must settle which services, which files are eligible (adult files and files flagged `personal_data` included), whether each run asks first, and which descriptive fields may go with the image to help identify it (Q-15). **Real faces are the user's choice (DOC-031.D5):** the option must let a user send pictures with a real face for review, and only while `people.privacy` is `off`. With it `on`, the default, no picture with a real face is ever sent. The descriptive fields would be a named allow-list, sent as text that passed every sanitize rule. Location, dates, device and owner fields and the original file name never go, and the image itself stays metadata-stripped.

### 4.7 File operations

- **R-FOP-1** Sequence per file:
  1. Read the source, without modifying it, and copy it to `<results_root>/.work/<source_hash>.<ext>`.
  2. Sanitize, classify and name the copy.
  3. Atomically rename it into `<results_root>/[Adult/]<Topic|General>/<Format>[/Animated]/<name>`, or `[Adult/]Unsorted/<name>` (R-CLS-5).
  4. Verify size and `output_hash` (SHA-256 of the sanitized copy).
  5. Set the ledger status to `filed`.

  The source is never touched.
- **R-FOP-2** If verification fails, the temp copy is discarded, the status becomes `error`, and the next run retries. A partially written result is never left in a category folder.
- **R-FOP-9** On start, the bot refuses to run if `results_root` is inside `source_root` or vice versa, because `watch` would re-ingest its own results. Category folders are created with case-insensitive collision checks, since the results drive is NTFS.
- **R-FOP-8** `source_root` is bind-mounted **read-only** (`:ro`) into `app`, so any accidental write fails at the OS level. A test asserts that the mount is read-only.
- **R-FOP-3** `.work/` is cleaned on start (except `thumbs/`).
- **R-FOP-0** Deletion is disabled unless `deletion.enabled: true`. While it is disabled, `purge-sources` and `delete` exit non-zero with a message naming the config key, and `--dry-run` still works for listing.
- **R-FOP-4** `purge-sources --older-than 30d [--dry-run]`: deletes an original in `source_root` only if re-hashing it matches the ledger `source_hash` **and** its result exists with a matching `output_hash`. It requires `deletion.enabled: true` **and** the override `docker-compose.purge.yml`, which remounts the source read-write for that one command. It lists the files, asks for confirmation, writes to `deletions`, and refuses while a run holds the run lock (R-API-6).
- **R-FOP-5** `delete <hash|path> [--with-source]`: removes one result and marks the ledger row `deleted`. `--with-source` has the same preconditions as R-FOP-4.
- **R-FOP-6** `sort`, `watch`, `dry-run` and `reclassify` contain no delete code path. This is enforced by the Reviewer and a test that greps for unlink/remove calls outside `fileops/delete.py`. Cleanup of `.work/` temp files is the only exception, in `fileops/copy_move.py`.
- **R-FOP-7** `watch` uses watchdog on `source_root` (recursive), debounced 2 s. File-change events from Windows bind mounts don't reach Linux containers, so `watch.polling: auto` uses the polling observer whenever `source_root` is a Windows bind mount (always, on this host). `reclassify --from <format|topic>` re-runs classify → fileops on existing **results** and moves them between result folders. Sources are untouched.

### 4.8 Status UI and API

- **R-API-1** FastAPI is served by `classifier serve`, reachable from the host only on `127.0.0.1:8000`, through the localhost-only `ui-proxy` (RUN-019). No auth in the MVP.
- **R-API-2** Read: `GET /api/status` (run state, counts per status and category, imgs/min, VRAM, loaded model, last error), `GET /api/events` (SSE), and `GET /api/files?status=&format=&topic=&needs_review=&page=`.
- **R-API-3** Write (M8): `POST /api/files/{hash}/assign` (body: `format`, `topic`; either may be omitted), `POST /api/files/{hash}/rerun`, `POST /api/run/{action}` with `action ∈ {sort, pause, resume}`.
- **R-API-4** Every write calls the same graph nodes as the CLI. The UI never calls models.
- **R-API-5** UI: one `ui/index.html` plus a small **`ui/app.js` written in the repo**, with **no third-party library**, no CDN and no build step (DOC-016; RUN-021 cancelled). `app.js` loads the server-rendered fragments with `fetch()` and refreshes them on each `/api/events` message. The dashboard shows a run banner, a topic × format count grid (safe vs adult), the last 20 filed files, and errors with retry. The review queue shows unsorted and `needs_review` files with the VLM's answers (format, topic, NSFW level, `traces`, the Falconsai cross-check flag) and the review reason; the judge's reason joins in M6. **Adult thumbnails are blurred by default**, with click-to-reveal per image. Thumbnails come only from the sanitized working copy, and the report embeds none (C-31).
  - **Until M7 (API-001.D1):** a dry run files nothing, so the dashboard shows the latest 20 rows, labelled "latest".
  - **Until M8 (API-001.D2):** errors are shown without a retry button, because retry is a write.
- **R-API-6** Run state lives in a `runs` table, plus a Postgres advisory lock held by `sort`, `watch`, `reclassify` and `dry-run` (PIPE-002.D1).
- **R-API-7** `classifier report [--out report.html]` produces self-contained HTML from the same JSON as the API.
- **R-API-8** No deletion in the UI.

## 5. Data model (Postgres 16 + pgvector)

**Tables:** `categories` (with `axis ∈ {format, topic}`, `folder`, `min_score`, `branch`, `parent_id`, `description`: one line of at most 200 characters, seeded for the defaults, null for a user category added before DB-006; R-CLS-7), `category_prompts`, `naming_templates`, `template_assignments`, `files` (ledger), `sanitize_log`, `references`, `reference_embeddings`, `retrieval_log`, `attributions` (M6: `source_hash` (PK), `author`, `source`, `source_id`, `title`, `evidence[]` ⊆ {`filename_pattern`, `metadata`, `signature`, `handle`, `site`, `logo`, `known_list`, `web`, `manual`}, `confidence ∈ {high, medium, low}`, `author_reference_id`, `updated_at`; local only, R-NAME-15), `api_usage` (M6: one row per Claude API call, tokens and cost only, for the spend cap; R-NAME-12), `check_log` (M6: one row per file that reaches `final_check`, `source_hash, verdict ∈ {KEEP, RENAME, SKIPPED, FAILED}, reason_code, backend, web_called, model_id`; `reason_code` is a fixed code (`too_generic`, `identified`, `no_change`, `author_identified`, `skipped_nsfw`, `skipped_personal_data`, `skipped_people`, `no_backend`, `budget`, `call_failed`), never model text; hashes and codes only; R-NAME-10), `deletions`, `runs`, `schema_version` (Alembic).

**`files` key columns:** `source_hash` (PK), `short_hash`, `source_path`, `duplicate_paths[]`, `source_mtime`, `ext`, `image_vec vector(1152)` (the SigLIP image embedding of the sanitized copy, written by classify and reused by `reclassify` and M6; CLS-002.D10), `status`, `branch`, `nsfw_level` (`safe | suggestive | nudity | explicit`, the VLM's raw scale-A level; R-CLS-1, DB-004), `nsfw_traces` (boolean, the NSFW call's `traces` answer; null when not rated; R-CLS-1, DB-006), `nsfw_score` (Falconsai's score, now the cross-check; CLS-004.D5), `animated`, `format`, `topic`, `format_scores`, `topic_scores` (jsonb, top-k each; SigLIP-era, and not written on the VLM path, which has no scores), `caption` (jsonb), `prompt_version`, `reference_id`, `template`, `proposed_path`, `output_path`, `output_hash`, `needs_review`, `review_reason`, `has_sensitive_text`, `personal_data` (from M5: the privacy check's conservative personal-data flag, R-SAN-10, R-NAME-11), `real_face` (from M5: `none | real | identifiable`, the privacy check's face answer, R-SAN-10), `privacy_prompt_version` (from M5, R-SAN-10), `error`, timestamps. `source_path` and `duplicate_paths` hold the container path (`/source/...`) for good, because every later step finds the original through them; no model receives them, and the API and UI (M4) never show them, only the sanitized name and hashes (ING-001.D2).

**`files.status` enum:** `queued → sanitized → classified → captioned → resolved → named → checked (M6) → proposed | filed`, plus `skipped`, `error` and `deleted`. "Unsorted" is the fallback **format**, not a status. A missing topic is `topic = null`. Review is the `needs_review` flag with a `review_reason ∈ {unsorted, ambiguous_reference, nsfw_disagreement, thin_name}` (`nsfw_disagreement`: R-CLS-1's Falconsai cross-check; `thin_name`: R-NAME-14).

**`references`:** `id, name, kind ∈ {character, franchise, product, artwork, place, person-public, author, source}, aliases[], summary, source_url, confidence, created_from ∈ {seed, web, manual}, hit_count`.

**`reference_embeddings`:** `reference_id, image_vec vector(1152)` (SigLIP so400m), `text_vec vector(1024)` (bge-m3), `exemplar_hash, model_id, model_version`.

## 6. Configuration (`config.yaml`, corrected)

```yaml
paths:                               # container paths; host paths come from .env (SOURCE_ROOT, RESULTS_ROOT)
  source_root: /source               # READ-ONLY bind mount; watched; never written to
  results_root: /results             # category tree, Adult/, .work/, reports/
folders:
  auto_create: true
  layout: "{topic}/{format}"         # CLS-001.D2; topic folder first
  no_topic: General                  # folder used when the topic is `none` (R-CLS-3a)
  animated_subfolder: false          # true → …/<Format>/Animated/ (R-ING-9)
models:
  classifier: google/siglip-so400m-patch14-384
  nsfw: Falconsai/nsfw_image_detection
  vlm_safe: qwen3-vl:8b-instruct     # classify + NSFW level (CLS-004.D8); the instruct build: no thinking mode
  vlm_nsfw: qwen3-vl:8b-instruct    # adult captions; the classifier model, with its own caption prompt (Q-1, the human, 2026-11-15)
  text_llm: qwen3-vl:8b              # sanitizer, judge; moves to qwen3-vl:8b-instruct once gate 2 passes on it (SAN-004)
  text_embed: bge-m3
classify:                            # SigLIP-era scoring keys: ignored on the VLM path (CLS-004.D7)
  score: sigmoid                     # sigmoid | cosine
  format:                            # required axis (R-CLS-3)
    default_min_score: null
    margin: 0.05
  topic:                             # optional axis (R-CLS-3a)
    default_min_score: null
    margin: 0.05
nsfw:
  min_level: nudity                  # suggestive | nudity | explicit; Adult = effective VLM level >= this (R-CLS-1, CLS-004.D3)
  conservative_traces: true          # safe + traces -> suggestive, never higher (R-CLS-1, CLS-007.D3; the human's value)
  cross_check:                       # Falconsai disagreement -> needs_review, never the branch (CLS-004.D5)
    safe_above: 0.90                 # VLM says safe, Falconsai score >= this (the human's value, H3)
    adult_below: 0.10                # VLM says Adult, Falconsai score <= this (the human's value, H3)
  threshold: 0.70                    # SigLIP-era gate: ignored on the VLM path
  mode: mirror                       # mirror | separate
  root: Adult
naming:
  default_template: descriptive
  nsfw_template: null                # optional override; null = same as category
  nsfw_prefix: "nsfw_"                # prepended to every adult name; "" disables
  max_len: 120
  generic_words: []                  # appear at most once per name; the sanitizer's placeholder words are dropped (R-NAME-9)
  joining_words: [a, an, and, at, by, for, from, in, of, "on", or, the, to, with]   # dropped from the start and end of a name; [] = off (R-NAME-9); "on" quoted, else YAML reads true
  min_informative_words: 3           # a thinner name is filled from the visual fields, then the original name (R-NAME-14)
  original_fallback_chars: 15        # how much of the sanitized original name the fill may append (R-NAME-14)
  camera_words: [img, dsc, dscn, dcim, pxl, mvimg, vid, screenshot, photo, image]   # camera-style stem words, never informative (R-NAME-14)
  fictional_names: true              # a file the privacy check clears keeps its fictional {reference} (R-SAN-10); false = off
  rules: []                          # ordered {when: …, template: …}; first match wins, else the category template (R-NAME-20)
external:
  send_images: off                   # reserved for a future milestone; only `off` is accepted: no pixels leave the box (R-NAME-21, Q-15)
people:                              # M6 (R-SAN-11); real human faces only
  privacy: on                        # on = a recognizable real face is never identified | off (reserved; fails fast until specified; Q-16)
attribution:                         # M6; DOC-028 (R-NAME-15 to R-NAME-21); the block/allow/known lists live in the git-ignored sanitize.yaml
  names: with_reference              # author in `descriptive`: with_reference (character and author) | fallback (author only without a character) | off
  filename_patterns: [...]           # generic committed patterns with named groups author/source/source_id/title (R-NAME-16)
  local_patterns_file: null          # the human's own patterns, git-ignored; only an *.example* is committed
  read_metadata: true                # EXIF Artist/Copyright, XMP dc:creator/rights/source, IPTC By-line (R-NAME-16)
  clue_pass: true                    # the local VLM reads titles, signatures, handles, sites and logos (R-NAME-17)
  web_lookup: searxng                # searxng (default) | any (also brave/claude via egress) | off (always wins); only a handle or a site + ID leaves (R-NAME-19)
  nsfw_lookup: off                   # off | on (reserved; fails fast until specified; Q-13)
  write_metadata: false              # M7: write XMP dc:creator/dc:source into the copy (R-NAME-21)
final_check:                         # M6 (R-NAME-10 to R-NAME-13)
  backends: [claude, local]          # first available wins (R-NAME-12): claude = text only, needs the egress override + an API key; local = models.vlm_safe
  claude_model: null                 # the human sets the Claude model id; null = claude unavailable
  claude_price_usd_per_mtok: { input: null, output: null }   # set by the human with the model id; null = claude unavailable (DOC-026.D9)
  max_spend_usd: 100                 # running total of the app's Claude API spend, recorded in api_usage; the human's cap (DOC-026.D9)
  test_max_spend_usd: 1              # per-run cap for the `remote` test tier; not counted in api_usage
  web: true                          # search through rag.web_backend; text queries only
  nsfw: skip                         # skip | local_only (reserved; fails fast until specified)
rag:
  top_k: 5
  min_similarity: { image: 0.80, text: 0.75 }
  max_exemplars: 10
  web_backend: searxng               # searxng | brave | claude
  web_for_nsfw: text_only            # text_only | false
sanitizer:
  backend: local                     # local | claude
  rules_file: sanitize.yaml
  ocr: false
watch:
  debounce_s: 2
  polling: auto                      # auto = poll on Windows bind mounts (always on this host)
thumbs:
  size: 256
deletion:
  enabled: false                     # purge-sources / delete refuse unless true
api:
  host: 127.0.0.1
  port: 8000
db:
  dsn: postgresql://classifier@db/classifier
```

**Choices are settings (R-CFG-2; DOC-028.D11).** How files are sorted, moved and renamed is the user's choice. Each such behavior gets a named setting with a safe default, listed above, and from M8 the dashboard's settings page shows and changes it. A value that isn't built yet is reserved and fails fast with a message naming the key. The loader accepts `on` and `off` quoted or bare, because YAML reads a bare one as a boolean. **Not settings:** the hard rules (the read-only source, no pixels off the box, the localhost-only ports, what is never logged or committed). Deletion keeps its config-only switch and never appears in the UI (R-FOP).

**Public-repo split (R-CFG-1).**

- `sanitize.example.yaml` is committed with placeholder values. It has the plan's structure: EXIF `strip_all` plus the keep list, and `literal`, `regex` and `entity` rules (the `entity` rule with a placeholder entity keep list, R-SAN-9).
- The real `sanitize.yaml` is **git-ignored**. `make init` creates it from the example when it is missing.
- The same pattern applies to `.env.example` → `.env`, which holds `SOURCE_ROOT`, `RESULTS_ROOT` and API keys.
- `config.yaml` is committed. It contains only container paths and no personal values.

## 7. CLI (Typer: `classifier …`)

`sort` · `watch` · `dry-run [--csv]` · `reclassify --from <cat>` · `categories {list,add,edit,remove,sync-folders}` · `templates {add,set-default,assign,preview}` · `refs {add,merge,list --needs-review,forget}` · `purge-sources` · `delete` · `serve` · `report`.

## 8. Models and VRAM (RTX 5080, 16 GB)

| Role | Model | VRAM | Residency |
| --- | --- | --- | --- |
| Image vectors (`image_vec`) | SigLIP so400m-patch14-384 | ~1.5 GB | resident (PyTorch, app container) |
| NSFW cross-check | Falconsai/nsfw_image_detection | ~0.4 GB | resident (CPU fallback) |
| Classify + NSFW level, safe and adult captions (`vlm_safe`, `vlm_nsfw`) | `qwen3-vl:8b-instruct` | ~6 GB at `num_ctx` 4096 | Ollama, the one resident model |
| Judge, local sanitizer (`text_llm`) | `qwen3-vl:8b`, moving to `qwen3-vl:8b-instruct` once gate 2 passes on it (SAN-004) | 6–8 GB | Ollama, one at a time |
| Text embeddings | `bge-m3` | <1 GB | Ollama |
| Remote sanitizer (opt-in) | Claude API, text-only | 0 | — |

- **R-MOD-1** **One resident model.** `OLLAMA_MAX_LOADED_MODELS=1` on the `ollama` service (RUN-016), and `keep_alive` is set per stage, so only one 6–9 GB model is loaded at a time. Every prompt file pins the same `num_ctx` (4096), because Ollama reloads a model whenever the context size changes between calls (CLS-004.D9).
- **R-MOD-1a** **Use the instruct builds.** `qwen3-vl:8b` (the default tag) is a thinking model, and on Ollama 0.35.1 it can ignore `think: false`, spend its output budget thinking and return an empty answer. The `-instruct` build has no thinking mode. Under heavy memory pressure, Ollama 0.35.1's CUDA 13 runner can abort ("CUDA error: unknown error"); R-MOD-1's single resident model avoids that pressure.
- **R-MOD-2** `make models` pulls **both** the Ollama tags and the Hugging Face weights (SigLIP, NSFW) into volumes. At runtime the app sets `HF_HUB_OFFLINE=1`.
- **R-MOD-3** A dedicated text LLM (`qwen3:14b`) is a later split, made only if the M6 judge quality is weak.
- **Throughput:** classification is the VLM's two calls, a few seconds per image with the model warm. Already-sorted images are never reprocessed (ledger dedup by hash). SigLIP and Falconsai stay at 20–40 img/s. Captioning (1–3 s/img) comes on top in M5.

## 9. Runtime (Docker Compose)

| Service | Image | Network |
| --- | --- | --- |
| `db` | `pgvector/pgvector:pg16`, volume `pgdata` | internal only |
| `ollama` | `ollama/ollama`, `gpus: all`, volume `ollama` | egress for pulls only |
| `searxng` | `searxng/searxng`, JSON enabled | egress (it forwards queries to public engines) |
| `app` | `Dockerfile` (py3.12, torch CUDA, `gpus: all`) | internal only by default; port `127.0.0.1:8000` |
| `test` | same image, profile `test` | throwaway db, mounts `fixtures/` only; `fixtures/images/` read-only, from the main checkout in a worktree (RUN-009.D1) |

- **R-RUN-1** All host ports bind to `127.0.0.1`.
- **R-RUN-2** `app` has no internet route by default. The opt-in remote backends (`sanitizer.backend: claude`, `rag.web_backend: brave|claude`, and from M6 `claude` in `final_check.backends`) require the override file `docker-compose.egress.yml`. Without that override they fail fast with a clear error; the final check instead falls through to its next backend (R-NAME-12).
- **R-RUN-4** `app` mounts `source_root` as `:ro` and `results_root` as read-write. Only `docker-compose.purge.yml` remounts the source read-write, and only for `purge-sources`.
- **R-RUN-3** Images, Postgres data and model weights are volumes and are never baked into images. `fixtures/` is the only image folder mounted into `test`.
- **As built (RUN-001):**
  - **Networks:** `internal` has no internet route (`app`, `db`, `test`). Only `ollama` and `searxng` also join `egress`. Only `ui-proxy` also joins `ui`, so it can publish `127.0.0.1:8000` (RUN-019).
  - **Model downloads:** Hugging Face weights come through a one-off `fetch` service (profile `tools`), the only app-image container with internet.
  - **UI port:** Docker can't publish ports for internal-only containers (RUN-001.D5), so the `ui-proxy` service (a pinned nginx) publishes `127.0.0.1:8000` and forwards GET and HEAD to `app:8000`. It alone also joins the `ui` bridge network, which no other service joins (RUN-019).
  - **`test`:** has no `/source` or `/results` mount at all (RUN-001.D6).
  - **Pins:** see the RUN-001 journal.
- **R-RUN-5** The RTX 5080 is Blackwell (sm_120). The `app` image must use PyTorch wheels built for **CUDA 12.8 or newer** (`cu128`+); `cu124` builds don't support the card. The `ollama/ollama` image is pinned to a version with qwen3vl support.

### 9a. Host and workspace (Windows-native)

**Host software:**

- Windows 11, with the NVIDIA driver and **Docker Desktop**, set to use its WSL2 backend with GPU support enabled.
- WSL2 is only Docker Desktop's internal engine. There is no Linux distro to manage, and no code lives in WSL.
- Natively on Windows: git, Git Bash (ahead of `WindowsApps` on `PATH`), the GitHub CLI, Node 20+ (agent-office minimum), Claude Code, and `make` (`winget install ezwinports.make`).
- Check: `docker run --rm --gpus all nvidia/cuda:12.8.0-base-ubuntu24.04 nvidia-smi` shows the 5080.

**Workspace layout (everything together):**

```
<workspace>\file-sorter-full\     workspace root (not a git repo)
├─ Design Plan — Image Classification Bot (MVP).md   original plan (archive)
├─ agent-office\                  clone of ComeGalletas/agent-office, built from source
├─ agent-logs\<role>\             per-agent logs (C-18), local only
└─ file-sorter\                   THE project repo → public GitHub repo
```

**Workspace rules:**

- **The repo path is fixed** at `file-sorter-full\file-sorter`. agent-office normally clones projects to `<code folder>\<owner>\<repo>`. At setup step 5, add the existing clone as a floor. If agent-office can't adopt an existing clone, create a directory junction from its expected path to the fixed repo (`mklink /J <code folder>\<owner>\file-sorter <workspace>\file-sorter-full\file-sorter`). Never let it make a second clone.
- Where agent-office creates worker worktrees is verified at setup step 5 and recorded in `docs/`. Worktrees must stay on the same drive as the repo.
- No `CLAUDE.md` sits at the workspace root. The project rules live only in `file-sorter\CLAUDE.md`, so agent-office's own sessions don't inherit them.

**Windows specifics:**

- **Line endings.** `.gitattributes` holds `* text=auto eol=lf` (binary types marked `binary`). Otherwise CRLF breaks shell hooks and container entrypoints.
- **Make.** The `Makefile` sets `SHELL := bash` and requires Git Bash on `PATH`.
- **Hooks.** Claude Code hooks and git hooks are POSIX shell scripts run by Git Bash, calling `docker compose`. No hook assumes Linux-only tools.
- **Paths.** `.env` holds forward-slash Windows paths (`D:/…`), quoted because they contain spaces.
- **Docker data.** Volumes (Postgres, Ollama ~13 GB, HF weights, the CUDA image ~10 GB) live in Docker Desktop's disk image, on C: by default. To move it, change Docker Desktop → Settings → Resources → Disk image location.
- **Auto-reload.** Dev auto-reload inside containers uses polling, because bind-mount file events don't propagate.

## 10. Repository layout

```
classifier/
  cli/ graph/ models/ sanitize/ rag/ naming/ fileops/ api/ ui/ db/
prompts/            # versioned VLM / judge / sanitizer prompts
prompts/local/      # git-ignored local prompts (RUN-017); only *.example.md is committed
eval/               # labelled-sample evaluation harness; eval/data/ holds synthetic inputs
scripts/gate_1.py … gate_8.py
tests/{unit,db,integration,gpu,devtools}/  tests/recordings/  tests/conftest.py   # tiers by path (CLAUDE.md §3)
fixtures/           # fixtures/images/ is git-ignored, box-only
README.md  docs/PLAN.md (the original plan, superseded by this file)  docs/plans/{TEMPLATE,mN}.md
docs/journals/{INDEX,TEMPLATE}.md  docs/journals/<feature>_journal.md   # work IDs (CLAUDE.md §1)
config.yaml  sanitize.example.yaml  .env.example        # sanitize.yaml and .env are git-ignored
docker-compose.yml  docker-compose.egress.yml  docker-compose.purge.yml  Dockerfile  .dockerignore  Makefile  pyproject.toml  .gitattributes  .gitignore
fixtures/labels.example.csv                           # labels.csv and images/ are git-ignored
.claude/agents/{reviewer,reviewer-quick,privacy-auditor,test-runner}.md   # read-only subagents only (RUN-002.D1)
.claude/roles/{README,lead,pipeline,ml,rag,api-ui,qa}.md    # desk briefs
.claude/settings.json  .claude/settings.{lead,worker}.json   # shared + per-desk layers (RUN-002.D6)
.claude/hooks/   .githooks/pre-push                         # lint, stop tests, logs; the push gate
docker/searxng/settings.yml  scripts/{fetch_models.py,fixture_labels.py,init_local_files.sh,prune_test_projects.sh,review_route.sh,gate_1..8.py}
.github/ISSUE_TEMPLATE/task.md  .github/pull_request_template.md
.task                                                       # git-ignored per worktree: role, issue, acceptance
```

## 11. Milestones and gates

Each gate is measured by `scripts/gate_N.py` via `make gate-N`. Nothing from N+1 starts before the `mN-approved` tag exists.

| M | Scope | Gate (acceptance) |
| --- | --- | --- |
| 1 | Skeleton + ledger: compose, `files`, hashing, ingest, `dry-run` CSV | Re-running on the same folder skips 100% of files, with no new ledger rows. |
| 2 | Sanitize: EXIF strip, literal/regex, `sanitize_log`, entity rule via local LLM | 50 seeded names come out with 0 residual sensitive values. EXIF on outputs contains only the allow-list. |
| 3 | Classify: a local VLM classifies format and topic and rates the NSFW level (CLS-004; SigLIP keeps `image_vec`, Falconsai is the cross-check), default formats and topics, `<Topic>/<Format>` folders, mirror, unsorted, category CLI; **the prompts measured on the labelled fixtures** | Measured on **every real image labelled in `fixtures/labels.csv`**. A blank format or topic means the human was **undecided**: the row still runs, but isn't scored on that axis (CLS-001.D11). Targets: ≥ 80% **format** agreement on rows with a format (CLS-004.D12, amended 2026-10-18: lowered from 90%, then 85%); ≥ 80% **topic** agreement on rows with a topic (CLS-001.D5, amended); every row tagged `suggestive-negative` must stay `safe`; **every** labelled adult image is flagged and **0** safe ones, judged by NSFW level at `nsfw.min_level` (R-CLS-1); unrecognized < 10%. Rows tagged `calibration-only` in `fixtures/labels.csv` may be used for tuning but don't count toward the gate (TST-008.D2). Each criterion is judged on a single run: repeated runs of one setup give the same answers. `make gate-3` from the main checkout measures the human's own configuration: the local prompt files (R-CLS-8) and the local app database's category descriptions (R-CLS-7; TST-013.D1). **Published results (TST-008.D1):** in public, a verdict per criterion, with a percentage rounded down to a whole percent for the format, topic and unrecognized criteria only. The adult and `suggestive-negative` criteria publish a **verdict only**. No breakdown, confusion matrix or count anywhere public; per-category detail stays on the box console. |
| 4 | Status UI read-only: `/api/status`, `/api/files`, dashboard, `report` | A dry run of the whole real folder is reviewable end to end without a terminal. |
| 5 | Name: built-in and user templates, captions from both VLMs (people and characters by physical traits, R-CAP-4), collisions (no number unless taken, R-NAME-6), placeholders dropped and generic words once (R-NAME-9), at least 3 informative words from the visual fields or the original name (R-CAP-5, R-NAME-14), the privacy check and fictional names on cleared files (R-SAN-10) | 0 sensitive values in 500 names. A readability spot-check of names passes human review at G1. **For now (DOC-032):** the human reviews the names of several image sets against the images, and that review decides whether the naming works. A synthetic fill word missing from a name is reported by `make gate-5`, not a failure. |
| 6 | RAG + web: pgvector, judge, SearXNG, write-back, `refs` CLI, the final check (R-NAME-10 to R-NAME-13), attribution: file-name, metadata and clue-pass evidence, the lookup and the human's lists, and naming by condition (R-NAME-15 to R-NAME-20), the people-privacy setting and `privacy_v3` (R-SAN-11) | A franchise searched once resolves locally on the second image (`web_called = false`). |
| 7 | File ops + watch: copy → results transaction, `watch`, `purge-sources` and `delete` (disabled by default), the optional attribution metadata in copies (R-NAME-21) | Kill mid-run and restart: 0 duplicates, 0 lost files, ledger == results on disk. The source tree's checksum manifest is **byte-identical before and after** the run. With the default config, `purge-sources` and `delete` refuse. |
| 8 | UI write actions: assign, rerun, pause/resume; the settings page (R-CFG-2) and the author and source review (R-NAME-19) | Every unsorted file from the real folder is fileable from the browser, and ledger == disk. |
| — | **Future, unscheduled:** the option to send an image off the box, e.g. to an external AI (`external.send_images`; R-NAME-21; Q-15). It needs the human's rule change to P-3 and CLAUDE.md first. | Specified when the human schedules it. |

## 12. Development process (summary — operating rules are in `CLAUDE.md`)

- **Team surface.**
  - agent-office desks (one Claude Code session per desk), GitHub issues as the task queue, PRs as review. The native agent-teams fallback is dropped, because it needs tmux (DOC-003.D9).
  - **Install from the fork `https://github.com/ComeGalletas/agent-office`, cloned into `file-sorter-full\agent-office` and built from source per its README.** Do not use the plan's `curl … install.sh | bash`: the fork's `install.sh` hard-codes `REPO="AgentSystemLabs/agent-office"` and downloads upstream release tarballs, and the fork publishes no releases. As of 2026-10-05 the fork is identical to upstream `main`. Once it diverges, only a source build runs the fork's code.
  - **As built (RUN-003):** `npm install -g .` links the fork globally. `agent-office <repo>` adopts this checkout as the floor, with no second clone, and keeps its data and worker worktrees in the git-ignored `.agent-office/`. Its desks run with agent-office's own `--settings`, so the roles are enforced by the location-aware guard hook (RUN-002.D8).
- **Process standard (DOC-001, full rules in CLAUDE.md §1–§3).**
  - Work IDs `<SYS>-<NNN>` per requirement, using the system codes of this spec's R-prefixes.
  - Task `.n` = one issue = one PR. Subtask `.n.n` = one commit. Decision `.Dn`.
  - One journal per feature in `docs/journals/` (Requirement → Confirmed reading → Plan → Tasks → Results), indexed in `docs/journals/INDEX.md`.
  - Commit subjects start with the ID. Every task opens with a triage block and ends with a completion status and a self-rating.
  - Test tiers: `unit`, `db`, `integration`, `gpu`, `gate`.
- **Roles and file ownership.**
  - Lead (Opus): `docs/` only, no code.
  - Pipeline: `graph/ naming/ fileops/ db/ cli/ sanitize/` and `config.py`.
  - ML: `models/ prompts/ eval/`.
  - Data/RAG: `rag/` plus `references*` migrations.
  - API/UI: `api/ ui/`.
  - QA: the shared test infrastructure (`tests/conftest.py`, `tests/devtools/`, the recording format and replay fixture in `tests/recordings/`), `fixtures/`, `scripts/`. A worker commits its own task's recordings (TST-005.D1).
  - Every worker writes its own task's tests, in the same commit as the code (DOC-004.D1).
  - Reviewer (Sonnet), quick Reviewer (Haiku, small docs-only PRs, RUN-006), Privacy auditor (Haiku) and Test runner (Sonnet) are read-only subagents in `.claude/agents/`. The six desk roles are briefs in `.claude/roles/`, never subagents (RUN-002.D1).
- **Human gates.**
  - G0: you set `status: approved` in `docs/plans/mN.md`.
  - G1: you review `make gate-N` and the UI, then create the tag `mN-approved`.
  - G2: ad hoc review at any time.
- **Team per milestone.**

  | Milestone | Team |
  | --- | --- |
  | M1 | Lead + Pipeline + QA |
  | M2 | Lead + Pipeline + QA, plus ML for the Ollama client task |
  | M3 | adds ML |
  | M4 | API/UI replaces ML |
  | M5–M6 | add RAG |

  Run 3–4 teammates at a time at most.

## 13. Reconciliations vs the plan (confirm each)

| # | Plan says | This spec says | Why | Status |
| --- | --- | --- | --- | --- |
| C-1 | `config.yaml`: `vlm_safe: qwen2.5-vl:7b`, `text_llm: qwen2.5:7b-instruct` | `qwen3-vl:8b` for both (MVP shortcut) | Matches the plan's own Models section and loading plan. | **accepted** |
| C-2 | `naming.nsfw_template: reference` | `nsfw_template: null` (category template) **plus** `nsfw_prefix: "nsfw_"` on every adult name, configurable (R-NAME-8) | Human decision, 2026-10-05. | **changed** |
| C-3 | Sources moved to `done/`; `source_root/inbox` | Source folder is **read-only** (mounted `:ro`, never moved or modified); outputs go to a separate `results_root`; no `inbox/` or `done/`; `purge-done` becomes `purge-sources` (disabled by default) | Human decision, 2026-10-05. | **changed** |
| C-4 | `reference_embeddings.image_vec` is 768-d; text is "bge-m3 or nomic, 1024-d" | 1152-d (SigLIP so400m), 1024-d (bge-m3 only) | so400m outputs 1152-d. nomic-embed is 768-d, so one model must be fixed for the column type. | **accepted** |
| C-5 | `min_score` default 0.25 **cosine** | Sigmoid probability, max over prompts; defaults calibrated in M3 | Raw SigLIP image–text cosines for true matches sit well below 0.25, so the plan's default would send almost everything to Unsorted. | **superseded** by C-25 (2026-10-18) |
| C-6 | (unspecified) | Nested-category rule R-CLS-4 | `anime` and `artwork` prompts overlap. Without the rule, the 0.05 margin pushes most anime images to Unsorted. | **superseded** by C-25: the VLM picks one enum entry, so R-CLS-4 now says a nested category is its own entry (2026-10-18) |
| C-7 | Stage order Name (3) then Retrieve (4) | Execution order caption → retrieve → name | Naming consumes `{reference}`. | **accepted** |
| C-8 | Per-file LangGraph flow plus per-stage batching | Batch nodes with the ledger status as checkpoint; fileops per file | The two models conflict. Batching is what makes VRAM swapping work. | **accepted** |
| C-9 | Separate `review` and `needs_review` flags; `status=unsorted` | One `needs_review` + `review_reason`; unsorted is a category | One status model for the UI and API. | **accepted** |
| C-10 | Tech stack: "FastAPI optional for a later UI" | FastAPI is MVP (M4, M8) | Stage 6 and the milestones require it. | **accepted** |
| C-11 | `references` has no `hit_count`; no run-state table | Add `hit_count` and a `runs` table + advisory lock | R-RAG-3 and `/api/status` need them; `purge-sources` must detect a running sort. | **accepted** |
| C-12 | `sanitize/` has no owner; `prompts/`, `eval/`, `scripts/`, `fixtures/` missing from the tree | Pipeline owns `sanitize/`; dirs added (§10) | Every folder needs exactly one owner. | **accepted** |
| C-13 | M2 needs the local-LLM entity rule but ML joins at M3 | ML desk joins M2 for one task (the Ollama client in `models/`) | Keeps ownership intact. | **accepted** |
| C-14 | "No network except localhost" vs opt-in Claude/Brave backends; SearXNG "keeps queries local" | Egress only via `docker-compose.egress.yml`; SearXNG documented as outbound | SearXNG forwards query text to public engines. Adult caption text leaves the box under `text_only`. | **accepted** |
| C-15 | `make models` pulls Ollama tags | It also pulls HF weights, and the app runs offline | Otherwise the app needs internet on first run. | **accepted** |
| C-16 | Lead runs in `plan` mode outside gates but must open issues and merge PRs | Lead runs in `default` mode with allow-listed `gh`/`git merge` and Edit/Write denied on source dirs | Plan mode cannot run `gh` or merge. | **accepted** |
| C-17 | `PostToolUse` runs ruff + tests on every edit; `Stop` runs the full compose suite | `PostToolUse` runs ruff on the edited file only. `Stop` runs touched tests in worker worktrees only; **pre-push** runs the full suite + gate and is the hard block | `Stop` fires every turn. A full Docker suite per turn is slow and costly. | **accepted** |
| C-18 | `.claude/events.jsonl` in the repo | **Per-agent log subfolders, local only:** `$AGENT_LOG_ROOT/<role>/events.jsonl` (one line per lifecycle event) and `$AGENT_LOG_ROOT/<role>/<issue>.md` (job log: plan, steps, test results). The default root is `file-sorter-full\agent-logs\`, next to the repo but outside it, and never committed | Human decision, 2026-10-05. Avoids worktree conflicts and keeps agent activity out of the public repo. | **changed** |
| C-19 | (unspecified) | `sanitize.example.yaml` committed with placeholders; the real `sanitize.yaml` is git-ignored and created by `make init` (R-CFG-1) | Human decision, 2026-10-05. Public repo. | **changed** |
| C-20 | API table row for `/api/run` is malformed; two diagrams did not survive export | Fixed in R-API-3 and §3 | Export artifacts. | **accepted** |
| C-21 | One category per image (`category`), formats and subjects mixed; `anime` nested under `Artwork/` | **Two axes:** a required format and an optional topic, scored independently. `<Topic>/<Format>/` folders; new format `game-screenshots` (inside a game) vs `screenshots` (computer capture); `memes`/`documents` also allowed as topics; `gif` becomes a derived `animated` flag; the M3 gate is per axis, with undecided labels not scored (CLS-001) | Human decision, 2026-10-05, from the labelled sample: labels were format + topic pairs typed in either order. | **changed** |
| C-22 | R-PIPE-2: a dry run "ends at status `proposed`" | **In M3 a dry run stops at `classified`**, the last node built, as M1 and M2 stopped at theirs (`queued`, `sanitized`). `proposed` becomes reachable when `name` lands in M5. | `proposed` is written by `name`, which doesn't exist before M5; a stub would mark rows proposed with nothing proposed (CLS-002.D12). | **accepted** (human, 2026-10-12) |
| C-23 | R-CLS-6: an adult image "falls through" a `safe`-only category | **Fall-through never picks the runner-up:** an ineligible format winner goes to `Adult/Unsorted/`, an ineligible topic winner to no topic. | The runner-up was not chosen by the scores; filing there would invent a category (CLS-002.D2). | **accepted** (human, 2026-10-12) |
| C-24 | §6 lists `nsfw.mode: separate` beside `mirror` | **`separate` fails fast** with a message naming the key, until a milestone specifies it. | §6 names the value but no section defines its behaviour (CLS-002.D9). | **accepted** (human, 2026-10-12) |
| C-25 | SigLIP zero-shot scores format and topic; Falconsai gates NSFW | **A local VLM classifies** (`qwen3-vl:8b-instruct` through Ollama): one structured call for format and topic, with the sanitized file name as a hint, and a dedicated call for the NSFW level. SigLIP keeps `image_vec`, and Falconsai becomes a review cross-check (R-CLS-1, R-CLS-2; CLS-004). | CLS-003.1 showed thresholds can't reach gate 3 with SigLIP, and the client was verified against the reference model. The human's spike with the VLM passed every gate 3 criterion. | **changed** (human, 2026-10-17) |
| C-26 | "Adult means explicit sexual imagery" with a Falconsai score threshold (CLS-001.D12) | **NSFW scale A** (`safe < suggestive < nudity < explicit`) with a strictness setting, `nsfw.min_level`, at `nudity`. Text alone never raises the level (R-CLS-1; CLS-004.D2, D3). | One Falconsai score can't separate the levels, so it can't act as a strictness setting, and the human wanted one; Falconsai becomes a cross-check. | **changed** (human, 2026-10-14) |
| C-27 | R-MOD-1: `keep_alive` per stage | **One resident Ollama model** (`OLLAMA_MAX_LOADED_MODELS=1`), **one `num_ctx` (4096) in every prompt file**, and the instruct builds (R-MOD-1, R-MOD-1a; RUN-016, CLS-004.D8, D9) | Two models resident at once exhaust 16 GB of VRAM; a context-size change reloads the model; the thinking build can return empty answers (R-MOD-1a). | **changed** (human, 2026-10-17) |
| C-28 | Gate 3: ≥ 90% format agreement, ≥ 85% topic agreement (CLS-001.D5) | **≥ 80% format and ≥ 80% topic agreement**, on a single run (§11; CLS-004.D12) | The human's decision: 85% format on 2026-10-17, then 80% for both axes on 2026-10-18 after the repo's checkpoint run. Personal exemplars are proposed for later (CLS-005). | **changed** (human, 2026-10-18) |
| C-29 | Categories are listed to the classifier by name (user-added ones by name alone); the NSFW level is the model's answer as given | **Every category is described to the model**: `categories.description`, the definition slots and a required `--description` on `categories add` (R-CLS-2, R-CLS-7; CLS-007.D1, CLI-007, DB-006). **A reversible traces floor**: with `nsfw.conservative_traces: true`, `safe` with `traces` counts as `suggestive`, never higher; the ledger keeps the raw level and `files.nsfw_traces` (R-CLS-1; CLS-007.D2, D3) | The human's follow-up after the M3 checkpoint runs: a category the user adds should reach the model with a meaning, and a cautious NSFW option is wanted for now that can be turned off later. | **changed** (human, 2026-11-10) |
| C-30 | R-API-1: `serve` on `127.0.0.1:8000` only | **Reachable from the host only on `127.0.0.1:8000`, through the localhost-only `ui-proxy`.** Inside its container, `serve` binds `0.0.0.0` on the internal network, and the proxy alone also joins the `ui` bridge, so it can publish (R-API-1, §9; RUN-019.D1, D2) | Docker can't publish a port from an internal-only network (RUN-001.D5), and `app` must stay off any network with a route out. | **changed** (human, 2026-11-10, M4 G0 answer 5) |
| C-31 | R-API-5: htmx or Alpine; the last 20 filed files; errors with retry; the top-3 scores and the judge's reason | **Plain JavaScript in `ui/app.js`, no third-party library** (answer 4, changed by the human on 2026-11-12 from vendored htmx; DOC-016); in a dry run, **the latest 20 rows** and **errors without retry** until M7/M8 (API-001.D1, D2); the review queue shows **the VLM's answers and the review reason** (answer 2); **thumbnails from the sanitized copy, blurred for adult, none in the report** (answer 3) | Nothing is filed before M7, and retry is a write (M8). The VLM path has no scores, and the judge is M6. A self-contained report is easy to share by accident. No library means nothing to download: npm and CDNs aren't on RUN-007.D1's list, and the page loads only the repo's own script. | **changed** (human, 2026-11-10, M4 G0; the UI library, 2026-11-12) |
| C-32 | R-API-6: the run lock is held by `sort`, `watch` and `reclassify` | **`dry-run` also records a run and takes the lock** (PIPE-002.D1) | `dry-run` writes the ledger too, and the run banner needs a run. | **changed** (human, 2026-11-10, M4 G0) |
| C-33 | Names end in a sequence number (`descriptive` = `{subject}_{detail}_{seq}`); captions name what they see; no step reviews a finished name | **No number unless the name is taken** (first file bare, then `_002`), a generic word at most once per name, people and characters described by physical traits, and from M6 a **final check** (Claude, text only, else the local VLM) that can search the web (text only) for the character or element; adult files, files flagged with personal data and real people skip it (R-CAP-4, R-NAME-1, R-NAME-6, R-NAME-9 to R-NAME-13; DOC-026) | The human's naming rules after reviewing M5's names (2026-12-14). | **changed** (human, 2026-12-14) |
| C-34 | A placeholder word could carry a whole name (`person`); a thin name stayed thin; names were over-redacted into placeholder words | **Placeholder words are dropped from names**, a name needs at least 3 informative words (filled from new visual caption fields, colors, clothing and setting, then from the first 15 characters of the original name), and a **privacy check** (a local VLM call: real human faces, and personal data) clears drawn and other face-free files so that their fictional character or franchise name may pass the `entity` rule in the local name, never off the box; the local caption model may see their original name with only the deterministic rules applied, in memory only (P-2, R-SAN-7, R-SAN-10, R-CAP-5, R-NAME-1, R-NAME-7, R-NAME-9, R-NAME-14; DOC-027) | The human's readability review of M5's names (2026-12-15): names left as a single placeholder word (over-redaction). The face check is the human's idea. | **changed** (human, 2026-12-15) |
| C-35 | A name carries a character or franchise name or nothing; who made an image and where it comes from isn't recorded; any real face blocks a character name | **Attribution, from M6** (R-NAME-15 to R-NAME-21; DOC-028): an author and source record from file-name patterns, original metadata, a local VLM clue pass and a lookup of a handle or a site plus ID alone. Names carry character and author by default. An author not on the human's lists passes the `entity` rule. `block`, `allow`, `known` and `naming.rules` control the result. **People** (R-SAN-11): only a recognizable face blocks, and it is never identified while `people.privacy` is on. **Choices are settings** (R-CFG-2). Writing the record into copies is an M7 option, and sending an image off the box is a future milestone, disabled and not built | The human (2026-12-15, 2026-12-22): the author or source is the useful label for an original character; the sorter should find it by itself; users choose how their files are sorted, moved and renamed. | **changed** (human, 2026-12-22) |
| C-36 | The R-NAME-14 fill's words pass the full `entity` re-check (DOC-027.D7), sent with the rest of the name | **The `entity` model sees the fill's words one word per call** (still the full rule; since C-41, R-SAN-12 keeps a listed word from the visual fields). A tagged word is dropped and the others stay. A multi-word name split across appended words is checked only word by word, an accepted gap: every appended word has already passed the full sanitize in context (R-SAN-7, R-NAME-14; DOC-029) | A joined run can be tagged as one name, which wipes every word in it, fill words included (shown on synthetic strings). | **changed** (human, 2026-12-18) |
| C-37 | The caption's visual fields pass the same single `entity` check as every caption field (CAP-001.D1) | **Whole field, then words** (`colors`, `clothing`, `setting` only): when the `entity` model tags two or more words of a field, each is asked again alone, and only a word tagged alone is replaced. Placeholders are never sent to the model. A multi-word name with no word tagged alone can stay in these fields, an accepted gap: the prompts ask for no names there, the `literal` and `regex` rules still run over the whole field, and names stay on the box (R-CAP-5, R-NAME-14; DOC-030) | The model can tag plain words standing together as one name, which removes them before a name is built (shown on synthetic strings). | **changed** (human, 2026-12-22) |
| C-38 | A thin name is filled with colors first, then clothing, then setting (DOC-027.D3); a name can start or end with a joining word | **Clothing first, then setting, then colors.** **Joining words are dropped from the start and end of a name** (`naming.joining_words`, a setting; titles and a template's fixed text are kept). The name's own words keep the joined `entity` check, and a lone colour word tagged as a name is still replaced: both accepted, the second until C-41 (R-NAME-9, R-NAME-14, R-CAP-5; DOC-031) | The human's readability review of M5's names (2026-12-22): a name should say what is in the picture before its colors. | **changed** (human, 2026-12-22) |
| C-39 | Gate 5's coverage check stops the run when a synthetic fill word is missing from a name (TST-020.1) | **A missing fill word is reported, not a failure, for now.** The gate prints the words kept and lost, per shape, and whether a recorded redaction explains each loss. A shape that loses every word is reported too; the gate fails on coverage only when no thin row at all is filled from one of the two sources (the visual fields, the original name), or on R-SAN-10's fictional-name check. The leak criterion is unchanged. The human's review of real names on several image sets decides whether the naming works (§11 M5; DOC-032) | The `entity` model can tag a plain word in one call and not in the next, and the sanitize rules accept that loss (DOC-030.D1, DOC-031.D3). Only a person can say whether a name fits its image. | **changed**, provisional (human, 2026-12-22) |
| C-40 | R-SAN-2 keeps the file-structure tags, but the allow-list lacks a PNG's `cICP` chunk and a GIF's pixel aspect ratio, so a file that has one stops at sanitize and gets no name | **Both are file-structure tags and are kept.** `cICP`: colour primaries, transfer characteristics, matrix coefficients and the full-range flag. GIF: the pixel aspect ratio. Any other tag still fails the file closed (R-SAN-2; DOC-033) | They are numbers or fixed codes that say how to show the pixels, and they can't hold text, a place or a person. | **changed** (human, 2026-12-30) |
| C-41 | The `entity` rule replaces every span the model tags in a caption or a name (R-SAN-3), and no list of colour words is exempt (DOC-031.D3) | **A span made only of ordinary descriptive words is kept**: a fixed list in the repo, without words that are also given names or places. Surname colours need a body, clothing or animal word beside them. Never for the original file name or path (R-SAN-12; DOC-034) | The model can take a visible trait such as a hair colour for a person, and the name then loses what the picture shows. | **changed** (human, 2026-12-31) |
| C-42 | Any `regex` match in the original name stops a file from being cleared (R-SAN-10), and rules see an image extension inside a name | **A number that is plainly a date or an id doesn't block clearing**, though it is still redacted, and image extensions inside a name aren't checked (R-SAN-3, R-SAN-10; DOC-034) | A date has the shape of a phone number, so an ordinary date in a file name kept a fictional title out of it. | **changed** (human, 2026-12-31) |
| C-43 | `\|max=N` cuts at the last word boundary within N (NAME-004.D1) | **It ends at a phrase end**, up to 1.5 × N to finish a phrase (R-NAME-2; DOC-034) | A name cut inside a phrase reads as broken. | **changed** (human, 2026-12-31) |

## 14. Open questions (human)

| # | Question | Default if unanswered |
| --- | --- | --- |
| Q-1 | ~~Exact Ollama tag for the adult (uncensored) VLM~~ | **Answered (the human, 2026-11-15, at M5 planning):** `models.vlm_nsfw` is the classifier model, `qwen3-vl:8b-instruct`, with its own adult caption prompt (R-CAP-2). The human chose it after a box-only spike against the earlier candidate `huihui_ai/qwen3-vl-abliterated:8b-instruct`. One model keeps R-MOD-1's single resident model, with no swap between the safe and adult batches. No agent picked it. |
| Q-2 | ~~Git remote~~ | **Answered:** GitHub, **public** repo. agent-office is installed from source from the fork `ComeGalletas/agent-office` (see §12). |
| Q-3 | ~~Results root~~ | **Answered:** a sibling folder on the same Windows drive as the source, set in the local `.env`. `.work/` lives on the same drive, so atomic renames hold. |
| Q-4 | ~~Source root~~ | **Answered:** a Windows-drive folder, set in the local `.env` and bind-mounted `:ro` by Docker Desktop. `watch` uses polling. The path contains a space, so it is quoted in `.env` and compose. |
| Q-5 | ~~Repo location~~ | **Answered (2026-10-05):** Windows-native, no WSL repo. The workspace is `file-sorter-full\` and the repo is fixed at `file-sorter-full\file-sorter` (§9a). |
| Q-6 | ~~Metadata loss~~ | **Answered:** the source is read-only and never deleted by sorting. Deletion stays as a separate function, disabled by default (P-1, R-FOP-0, R-FOP-8). |
| Q-7 | ~~Public fixtures~~ | **Answered:** `fixtures/labels.csv` is git-ignored, and a 5-row synthetic `labels.example.csv` is committed. |
| Q-8 | ~~M3 gate on a small folder~~ | **Answered:** locked in. Every real image is labelled; ≥ 90% category agreement overall (amended by CLS-001: ≥ 90% format, plus ≥ 85% topic on rows with a topic; amended again by CLS-004.D12: ≥ 80% format and ≥ 80% topic); the NSFW gate catches every adult image with 0 false positives, judged by level at `nsfw.min_level` (§11, M3). |
| Q-9 | ~~Which model runs the final check?~~ | **Answered (the human, 2026-12-14):** Claude first (text only, when the egress override and an API key are present), else the VLM already in use, in that order of availability (R-NAME-12). The human sets the Claude model id. |
| Q-10 | ~~Which files count as "flagged with personal data" for the final check?~~ | **Answered (the human, 2026-12-14):** the provisional rule, plus a conservative VLM flag: anything that could be personal data is flagged and skipped, like the NSFW work (R-NAME-11). No strict check yet. |
| Q-11 | ~~May a character or franchise name the final check confirms pass the `entity` rule?~~ | **Answered (the human, 2026-12-14):** yes for confirmed `character`, `franchise` and `artwork` references, never `person-public`; the deterministic rules still apply (R-SAN-7). |
| Q-12 | ~~Should a real face that isn't clear enough to identify still block fictional names?~~ | **Answered (the human, 2026-12-22):** no, from M6. Only a recognizable face does, under the `people.privacy` setting (R-SAN-10, R-SAN-11). |
| Q-13 | ~~May an adult file's author handle or source ID be looked up?~~ | **Answered (the human, 2026-12-22):** not yet. `attribution.nsfw_lookup` is reserved for it (R-NAME-19). |
| Q-14 | ~~When a file has both a character name and an author, should `descriptive` carry both?~~ | **Answered (the human, 2026-12-22):** both, with `attribution.names` to change it (R-NAME-20). |
| Q-15 | When, and under what limits, may an image be sent off the box, e.g. to an external AI? | **Open, except for real faces; the human wants the option, disabled for now (2026-12-15, 2026-12-22).** The lead proposes the milestone and the limits. Decided for real faces: a user may choose to include pictures with a real face, with `people.privacy: off` (2026-12-22, DOC-031.D5). Until the human changes P-3 and CLAUDE.md, no pixels leave the box (R-NAME-21). |
| Q-16 | With `people.privacy: off`, how does the sorter recognize a person the human added (which local model, what is stored, how a person is removed), and in which milestone? | **Open.** Until the human decides, only `on` is accepted (R-SAN-11). Searching with the picture itself falls under Q-15. |
