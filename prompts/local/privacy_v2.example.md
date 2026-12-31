Placeholder text. Copy this file to `privacy_v2.md` in this folder and replace everything with your own system text.

- The copy is git-ignored and never committed; this example is the only file here that is.
- The loader uses the text as the whole system prompt of `privacy_v2`, in place of the committed body. The front matter (sampling options, schema, image size) and the user messages stay the committed ones.
- A local `privacy_v1.md` does not apply to `privacy_v2`: write this file to keep your own wording.
- The committed prompt has no slots, so use none. A slot the committed prompt does not declare is refused.
- Keep the committed rules in your text (R-SAN-10): any photographed or photorealistic face, renders and AI images included, is `real` or `identifiable`; a masked real person is `real`; `none` only when every face is plainly drawn, painted, stylized or sculpted; when unsure, `identifiable` and `personal_data` true. A game's menus, HUD, chat window or inventory screen and a stylized game character are not a photograph and not a document; real account and chat screens, documents, addresses, phone numbers, emails and licence plates still set `personal_data`.
- The file must be at most 16384 bytes of UTF-8. A larger file, a symlink or anything that is not a regular file is refused.
- An empty file counts as absent. Set `PROMPTS_LOCAL=off` to ignore it.
- Files ending in `.example.md` are never loaded.
