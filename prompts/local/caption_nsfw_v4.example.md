Placeholder text. Copy this file to `caption_nsfw_v4.md` in this folder and replace everything with your own system text.

- The copy is git-ignored and never committed; this example is the only file here that is.
- The loader uses the text as the whole system prompt of `caption_nsfw_v4`, in place of the committed body. The front matter (sampling options, schema, image size) and the user messages stay the committed ones.
- The committed prompt has no slots, so use none. A slot the committed prompt does not declare is refused.
- Keep the committed rules in your text: never name a real person, never copy text visible in the image (the human's M5 answers 7 and 8), and describe people and characters by visible traits, never a generic word alone as subject (R-CAP-4). Sanitize-on-write is the net, not a substitute.
- The file must be at most 16384 bytes of UTF-8. A larger file, a symlink or anything that is not a regular file is refused.
- An empty file counts as absent. Set `PROMPTS_LOCAL=off` to ignore it.
- Files ending in `.example.md` are never loaded.
- A local `caption_nsfw_v1.md`, `caption_nsfw_v2.md` or `caption_nsfw_v3.md` does not apply to `v4` (CAP-004.D2): copy your wording into `caption_nsfw_v4.md` to keep it, with the visual fields and reference (R-CAP-5) and v4's reference rule: a title only with evidence (written in the picture, in the file name, or a certain distinctive design), a generic look is never evidence, and in doubt exactly "" (CAP-007.2).
