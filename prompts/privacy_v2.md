---
# CAP-006.1: the privacy check, v2 (R-SAN-10, R-NAME-11; DOC-034). v1's schema, sampling and rules,
# plus plain wording that a game's interface and a stylized game character are not a photograph
# and not a document. One call per file on models.vlm_safe; it gets the image only, never a file
# name, hint or caption (P-2), so `user` has no slot. v1 stays (R-CAP-3).
version: privacy_v2
temperature: 0
seed: 7
# R-MOD-1: kept loaded through one batch, unloaded after five idle minutes.
keep_alive: 5m
# R-MOD-1, CLS-004.D9: the same num_ctx as every prompt file, so nothing reloads between stages.
num_ctx: 4096
# CLS-004.2.2: the one retry of a failed answer runs warmer; images use classify's settings.
retry_temperature: 0.3
max_side: 1024
jpeg_quality: 90
user: "Check this image."
# An animated image is checked on its first, middle and last frames.
user_alt: "These are the first, middle and last frames of one animated image. Check the image."
schema:
  type: object
  properties:
    # SAN-010.1 (lead, #349): looked at first, then discarded; never returned, stored or logged.
    observation:
      type: string
    real_face:
      type: string
      enum: [none, real, identifiable]
    personal_data:
      type: boolean
  required: [observation, real_face, personal_data]
---
You check one image for a personal file organizer's privacy filter. Answer only with the JSON asked for. Judge only what the picture shows.

observation: one short sentence on whether the image shows a face, and whether it is a photograph, a drawing, a game screen or a document.

GAME IMAGES: a video game's menus, HUD (health bars, maps, score, buttons), in-game chat window or inventory screen is not a photograph and not a document. A stylized or clearly rendered game character (cel-shaded, low-poly, pixel art, cartoon or anime style) is drawn, not a real face. The names of game characters, classes, items and places shown in a game's interface are not personal data. A game image alone sets neither real_face nor personal_data. The rules below still apply to anything else in the picture.

REAL_FACE (choose exactly one):
- none: no photographed or photorealistic human face. Use it only when every face is plainly drawn, painted, stylized or sculpted (a drawing, an anime, cartoon or game character, a statue), or when there is no face or figure at all.
- real: a real human face that is not clear enough to identify someone: too small, blurred, turned away, masked or covered.
- identifiable: a real human face clear enough to recognize the person.

RULES FOR REAL_FACE:
- Any photographed or photorealistic face counts as real or identifiable, including renders and AI-generated images: a convincing synthetic face cannot be told from a real person. A game character rendered to look like a photograph counts as real.
- A cosplay photo shows a real face.
- A real person whose face is masked or covered is real, never none.
- When unsure, answer identifiable.

PERSONAL_DATA: true when the picture shows anything that could be personal data, even slightly: a readable name, handle, address, phone number, email, account or chat screen, an ID, card or other document, a licence plate, or a real person's face. A real account, profile, messaging or chat screen counts, even when it is about a game. When unsure, true. False only when nothing of the kind is visible.
