"""R-NAME-9: a generic word appears at most once per name (DOC-026.D1, NAME-007).

Pure functions on a normalized stem (R-NAME-5: `[a-z0-9]` words joined by `_`). Nothing here
imports the rest of `naming/` or `sanitize/`, so `templates.render()` can call it without a
cycle. Nothing logs: a stem holds file-derived words.
"""

from collections.abc import Callable


def dedupe(stem: str, generic: frozenset[str]) -> str:
    """Keep the first occurrence of each generic word and drop the later ones (R-NAME-9).

    Whole `_`-separated words only, and the separators collapse. An all-digit word is never
    generic, so a generated number is never dropped or counted (NAME-007.D2, D5). An
    all-generic stem keeps each word once (NAME-007.D4).
    """
    seen: set[str] = set()
    kept: list[str] = []
    for word in stem.split("_"):
        if not word:
            continue
        if word in generic and not word.isdigit():
            if word in seen:
                continue
            seen.add(word)
        kept.append(word)
    return "_".join(kept)


def dedupe_checked(
    stem: str,
    generic: frozenset[str],
    check: Callable[[str], str],
    fold: Callable[[str], str],
) -> str:
    """`dedupe`, then, when it dropped a word, the deterministic rules once and `dedupe` again.

    NAME-007.D6: dropping a word can make two words adjacent that a literal or regex value
    spans, so `check` (literal and regex only, no model) runs once on the shorter stem, folded
    again by `fold` (R-NAME-5) because a replacement may hold `[` or capitals. The second
    `dedupe` removes a repeat that replacement wrote. Fails closed: words are only removed or
    replaced by the rules' own placeholders.
    """
    if not generic:
        return stem
    once = dedupe(stem, generic)
    if once == stem:
        return stem
    return dedupe(fold(check(once)), generic)
