"""R-NAME-9: placeholder words are dropped, and a generic word appears at most once per name
(DOC-026.D1, amended by DOC-027.D2; NAME-007, NAME-008).

Pure functions on a normalized stem (R-NAME-5: `[a-z0-9]` words joined by `_`). Nothing here
imports the rest of `naming/` or `sanitize/`, so `templates.render()` can call it without a
cycle. Nothing logs: a stem holds file-derived words.
"""

from collections.abc import Callable


def prune(stem: str, *, drop: frozenset[str], once: frozenset[str] = frozenset()) -> str:
    """Drop every word in `drop`, and every occurrence after the first of a word in `once`.

    `drop` is the sanitize rules' placeholder words: a placeholder says only that something
    was removed, so it never stays in a name (R-NAME-9 as amended, DOC-027.D2). `once` is
    `naming.generic_words`: the first occurrence is kept where it falls (NAME-007.D4). Whole
    `_`-separated words only, and the separators collapse. An all-digit word is never matched,
    so a generated number is never dropped (NAME-007.D2, D5).
    """
    seen: set[str] = set()
    kept: list[str] = []
    for word in stem.split("_"):
        if not word:
            continue
        if not word.isdigit():
            if word in drop:
                continue
            if word in once:
                if word in seen:
                    continue
                seen.add(word)
        kept.append(word)
    return "_".join(kept)


def prune_checked(
    stem: str,
    check: Callable[[str], str],
    fold: Callable[[str], str],
    *,
    drop: frozenset[str],
    once: frozenset[str] = frozenset(),
) -> str:
    """`prune`, then, when it dropped a word, the deterministic rules once and `prune` again.

    NAME-007.D6 (kept by NAME-008.1's plan, Q4): dropping a word can make two words adjacent
    that a literal or regex value spans, so `check` (literal and regex only, no model) runs
    once on the shorter stem, folded again by `fold` (R-NAME-5) because a replacement may hold
    `[` or capitals. The second `prune` removes the placeholder that replacement wrote. Fails
    closed: words are only removed or replaced by the rules' own placeholders.
    """
    if not drop and not once:
        return stem
    pruned = prune(stem, drop=drop, once=once)
    if pruned == stem:
        return stem
    return prune(fold(check(pruned)), drop=drop, once=once)


def informative(stem: str, excluded: frozenset[str]) -> int:
    """How many informative words `stem` holds (R-NAME-14, DOC-027.D3).

    An informative word is a whole `_`-separated word with at least 2 letters that isn't in
    `excluded` (the placeholders, `naming.generic_words` and `naming.camera_words`). The
    2-letter floor already rules out a number and a word that is mostly digits with at most one
    letter (`2022`, `0001`, `p1`), so a generated `{seq}` or suffix never counts. The caller
    counts before the `nsfw_` prefix is added, so the prefix never counts either.
    """
    return sum(
        1
        for word in stem.split("_")
        if sum(char.isalpha() for char in word) >= 2 and word not in excluded
    )
