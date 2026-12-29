"""R-NAME-9: placeholder words are dropped, a generic word appears at most once per name, and
a name never starts or ends with a joining word (DOC-026.D1, amended by DOC-027.D2 and
DOC-031.D2; NAME-007, NAME-008, NAME-010).

Pure functions on a normalized stem (R-NAME-5: `[a-z0-9]` words joined by `_`). Nothing here
imports the rest of `naming/` or `sanitize/`, so `templates.render()` can call it without a
cycle. Nothing logs: a stem holds file-derived words.
"""

from collections.abc import Callable
from dataclasses import dataclass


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
    trim: Callable[[str], str] | None = None,
) -> str:
    """`prune` then `trim`, and, when either dropped a word, the deterministic rules once and
    both again.

    NAME-007.D6 (kept by NAME-008.1's plan, Q4): dropping a word can make two words adjacent
    that a literal or regex value spans, so `check` (literal and regex only, no model) runs
    once on the shorter stem, folded again by `fold` (R-NAME-5) because a replacement may hold
    `[` or capitals. The second `prune` removes the placeholder that replacement wrote. Fails
    closed: words are only removed or replaced by the rules' own placeholders.

    `trim` is R-NAME-9's last step, the joining-word trim (`trim_edges`; NAME-010.D2): it runs
    after the drops, so a dropped placeholder can't leave a joining word at an end, and a drop
    by the trim gets the same one re-check.
    """
    if not drop and not once and trim is None:
        return stem

    def pruned(text: str) -> str:
        out = prune(text, drop=drop, once=once)
        return trim(out) if trim is not None else out

    first = pruned(stem)
    if first == stem:
        return stem
    return pruned(fold(check(first)))


@dataclass(frozen=True)
class Segment:
    """A protected piece of a template, for `trim_edges`, in template order (NAME-010.D3).

    `words` is its normalized text split on `_`. `passed` is True for a generated number
    (`{seq}`), which the trim passes over and keeps, and False for a kept value (`{reference}`)
    or the template's fixed text, which the trim keeps and stops at. The caller marks
    file-derived text between them with None.
    """

    words: tuple[str, ...]
    passed: bool


def trim_edges(stem: str, *, joining: frozenset[str], segments: tuple[Segment | None, ...]) -> str:
    """Drop the words of `joining` from both ends of `stem`, repeatedly (R-NAME-9, DOC-031.D2).

    Only file-derived words go. `segments` are the template's pieces in order: a `Segment` for
    each protected one, None for file-derived text; any word no `Segment` matches is
    file-derived. From each end, a word is dropped while it is on `joining` and isn't the
    start of a protected piece still ahead. A `{seq}` that no
    file-derived text comes before (on that side) is passed over and the trim goes on past
    it; any other protected piece stops it (NAME-010.D3). When a piece that stops the trim
    can't be found in the stem (the rules rewrote or dropped it), the trim can't tell where
    it was, so it doesn't run: it errs toward keeping words, never a kept one (NAME-010.2,
    Q1). A joining word inside the name stays. The trim may empty the stem (NAME-010.D4).
    """
    words = [word for word in stem.split("_") if word]
    if not joining or not words:
        return "_".join(words)
    if not all(_found(words, s.words) for s in segments if s is not None and not s.passed):
        return "_".join(words)
    gone = set(_trimmed(words, joining, segments))
    back = _trimmed(words[::-1], joining, _reversed(segments))
    gone |= {len(words) - 1 - i for i in back}
    return "_".join(word for i, word in enumerate(words) if i not in gone)


def _found(words: list[str], piece: tuple[str, ...]) -> bool:
    return any(tuple(words[i : i + len(piece)]) == piece for i in range(len(words)))


def _reversed(segments: tuple[Segment | None, ...]) -> tuple[Segment | None, ...]:
    return tuple(None if s is None else Segment(s.words[::-1], s.passed) for s in segments[::-1])


def _trimmed(
    words: list[str], joining: frozenset[str], segments: tuple[Segment | None, ...]
) -> list[int]:
    """The indexes `trim_edges` drops from the start of `words`.

    `segments` holds the protected pieces in order, with None for file-derived text, so a
    `{seq}` counts as passed only while no None comes before it (NAME-010.D3)."""
    ahead: list[tuple[Segment, bool]] = []  # (piece, file-derived text before it)
    opened = False
    for s in segments:
        if s is None:
            opened = True
        elif s.words:
            ahead.append((s, opened))
    gone: list[int] = []
    i = 0
    while i < len(words):
        if ahead:
            piece, after_file = ahead[0]
            if tuple(words[i : i + len(piece.words)]) == piece.words:
                if piece.passed and not after_file:
                    i += len(piece.words)
                    ahead.pop(0)
                    continue
                break
        if any(
            not piece.passed and tuple(words[i : i + len(piece.words)]) == piece.words
            for piece, _ in ahead
        ):
            break  # a kept or fixed piece further on starts here: keep it (Q1)
        if words[i] not in joining:
            break
        gone.append(i)
        i += 1
    return gone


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
