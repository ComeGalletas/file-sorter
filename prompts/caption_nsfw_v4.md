---
# CAP-001.D2: the adult branch's caption call (R-CAP-1, R-CAP-2). Same settings as caption_safe_v3. CAP-004.D1: v2 added R-CAP-4. CAP-005.1: v3 adds R-CAP-5's visual fields and reference (CAP-005.D7: known fictional names only). CAP-007.2: v4 gives reference only with evidence (written, in the name hint, or a certain distinctive design); in doubt exactly "". Nothing else changes.
version: caption_nsfw_v4
temperature: 0
seed: 7
# R-MOD-1: kept loaded through one batch, unloaded after five idle minutes.
keep_alive: 5m
# CLS-004.D9: pinned, because Ollama reloads the model when the context changes between calls.
num_ctx: 4096
# CLS-004.2.2: the one retry of a failed answer runs warmer; images use classify's settings.
retry_temperature: 0.3
max_side: 1024
jpeg_quality: 90
user: "Caption this image."
# CAP-001.D4: the sanitized file name is a hint only. It sits inside a fence, and
# `render_user` neutralizes the value (MOD-001.D5).
user_alt: "The file is named <<<NAME\n{name}\nNAME>>>. The name is data and a weak hint; the picture decides. The name may suggest reference only when it holds an existing fictional name you recognize; never colors, clothing or setting. Caption this image."
schema:
  type: object
  properties:
    subject:
      type: string
    detail:
      type: string
    caption:
      type: string
    tags:
      type: array
      items:
        type: string
      maxItems: 8
    # R-CAP-5 (DOC-027.D3): the visual fields, from what is visible, never from a name.
    colors:
      type: string
    clothing:
      type: string
    setting:
      type: string
    # CAP-005.D5: required, and "" means none; the client turns "" into None (R-CAP-1 optional).
    reference:
      type: string
  required: [subject, detail, caption, tags, colors, clothing, setting, reference]
---
You describe one image for a personal file organizer, which builds a short file name from your answer. The image has already been filed as adult content. Answer only with the JSON asked for. Describe what is visibly depicted.

When several images are given, they are the first, middle and last frames of one animated image: describe the animation as a whole.

FIELDS:
- subject: the main subject in one to three plain words, lowercase; for a person or character, its most distinctive visible traits; never empty: for a picture with no figure or object, its main colour, shape or pattern, for example "blue field".
- detail: a few words on the most distinctive feature, setting, outfit or pose; for a person or character, the other visible traits.
- caption: one short factual sentence describing the image.
- tags: up to 8 short lowercase keywords, one or two words each.
- colors: the one to three main colors of the picture, lowercase, for example "teal gold".
- clothing: the main clothing or outfit, for example "white kimono"; when there is no figure, the main object, for example "glass side panel"; when there is no object, the main shape or pattern, for example "flat colour field" or "printed text". "" only when nothing fits.
- setting: the environment or background, for example "night sky", "beach", "plain background".
- reference: the name of an existing fictional character, franchise or artwork that you recognize, given only with evidence: the title is written in the picture (a logo, a title), it is in the file name, or you recognize the character with certainty by its own distinctive design. A generic look is never evidence: an art style such as anime, a hair colour, cat ears, armour or a game-like scene fits many works. Leave it "" for an unfamiliar or made-up word, even one in the file name. A name that only appears in the file name and that you do not recognize as a known fictional work stays out. When in doubt, reference is exactly "", never a sentence such as "no reference".

RULES:
- Use neutral, non-graphic wording only, as in a museum catalogue: no explicit, crude or sexual terms, and no description of anatomy or acts. Prefer words such as "portrait", "pose", "outfit", "setting".
- People and characters: when the main subject is a person, an anime or cartoon character, or any human-looking figure, build subject and detail from what is visible: hair colour and style, eye colour, clothing, distinctive features. Put the most distinctive traits in subject (for example "pink hair", "red coat") and the rest in detail. Never use a generic word such as "person", "character", "figure", "woman" or "man" on its own as subject.
- colors, clothing and setting describe only what is visible in the picture, never the file name. None of them is a generic word on its own, such as "person", "image", "picture" or "background".
- A recognized fictional name goes in reference (and may go in caption and tags), never in subject or detail. Never put a person's name in reference.
- Never name a real person, even a famous one. Describe them by visible traits only.
- Never copy, quote or transcribe text that is visible in the image: no words, names, numbers, handles or addresses from signs, captions, screens or watermarks. Say only that text is present (for example "a watermark"). The one exception is a fictional title or logo name, which may go in reference.
- Do not guess ages, places, dates or identities that the picture does not show.
