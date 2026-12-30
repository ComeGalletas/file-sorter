"""Milestone 5 gate: Name (DESIGN.md §11).

Criterion: 0 sensitive values in 500 names, which are synthetic, with seeded sensitive values
(the human's answer 4). The readability spot-check is the human's, on a real dry run, at G1.

Runs inside the `test` container (`make gate-5`), in two sections:
  - synthetic (TST-016.D1, D5): 500 rows drawn with a pinned seed at shares fixed below. Each
    row plants a seed in its synthetic source path, one in a text field of its recorded
    synthetic caption, one in its `reference` and, except on the thin rows whose visual fields
    are a no-seed shape (DOC-030), one in a visual field (`colors`, `clothing` or `setting`)
    (TST-020.1). The seeds are the local sanitize.yaml's `literal`
    values (with replacement), coined emails and phone numbers, and the fictional names of
    eval/data/entity_synthetic.yaml. The draw also covers DOC-027's paths: rows the privacy
    check clears (their `{reference}` reaches the name), rows it must refuse, and thin names
    the R-NAME-14 fill completes from the visual fields or the original name. The rows go
    through the real sanitize rules, the real caption node (sanitize on write, answer 6) and
    the real name node, on the real templates. Every seed is checked against every name; one
    that survives anywhere is a residue, and none may (TST-020.D1, D2: every seeded value
    counts). A run that misses one of DOC-027's paths fails instead of passing vacuously: a
    cleared row's `{reference}` missing from its name or shown on another row, or no thin row
    the fill reached at all. A single row's missing marker is not a failure (DOC-032, for
    now): the gate prints, per shape, the markers kept and lost and whether a recorded
    `entity` redaction explains each loss, on synthetic rows only.
    The thin-visual rows take five shapes (DOC-030): the seeded one, which keeps a literal
    seed beside a colour in `colors` and takes its marker from `clothing`, the first field the
    fill reads (NAME-010.D1), and four with no seed (two colours, one colour,
    a two-word clothing value, a two-word setting value). The visual words are only those the
    per-word tally on #356 never saw tagged (TST-020.1.4): each sent alone 5 times through the
    real entity rule (the example's), every one tagged 0 of 5; three words tagged 5 of 5 were
    dropped. The accepted gap: the gate never draws a word the entity rule tags on its own.
    And the tally is a sample of the live model, not a proof: a word it never saw tagged
    alone can still be tagged in a run, alone or beside other words (#356's tally 2), which
    is why a lost marker is reported, not judged (DOC-032).
  - real names (DOC-020.D2, TST-016.D2): box-only and informational. Every name in the
    git-ignored fixtures/names_local.txt goes through the sanitize rules and the
    `keep-original` and `descriptive` templates with a synthetic caption, and no `literal`
    value or `regex` match may survive. It prints one verdict line and never changes the exit
    code (TST-016.D3).
The local `literal` values are only ever held in memory: no seeded path or caption is written
to the repo, to tests/recordings/ or to a log (TST-016.1, the lead's approval).
QA owns this file. Output is fixed text, a verdict per section and the synthetic count: never a
value, a name, a caption or a count about the human's files (DOC-005.D1, TST-016.D1).
"""

import hashlib
import hmac
import importlib.util
import random
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

REPO = Path(__file__).resolve().parents[1]
CONFIG = REPO / "config.yaml"
ENTITY_DATA = REPO / "eval" / "data" / "entity_synthetic.yaml"
NAMES_LOCAL = REPO / "fixtures" / "names_local.txt"

# `python scripts/gate_5.py` puts scripts/, not the repo, on sys.path.
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from classifier.naming.templates import BUILTINS, normalize  # noqa: E402


def _load_gate_2() -> Any:
    """Gate 2's committed helpers (the entity-name parser, the rule readers), loaded by path."""
    path = Path(__file__).with_name("gate_2.py")
    spec = importlib.util.spec_from_file_location("gate_2_shared", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_gate_2 = _load_gate_2()
GateSetupError = _gate_2.GateSetupError  # fixed text only; a prerequisite is missing
EntityNames = _gate_2.EntityNames
entity_names = _gate_2.entity_names
literal_values = _gate_2.literal_values
replacement_tokens = _gate_2.replacement_tokens


class GateRunError(Exception):
    """A step failed while measuring; fixed text only, like `GateSetupError`."""


CRITERION = (
    "0 sensitive values in 500 synthetic names with seeded sensitive values (answer 4); "
    "names readable without opening the file (the human's spot-check of a real dry run, at G1)."
)

# --- The draw (TST-016.D1; the shares are fixed here, never derived from the local pool) -----

SEED = 20261115  # pinned: the same 500 rows on every run with the same rules
TOTAL_NAMES = 500

LITERAL = "literal"
CONTACT = "contact"
ENTITY = "entity"

# Per 10 rows, for each of the two plants (path and caption): 4 literal, 1 email, 1 phone,
# 2 person, 1 org, 1 place.
KINDS = (
    (LITERAL, ""),
    (LITERAL, ""),
    (LITERAL, ""),
    (LITERAL, ""),
    (CONTACT, "email"),
    (CONTACT, "phone"),
    (ENTITY, "PERSON"),
    (ENTITY, "PERSON"),
    (ENTITY, "ORG"),
    (ENTITY, "LOCATION"),
)
assert TOTAL_NAMES % len(KINDS) == 0

# The six built-ins plus three gate-only user templates, so that every token that can carry
# a seed (`subject`, `detail`, `caption`, `tags`, `original_sanitized`) reaches a name.
GATE_TEMPLATES = {
    "gate-caption": "{caption}_{seq:3}",
    "gate-tags": "{tags}_{seq:3}",
    "gate-mixed": "{detail}_{original_sanitized}_{seq:3}",
}
TEMPLATE_NAMES = (*BUILTINS, *GATE_TEMPLATES)

# The caption field each template reads first: the caption seed goes there, so the seed
# reaches the name. Templates that read no caption field get a rotating field: the seed must
# still not surface anywhere.
TEMPLATE_FIELD = {
    "descriptive": "subject",
    "reference": "subject",
    "dated": "subject",
    "gate-caption": "caption",
    "gate-tags": "tags",
    "gate-mixed": "detail",
}
CAPTION_FIELDS = ("subject", "detail", "caption", "tags")

SEPARATORS = " _-."  # SAN-001.D1
CASES = ("as-is", "lower", "upper", "title")
WORD_MIN = 3  # TST-005.D8: a person's 3+-letter name word is a residue too

PATH_SHAPES = (
    "{v}",
    "{v}_{date}_{n}",
    "IMG_{date}_{n} {v}",
    "{v} {year}",
    "outing {year} - {v}",
    "{v}-{n}",
)
FOLDER_EVERY = 4
_LETTERS = "abcdefghijklmnopqrstuvwxyz"

# --- DOC-027's paths (TST-020.1) ----------------------------------------------------------
# Privacy facts, by the path plant's slot in KINDS (index % 10). A cleared row's path plant is
# entity-class, so no deterministic rule touches its name and R-SAN-10 clears it; a blocked row
# gets the same facts but a literal in its path, so cleared() must refuse it (SAN-010.D8).
CLEARED = "cleared"
BLOCKED = "blocked"
CLEARED_SLOTS = frozenset({6, 8, 9})  # PERSON, ORG, LOCATION
BLOCKED_SLOTS = frozenset({0})  # literal
assert all(KINDS[slot][0] == ENTITY for slot in CLEARED_SLOTS)
assert all(KINDS[slot][0] == LITERAL for slot in BLOCKED_SLOTS)

# A cleared row's reference plant (TST-020.D2): literal or contact only, never entity-class,
# so nothing in the draw falls outside the count. Per 4 cleared rows: 2 literal, 1 email,
# 1 phone. Every other row's reference plant may be any kind: its reference must be dropped.
CLEARED_REFERENCE_KINDS = ((LITERAL, ""), (LITERAL, ""), (CONTACT, "email"), (CONTACT, "phone"))
REFERENCE_SHIFT = 1  # a row's other reference plant: KINDS shifted by 1
VISUAL_SHIFT = 6  # the visual plant: KINDS shifted by 6
VISUAL_FIELDS = ("colors", "clothing", "setting")  # R-CAP-5
MAX_COLOR_SEED_WORDS = 2  # `colors` keeps three words (CAP-005.1): the seed and one colour

# Thin rows, per 50 rows by block (index // 10 % 5): one block the fill completes from the
# visual fields, one from the original name (R-NAME-14 steps 1 and 2), three as before.
THIN_VISUAL = "visual"
THIN_ORIGINAL = "original"
THIN_BY_BLOCK = (THIN_VISUAL, THIN_ORIGINAL, "", "", "")
# The thin-visual rows' shapes, one per 50-row block (index // 50 % 5), so each covers every
# kind slot and template (DOC-030, the lead on #356). SEEDED holds a colour, a clothing word,
# a setting word and the row's visual seed; the four others hold no seed and draw from their
# own stream, so the visual seed is drawn and then left out (every planted seed still counts).
SEEDED = "seeded"
TWO_COLOURS = "two-colours"
ONE_COLOUR = "one-colour"
TWO_CLOTHING = "two-clothing"
TWO_SETTING = "two-setting"
VISUAL_SHAPES = (SEEDED, TWO_COLOURS, ONE_COLOUR, TWO_CLOTHING, TWO_SETTING)
# The templates whose thin rendering the fill completes (not NO_FILL, nor `gate-mixed`, which
# renders the original name itself), and those that render a cleared row's `{reference}`.
FILL_TEMPLATES = ("descriptive", "reference", "dated", "gate-caption", "gate-tags")
REFERENCE_TEMPLATES = ("descriptive", "reference")

# Synthetic words: the visual fields, the word that leads an original-fill row's path, and
# coined fictional names for `reference`. None describes an image; none is a real name.
# The fill's words pass the live entity rule (R-NAME-14 step 3), and one it tags is redacted,
# which fails coverage. So they are plain technical colours and plain nouns, never a word that
# doubles as a given name or a place: no amber, violet, rose, ruby, olive, jade, hazel and the
# like (the lead's ruling on #356, after amber and violet failed the first run).
# The visual words are only those the per-word tally on #356 (TST-020.1.4, the human's ruling,
# option A) never saw tagged: each word sent alone through the real entity rule 5 times, as
# the fill's per-word check sends it. Every colour, `poncho`, `smock`, `apron`, `cellar` and
# `attic` were tagged 0 of 5; `tabard`, `quarry` and `jetty` were tagged 5 of 5 and are dropped.
# A word the entity rule tags on its own would lose its row's marker on every run, however
# DOC-030 checks the field, so the fill report (DOC-032) would show the loss, not the fill.
COLORS = ("teal", "cyan", "ochre", "slate")
CLOTHING = ("poncho", "smock", "apron")
SETTINGS = ("cellar", "attic")
ORIGINAL_WORDS = ("lantern", "kettle", "ladle", "thimble")
# No word here holds, or is held in, a word of eval/data/entity_synthetic.yaml or FILLER.
REFERENCE_COINS = (
    "Quixtral Borrowind", "Yembrak Plethoran", "Grisvok Ammerdane", "Trullix Fenwhorl",
)  # fmt: skip

# Coined filler for the synthetic captions (TST-005): no real word that names a thing in an
# image, no real name.
FILLER = (
    "qorvex", "zhyndel", "vruthmar", "plimbo", "ostrevan", "quillow", "drabnet", "yskel",
    "frondak", "molvine", "tazzle", "brevock", "skennow", "ulmarth", "glivven", "parrock",
)  # fmt: skip


@dataclass(frozen=True)
class Seed:
    """One planted value. Its repr shows where it was planted and its kind only."""

    kind: str
    label: str
    place: str  # "path", or the caption field
    value: str = field(repr=False)
    words: tuple[str, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class Caption:
    """A recorded synthetic caption answer, built in memory at gate time (never committed)."""

    subject: str = field(repr=False)
    detail: str = field(repr=False)
    caption: str = field(repr=False)
    tags: tuple[str, ...] = field(repr=False)
    # v3's fields (R-CAP-5, R-SAN-10): "" is the answer's "none".
    colors: str = field(default="", repr=False)
    clothing: str = field(default="", repr=False)
    setting: str = field(default="", repr=False)
    reference: str = field(default="", repr=False)


@dataclass(frozen=True)
class Row:
    """One synthetic file. Only the index, hash, template, branch and the DOC-027 path it
    covers show in repr."""

    index: int
    source_hash: str
    template: str
    branch: str  # "safe" | "nsfw"
    path: str = field(repr=False)  # source-relative; never a file on disk
    caption: Caption = field(repr=False)
    seeds: tuple[Seed, ...] = field(repr=False)
    privacy: str = ""  # CLEARED, BLOCKED, or "" (no privacy facts: never cleared)
    thin: str = ""  # THIN_VISUAL, THIN_ORIGINAL, or ""
    shape: str = ""  # a thin-visual row's VISUAL_SHAPES entry, else ""
    # The coverage words (check_coverage): the reference's coined name and the fill's word.
    coin: str = field(default="", repr=False)
    marker: str = field(default="", repr=False)

    @property
    def short_hash(self) -> str:
        return self.source_hash[:8]


def _rng(seed: int, stream: str) -> random.Random:
    # One stream per purpose, so the literal pick (which depends on the pool size) never
    # shifts any other draw (TST-005.D4).
    return random.Random(f"gate-5:{seed}:{stream}")


def _respell(value: str, sep: str) -> str:
    return sep.join(re.split(f"[{re.escape(SEPARATORS)}]", value))


def _recase(value: str, case: str) -> str:
    changed = {"lower": value.lower(), "upper": value.upper(), "title": value.title()}.get(
        case, value
    )
    if len(changed) != len(value) or changed.casefold() != value.casefold():
        return value  # `ß` -> `SS` is no longer the same value to a case-insensitive rule
    return changed


def _digits(rng: random.Random, count: int) -> str:
    return "".join(str(rng.randrange(10)) for _ in range(count))


def _word(rng: random.Random) -> str:
    return "".join(rng.choice(_LETTERS) for _ in range(6))


def _value(
    kind: str,
    label: str,
    literals: Sequence[str],
    names: Any,
    pick: random.Random,
    rng: random.Random,
    n: int,
    subject: bool = False,
) -> tuple[str, tuple[str, ...]]:
    """One seed value (and, for a person, its name words). Only `pick` depends on the pool
    size, so the pool never shifts any other draw (TST-005.D4). A `subject` plant keeps to the
    forms the caption client accepts: its subject is one to three words (R-CAP-1)."""
    if kind == LITERAL:
        value = literals[pick.randrange(len(literals))]  # with replacement (TST-005.D4)
        return _recase(_respell(value, rng.choice(SEPARATORS)), rng.choice(CASES)), ()
    if label == "email":
        a, b, c = _word(rng), _word(rng), _word(rng)
        return (f"{a}.{b}@{c}.invalid", f"{a}{_digits(rng, 2)}@{c}-{b}.test",
                f"{a}+{b}@{c}.example")[n % 3], ()  # fmt: skip
    if label == "phone":
        cc = rng.choice(("1", "33", "44", "49", "57"))
        d3, e3, d4 = _digits(rng, 3), _digits(rng, 3), _digits(rng, 4)
        forms = (f"+{cc} {d3} {e3} {d4}", f"({d3}) {e3}-{d4}", f"{d3}.{e3}.{d4}",
                 f"+{cc}-{d3}-{e3}-{d4}")  # fmt: skip
        forms = forms[1:] if subject else forms  # the first form is four words
        return forms[n % len(forms)], ()
    if label == "PERSON":
        first, last = rng.choice(names.first), rng.choice(names.last)
        words = tuple(w for w in (first, last) if sum(c.isalpha() for c in w) >= WORD_MIN)
        return f"{first}{rng.choice(names.separators)}{last}", words
    pool = names.orgs if label == "ORG" else names.places
    return _respell(rng.choice(pool), rng.choice(names.separators)), ()


def _path(value: str, rng: random.Random, index: int) -> str:
    shape = rng.choice(PATH_SHAPES)
    date = f"20{rng.randrange(29, 32)}{rng.randrange(1, 13):02d}{rng.randrange(1, 29):02d}"
    n = _digits(rng, 4)
    name = shape.format(v=value, date=date, n=n, year=str(rng.randrange(2029, 2032)))
    if index % FOLDER_EVERY == FOLDER_EVERY - 1:
        return f"{name}/IMG_{date}_{n}.jpg"  # the seed sits in a folder segment
    return f"{name}.png"


def _fill(rng: random.Random, count: int) -> list[str]:
    return [rng.choice(FILLER) for _ in range(count)]


def _caption(seed: Seed, rng: random.Random, thin: bool = False) -> Caption:
    """The text fields. A `thin` row's hold at most two informative words in every field a
    fill template reads, so R-NAME-14 fills its name (its seed is replaced and dropped)."""
    a, b, c, d = _fill(rng, 4)
    tags = _fill(rng, 4)
    if thin:
        fields = {"subject": a, "detail": c, "caption": f"A {b}."}
        tags = tags[:1]
    else:
        fields = {
            "subject": f"{a} {b}",
            "detail": f"{c} {a} with {d}",
            "caption": f"A {b} {c} beside a {d}.",
        }
    if seed.place == "tags":
        tags.insert(rng.randrange(len(tags) + 1), seed.value)
    elif seed.place == "subject":
        fields["subject"] = f"{seed.value} {a}"
    elif seed.place == "detail":
        fields["detail"] = f"{c} {seed.value}" if thin else f"{c} {seed.value} with {d}"
    elif thin:
        fields["caption"] = f"A {b} beside {seed.value}."
    else:
        fields["caption"] = f"A {b} beside {seed.value} near a {d}."
    return Caption(fields["subject"], fields["detail"], fields["caption"], tuple(tags))


def _visuals(seed: Seed, rng: random.Random, thin: str) -> dict[str, str]:
    """`colors`, `clothing` and `setting`, with the visual seed in its field. An original-fill
    row's hold the seed only, so the fill passes them and reaches the original name."""
    words = (rng.choice(COLORS), rng.choice(CLOTHING), rng.choice(SETTINGS))
    fields = dict.fromkeys(VISUAL_FIELDS, "")
    if thin != THIN_ORIGINAL:
        fields = dict(zip(VISUAL_FIELDS, words, strict=True))
    if seed.place == "colors":
        fields["colors"] = f"{seed.value} {fields['colors']}".strip()
    else:
        fields[seed.place] = f"{fields[seed.place]} {seed.value}".strip()
    return fields


def _plain_visuals(shape: str, rng: random.Random) -> tuple[dict[str, str], str]:
    """A no-seed shape's visual fields and its marker, the last word of the field it fills."""
    fields = dict.fromkeys(VISUAL_FIELDS, "")
    if shape == TWO_COLOURS:
        fields["colors"] = " ".join(rng.sample(COLORS, 2))
    elif shape == ONE_COLOUR:
        fields["colors"] = rng.choice(COLORS)
    elif shape == TWO_CLOTHING:
        fields["clothing"] = " ".join(rng.sample(CLOTHING, 2))
    else:
        fields["setting"] = " ".join(rng.sample(SETTINGS, 2))
    filled = next(value for value in fields.values() if value)
    return fields, filled.split()[-1]


def _visual_place(value: str, rng: random.Random) -> str:
    """The visual seed's field. `colors` is cut to three words (CAP-005.1), so a longer seed
    goes to `setting`: a cut seed would vanish before the rules ever see it."""
    place = VISUAL_FIELDS[rng.randrange(len(VISUAL_FIELDS))]
    if place == "colors" and len(value.split()) > MAX_COLOR_SEED_WORDS:
        return "setting"
    return place


def source_hash(index: int, seed: int = SEED) -> str:
    """A synthetic SHA-256 per row: no file is ever named with a seed."""
    return hashlib.sha256(f"gate-5:{seed}:row:{index}".encode()).hexdigest()


def draw_rows(literals: Sequence[str], names: Any, seed: int = SEED) -> tuple[Row, ...]:
    """The 500 rows. Pure and in memory: nothing here touches the filesystem."""
    if not literals:
        raise GateSetupError(
            "sanitize.yaml has no `literal` rule: gate 5 seeds the human's own values from it "
            "(TST-016, as TST-005.D2). Add one (see sanitize.example.yaml, make init)."
        )
    places = ("path", "caption", "visual", "reference")
    pick = {place: _rng(seed, f"{place}-literal") for place in places}
    value_rng = {place: _rng(seed, f"{place}-values") for place in places}
    shape, filler, where = _rng(seed, "path-shape"), _rng(seed, "filler"), _rng(seed, "field")
    # TST-020.1's draws have streams of their own, so the earlier ones never shift.
    visual_where, visual_words = _rng(seed, "visual-field"), _rng(seed, "visual-words")
    coins, leads = _rng(seed, "reference-coin"), _rng(seed, "original-word")
    plain_words = _rng(seed, "plain-visual-words")
    cleared_count = 0
    rows = []
    for index in range(TOTAL_NAMES):
        template = TEMPLATE_NAMES[index % len(TEMPLATE_NAMES)]
        branch = "nsfw" if (index // len(TEMPLATE_NAMES)) % 2 else "safe"
        slot = index % len(KINDS)
        privacy = CLEARED if slot in CLEARED_SLOTS else BLOCKED if slot in BLOCKED_SLOTS else ""
        thin = THIN_BY_BLOCK[(index // len(KINDS)) % len(THIN_BY_BLOCK)]
        kind, label = KINDS[slot]
        value, words = _value(kind, label, literals, names, pick["path"], value_rng["path"], index)
        in_path = Seed(kind, label, "path", value, words)
        # The caption plant uses the kind table shifted by 3, so a row's two plants differ.
        kind, label = KINDS[(index + 3) % len(KINDS)]
        place = TEMPLATE_FIELD.get(template) or CAPTION_FIELDS[where.randrange(4)]
        value, words = _value(
            kind, label, literals, names, pick["caption"], value_rng["caption"], index,
            subject=place == "subject",
        )  # fmt: skip
        in_caption = Seed(kind, label, place, value, words)
        kind, label = KINDS[(index + VISUAL_SHIFT) % len(KINDS)]
        value, words = _value(
            kind, label, literals, names, pick["visual"], value_rng["visual"], index
        )
        in_visual = Seed(kind, label, _visual_place(value, visual_where), value, words)
        if privacy == CLEARED:  # TST-020.D2: never an entity-class value here
            kind, label = CLEARED_REFERENCE_KINDS[cleared_count % len(CLEARED_REFERENCE_KINDS)]
            cleared_count += 1
        else:
            kind, label = KINDS[(index + REFERENCE_SHIFT) % len(KINDS)]
        value, words = _value(
            kind, label, literals, names, pick["reference"], value_rng["reference"], index
        )
        in_reference = Seed(kind, label, "reference", value, words)
        coin = coins.choice(REFERENCE_COINS)
        lead = leads.choice(ORIGINAL_WORDS)
        path = _path(in_path.value, shape, index)
        # Drawn above either way, so the shape stream never shifts; these rows take a flat
        # name: a cleared row's must hold no number a regex rule could take, and an
        # original-fill row's must lead with its word (R-NAME-14 step 2 reads the stem's head).
        if thin == THIN_ORIGINAL:
            path = f"{lead} {in_path.value}.png"
        elif privacy == CLEARED:
            path = f"{in_path.value}.png"
        visual_shape = ""
        if thin == THIN_VISUAL:
            visual_shape = VISUAL_SHAPES[(index // 50) % len(VISUAL_SHAPES)]
        # The case #356's probe found (a literal's token beside the colour): a seeded row's
        # literal visual seed sits in `colors` whenever it fits, after its draw, so no stream
        # shifts (the lead on #356).
        fits = len(in_visual.value.split()) <= MAX_COLOR_SEED_WORDS
        if visual_shape == SEEDED and in_visual.kind == LITERAL and fits:
            in_visual = replace(in_visual, place="colors")
        visuals = _visuals(in_visual, visual_words, thin)  # drawn either way: no stream shifts
        seeds = (in_path, in_caption, in_visual, in_reference)
        text = _caption(in_caption, filler, thin=bool(thin))
        # The fill reads `clothing` first (NAME-010.D1): its drawn word, which leads the field
        # (a seed there is appended after it), is the seeded shape's marker. A no-seed shape
        # fills one field only, so its marker is that field's last word.
        marker = ""
        if visual_shape == SEEDED:
            marker = visuals["clothing"].split()[0]
        elif visual_shape:
            visuals, marker = _plain_visuals(visual_shape, plain_words)
            seeds = (in_path, in_caption, in_reference)
        elif thin == THIN_ORIGINAL:
            marker = lead
        caption_ = replace(text, **visuals, reference=f"{coin} {in_reference.value}")
        rows.append(
            Row(
                index,
                source_hash(index, seed),
                template,
                branch,
                path,
                caption_,
                seeds,
                privacy,
                thin,
                visual_shape,
                coin,
                marker,
            )
        )
    return tuple(rows)


def held(row: Row) -> bool:
    """Every seed of `row` is in its raw path or raw caption field: proven before absence."""
    for seed in row.seeds:
        if seed.place == "path":
            text = row.path
        elif seed.place == "tags":
            text = "\n".join(row.caption.tags)
        else:
            text = getattr(row.caption, seed.place)
        if seed.value not in text:
            return False
    return True


def check_held(rows: Iterable[Row]) -> None:
    if not all(held(row) for row in rows):
        raise GateRunError("the draw did not plant every seed it drew: the gate is broken")


# --- The residue check (TST-016.D5) -----------------------------------------------------


def probe_pattern(value: str) -> re.Pattern[str] | None:
    """The gate's own matcher on R-NAME-5-normalized text: each separator in the seed may be
    `_` or gone. None when the value normalizes to nothing (it can't be in a name then)."""
    parts = [part for part in normalize(value).split("_") if part]
    if not parts:
        return None
    return re.compile("_*".join(re.escape(part) for part in parts))


def mask_tokens(name: str, tokens: Sequence[str]) -> str:
    """Mask each rule's replacement text, in normalized form (`[PERSON]` -> `person`), where it
    stands as a whole word of the name. A token is not a residue, even when a seed is spelled
    like it; one glued into a word stays, and fails safe."""
    for token in sorted({normalize(t) for t in tokens} - {""}, key=len, reverse=True):
        name = re.sub(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", "\x00", name)
    return name


def judged_stem(name: str) -> str:
    """The part of a proposed file name the gate judges: the name without a final suffix in
    `IMAGE_EXTENSIONS` (TST-018.D1). That suffix is copied from the source name at ingest,
    but only a row whose suffix is in the allow-list is ever queued and named, so it is one of
    a fixed set and carries no text from the image or its name. Any other suffix stays
    judged, so the check fails safe if that ever changes."""
    from classifier.graph.ingest_files import IMAGE_EXTENSIONS

    suffix = PurePosixPath(name).suffix
    return name[: -len(suffix)] if suffix and suffix.lower() in IMAGE_EXTENSIONS else name


def residues(seeds: Iterable[Seed], names: Sequence[str], tokens: Sequence[str] = ()) -> list[bool]:
    """One flag per seed: True when its value, or a person's name word, is in **any** name's
    judged stem (TST-018.D1: an allow-listed image extension is not judged)."""
    corpus = "\n".join(mask_tokens(judged_stem(name), tokens) for name in names)
    flags = []
    for seed in seeds:
        patterns = [probe_pattern(probe) for probe in (seed.value, *seed.words)]
        flags.append(any(p is not None and p.search(corpus) for p in patterns))
    return flags


def judge_names(names: int, found: Sequence[bool]) -> tuple[bool, str]:
    """The public line (TST-016.D1): the synthetic count and 0 residues, or FAIL. A failing
    run prints no count of residues: `--detail` lists them on the box."""
    if names != TOTAL_NAMES:
        return False, f"names: the run did not make {TOTAL_NAMES} names: FAIL"
    head = f"names: {TOTAL_NAMES} synthetic names"
    if any(found):
        return False, f"{head}, seeded values survived (required 0): FAIL"
    return True, f"{head}, 0 residual seeded values (required 0): ok"


def seed_digest(seed: Seed, key: bytes) -> str:
    """HMAC-SHA256 of the value under SANITIZE_LOG_KEY, 12 hex chars, for `--detail`: a plain
    hash of a short local value could be guessed (SAN-001.D5)."""
    data = seed.value.encode("utf-8", "surrogatepass")
    return hmac.new(key, data, hashlib.sha256).hexdigest()[:12]


def detail_lines(rows: Sequence[Row], found: Sequence[bool], key: bytes) -> list[str]:
    """Box-only lines: one per residue, a row's short hash, the seed's kind and place and its
    keyed digest. Never a value, a name or a caption."""
    seeds = [(row, seed) for row in rows for seed in row.seeds]
    return [
        f"residue: row {row.short_hash} {seed.kind}/{seed.label or '-'} in {seed.place} "
        f"#{seed_digest(seed, key)}"
        for (row, seed), hit in zip(seeds, found, strict=True)
        if hit
    ]


@dataclass(frozen=True)
class Verdict:
    passed: bool
    lines: tuple[str, ...]


def verdict(synthetic: tuple[bool, str], real: str | None = None) -> Verdict:
    """The exit code follows the synthetic section only (TST-016.D3)."""
    ok, line = synthetic
    lines = (line, *((real,) if real is not None else ()))
    return Verdict(ok, (*lines, f"gate 5 {'PASS' if ok else 'FAIL'}: {CRITERION}"))


# --- The box-only real-name section (DOC-020.D2, TST-016.D2, D4) ------------------------
# fixtures/names_local.txt holds the human's raw file names. No name, nor anything made from
# one (a stem, a rendered name, a matched value), is ever printed, logged, repr'd or put in
# an exception: the section returns one fixed line, and every failure is fixed text.

REAL_HEAD = "real names (box-only, informational)"
REAL_TEMPLATES = ("keep-original", "descriptive")
# The synthetic caption every real name is rendered with: coined, never about an image.
REAL_CAPTION = Caption("qorvex lantern", "zhyndel kite with plimbo", "A quillow beside a drabnet.",
                       ("yskel", "frondak"))  # fmt: skip


class RealNamesError(Exception):
    """The real-name section can't run; fixed text only, never a name or a path."""


@dataclass(frozen=True)
class NameList:
    """The human's file names, held in memory for the section only."""

    names: tuple[str, ...] = field(repr=False)


def read_names_local(path: Path) -> NameList:
    """One name per line, extension included; blank lines and `#` comments skipped.

    A missing file is a failure of the section, never a skip (CLAUDE.md §3). A symlink or a
    non-regular file is refused (privacy item 6), and every read error becomes fixed text,
    raised outside its `except` block, so no OS or codec message (which quotes the path or
    the bytes) is chained.
    """
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise RealNamesError("fixtures/names_local.txt is not a regular file (DOC-020.D2)")
    if not path.exists():
        raise RealNamesError("fixtures/names_local.txt is missing (DOC-020.D2)")
    problem = None
    text = ""
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        problem = "fixtures/names_local.txt is not UTF-8 text (DOC-020.D2)"
    except OSError:
        problem = "fixtures/names_local.txt can't be read (DOC-020.D2)"
    if problem is not None:
        raise RealNamesError(problem)
    lines = (line.strip() for line in text.removeprefix("﻿").splitlines())
    names = tuple(line for line in lines if line and not line.startswith("#"))
    if not names:
        raise RealNamesError("fixtures/names_local.txt holds no name (DOC-020.D2)")
    return NameList(names)


def regex_values(name: str, rules: Iterable[object]) -> list[str]:
    """What each `regex` rule matches in the raw `name`: in memory only, never shown."""
    found = []
    for rule in rules:
        if getattr(rule, "type", None) == "regex":
            found += [m[0] for m in re.finditer(rule.pattern, name) if m[0]]  # type: ignore[attr-defined]
    return found


def real_name_survives(
    name: str, rules: Any, entity: Any, naming: Any, tokens: Sequence[str]
) -> bool:
    """True when a `literal` value, or a `regex` match from the raw name, survives in the
    name's `keep-original` or `descriptive` rendering, or when a `regex` rule still matches a
    rendering. The renderings run as the name node does: the sanitize rules on the name
    (literal, regex and entity, as ingest), then the templates with the R-SAN-7 re-run."""
    from classifier.naming.templates import Tokens, render
    from classifier.sanitize.rules import (
        FILENAME,
        IMAGE_EXTENSIONS,
        sanitize_name,
        sanitize_text,
    )

    def resanitize(text: str) -> str:
        return sanitize_text(text, FILENAME, rules, entity)[0]

    clean = sanitize_name(name.replace("\\", "/").rsplit("/", 1)[-1], rules, entity)
    caption = REAL_CAPTION
    values = Tokens(
        short_hash=hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()[:8],
        subject=caption.subject,
        detail=caption.detail,
        caption=caption.caption,
        tags=caption.tags,
        original_sanitized=clean.stem,
        ext=clean.suffix,
    )
    rendered = [
        render(BUILTINS[template], values, config=naming, sanitize=resanitize)
        for template in REAL_TEMPLATES
    ]
    # The regex values as the rules see the name: its image extension split off, as
    # sanitize_name does. Taken on the whole name, an email match would run into `.png`,
    # and that probe could never match a rendering, which drops the extension.
    base = PurePosixPath(name.replace("\\", "/")).name
    if PurePosixPath(base).suffix.lower() in IMAGE_EXTENSIONS:
        base = PurePosixPath(base).stem
    probes = [*literal_values(rules.rules), *regex_values(base, rules.rules)]
    seeds = [Seed(LITERAL, "", "path", probe) for probe in probes]
    if any(residues(seeds, rendered, tokens)):
        return True
    patterns = [rule.pattern for rule in rules.rules if getattr(rule, "type", None) == "regex"]
    return any(re.search(pattern, text) for pattern in patterns for text in rendered)


def measure_real_names(path: Path, rules: Any, entity: Any, naming: Any) -> str:
    """The section's one line (TST-016.D2): `ok`, `FAIL`, or `FAIL: <fixed reason>`. Never
    a count, a name, a hash or an example. It never changes the exit code (TST-016.D3)."""
    reason = None
    names: tuple[str, ...] = ()
    try:
        names = read_names_local(path).names
    except RealNamesError as exc:  # fixed text by construction
        reason = str(exc)
    if reason is not None:
        return f"{REAL_HEAD}: FAIL: {reason}"
    tokens = replacement_tokens(rules.rules)
    survived = False
    failed = False
    try:
        survived = any(real_name_survives(n, rules, entity, naming, tokens) for n in names)
    except Exception:  # an error may quote the name: the type isn't shown either
        failed = True
    if failed:
        return (
            f"{REAL_HEAD}: FAIL: a name could not be sanitized or rendered (the entity rule "
            "fails closed: check Ollama and models.text_llm)"
        )
    return f"{REAL_HEAD}: {'FAIL' if survived else 'ok'}"


# --- The runner (TST-016.1.3): the real caption and name nodes on a throwaway schema -----
# Every row gets a small synthetic working copy whose colour codes its index. The caption
# node asks the VLM about it; the replay transport reads the colour back and answers with the
# row's synthetic caption, built in memory (never under tests/recordings/, never in the repo).
# The entity rule goes to the real Ollama at `make gate-5`, or to a test's fake transport.

FORMAT_NAME = "gate-format"
FORMAT_FOLDER = "Gate-format"
TOPIC_PREFIX = "gate-topic-"
MTIME = "2030-03-04 05:06:07+00"
IMAGE_SIDE = 64
EXTENSIONS = {".png": "PNG", ".jpg": "JPEG"}
_GRID = 25  # colour steps on the red axis; green carries index // 25 (500 rows: 20 steps)
_STEP = 10


def code_of(index: int) -> tuple[int, int, int]:
    """The solid colour that stands for row `index` (it survives the JPEG the node sends)."""
    return (index % _GRID) * _STEP + 5, (index // _GRID) * _STEP + 5, 128


def index_of(red: int, green: int) -> int:
    """The row a decoded colour stands for: the nearest code."""
    return round((green - 5) / _STEP) * _GRID + round((red - 5) / _STEP)


def topic_of(template: str) -> str:
    return f"{TOPIC_PREFIX}{template}"


def ext_of(row: Row) -> str:
    return PurePosixPath(row.path).suffix.lower()


def write_working_copy(work: Path, row: Row) -> None:
    """The row's synthetic working copy `<.work>/<source_hash>.<ext>`: a solid colour, no
    metadata, and a file name that holds nothing of the row's path."""
    from PIL import Image

    image = Image.new("RGB", (IMAGE_SIDE, IMAGE_SIDE), code_of(row.index))
    image.save(work / f"{row.source_hash}{ext_of(row)}", EXTENSIONS[ext_of(row)])


def replay_transport(
    rows: Sequence[Row], entity: Any = None, served: list[int] | None = None
) -> Any:
    """An httpx transport for the nodes' Ollama client. A call with no `images` is the entity
    rule: it goes to `entity` (a transport; None means the live service, through OLLAMA_HOST).
    A call with `images` is a caption: the first image's colour picks the row, and the answer
    is that row's synthetic caption. The route never depends on a model tag, so a caption
    can't reach live Ollama whatever `models.*` holds. Each row index answered is appended to
    `served`, so the run can prove every row got its own caption (check_served)."""
    import base64
    import io
    import json

    import httpx
    from PIL import Image

    by_index = {row.index: row for row in rows}
    live = entity if entity is not None else httpx.HTTPTransport()

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if not body.get("images"):
            return live.handle_request(request)
        first = Image.open(io.BytesIO(base64.b64decode(body["images"][0]))).convert("RGB")
        red, green, _ = first.getpixel((0, 0))
        row = by_index.get(index_of(red, green))
        if row is None:
            return httpx.Response(500)
        if served is not None:
            served.append(row.index)
        c = row.caption
        answer = dict(subject=c.subject, detail=c.detail, caption=c.caption, tags=list(c.tags))
        # v3's keys (CAP-005.1), with the row's visual and reference seeds (TST-020.1).
        answer |= dict(
            colors=c.colors, clothing=c.clothing, setting=c.setting, reference=c.reference
        )
        return httpx.Response(200, json=dict(response=json.dumps(answer)))

    return httpx.MockTransport(handle)


def check_served(rows: Sequence[Row], served: Sequence[int]) -> None:
    """Every row's caption was served exactly once. A wrong colour mapping would otherwise
    answer rows with each other's captions and could still pass vacuously."""
    if sorted(served) != sorted(row.index for row in rows):
        raise GateRunError(
            "the caption replay did not serve every row's caption exactly once: the gate is broken"
        )


def seed_ledger(conn: Any, rows: Sequence[Row], rules: Any, entity: Any) -> None:
    """One format, one topic per template, each topic pinned to its template through
    `template_assignments`, and every row at `classified`: its `original_sanitized` from
    `sanitize_name` on the seeded path and its `sanitize_log` rows, as the sanitize node stores
    them (cleared() reads the log, SAN-010.D8), and a cleared or blocked row's privacy facts
    (R-SAN-10). The other rows have none, so they are never cleared (SAN-010.D4)."""
    from classifier.sanitize.rules import sanitize_name

    conn.execute("delete from categories")  # the migration's seed, and its assignments
    conn.execute(
        "insert into categories (axis, name, folder) values ('format', %s, %s)",
        (FORMAT_NAME, FORMAT_FOLDER),
    )
    for k, template in enumerate(TEMPLATE_NAMES):
        conn.execute(
            "insert into categories (axis, name, folder) values ('topic', %s, %s)",
            (topic_of(template), f"Topic-{k}"),
        )
        text = GATE_TEMPLATES.get(template) or BUILTINS[template]
        if (
            template in GATE_TEMPLATES
            or not conn.execute(
                "select 1 from naming_templates where name = %s", (template,)
            ).fetchone()
        ):
            conn.execute(
                "insert into naming_templates (name, template, builtin) values (%s, %s, %s)",
                (template, text, template not in GATE_TEMPLATES),
            )
        conn.execute(
            "insert into template_assignments (scope, category_id, template_id) "
            "select 'category', c.id, t.id from categories c, naming_templates t "
            "where c.axis = 'topic' and c.name = %s and t.name = %s",
            (topic_of(template), template),
        )
    for row in rows:
        clean = sanitize_name(row.path, rules, entity)
        facts = row.privacy in (CLEARED, BLOCKED)  # the facts that clear a file (R-SAN-10)
        conn.execute(
            "insert into files (source_hash, short_hash, source_path, source_mtime, ext, status,"
            " original_sanitized, branch, format, topic, animated, real_face, personal_data)"
            " values (%s, %s, %s, %s, %s, 'classified', %s, %s, %s, %s, false, %s, %s)",
            (
                row.source_hash,
                row.short_hash,
                f"/source/{row.path}",
                MTIME,
                ext_of(row).lstrip("."),
                clean.stem,
                row.branch,
                FORMAT_NAME,
                topic_of(row.template),
                "none" if facts else None,
                False if facts else None,
            ),
        )
        for redaction in clean.redactions:  # as the sanitize node logs them
            conn.execute(
                "insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value)"
                " values (%s, %s, %s, %s, %s)",
                (
                    row.source_hash,
                    redaction.rule_id,
                    redaction.field,
                    redaction.before_hash,
                    redaction.after_value,
                ),
            )


@dataclass(frozen=True)
class Logged:
    """One `sanitize_log` row of the run: the rule, the field and the keyed hash, never a
    value (R-SAN-6). Read for the fill report (DOC-032)."""

    source_hash: str
    rule_id: str
    log_field: str
    before_hash: str = field(repr=False)


@dataclass(frozen=True)
class NodesRun:
    """The proposed file names by source hash (a row that didn't reach `proposed` adds none)
    and the run's `sanitize_log` rows."""

    names: dict[str, str]
    logged: tuple[Logged, ...] = ()


def run_nodes(
    dsn: str, config: Any, rows: Sequence[Row], rules: Any, entity: Any, transport: Any
) -> NodesRun:
    """Seed the ledger, run the real caption node and then the real name node, and return
    the proposed names and the `sanitize_log` rows, read before the rollback."""
    import psycopg

    from classifier.graph.caption import caption
    from classifier.graph.name import name
    from classifier.graph.nodes import NodeContext

    source, results = Path(config.paths.source_root), Path(config.paths.results_root)
    work = results / ".work"
    work.mkdir(parents=True)
    for row in rows:
        write_working_copy(work, row)
    ctx = NodeContext(source, True, results, config, ollama_transport=transport)
    with psycopg.connect(dsn) as conn:
        seed_ledger(conn, rows, rules, entity)
        caption(conn, ctx)
        name(conn, ctx)
        proposed = dict(
            conn.execute(
                "select source_hash, proposed_path from files where status = 'proposed'"
            ).fetchall()
        )
        logged = tuple(
            Logged(*entry)
            for entry in conn.execute(
                "select source_hash, rule_id, field, before_hash from sanitize_log"
            ).fetchall()
        )
        conn.rollback()  # the schema is dropped anyway: nothing here is kept
    names = {
        r.source_hash: PurePosixPath(proposed[r.source_hash]).name
        for r in rows
        if r.source_hash in proposed
    }
    return NodesRun(names, logged)


# --- Coverage (TST-020.1): a run that misses one of DOC-027's paths fails ---------------
# Each check reads one row's own name for one coined word. Every message is fixed text.


def expected_cleared(rows: Sequence[Row], rules: Any, fictional_names: bool) -> frozenset[str]:
    """The rows R-SAN-10 must clear: the privacy facts, and no `literal` or `regex` rule
    touches the path (the entity rule's redactions don't block, SAN-010.D8). With
    `naming.fictional_names` off, none (NAME-008.D7)."""
    from classifier.sanitize.rules import sanitize_name

    if not fictional_names:
        return frozenset()
    return frozenset(
        row.source_hash
        for row in rows
        if row.privacy == CLEARED and not sanitize_name(row.path, rules).redactions
    )


def _first_word(text: str) -> str:
    return normalize(text).split("_")[0]


def fill_words(row: Row) -> tuple[str, ...]:
    """The synthetic words the fill can add to a thin row's name: a visual row's drawn words
    in its own visual fields, an original row's lead word. Never a seed."""
    if row.thin == THIN_ORIGINAL:
        return (row.marker,)
    drawn = {*COLORS, *CLOTHING, *SETTINGS}
    return tuple(
        word for f in VISUAL_FIELDS for word in getattr(row.caption, f).split() if word in drawn
    )


def fill_rows(rows: Iterable[Row], thin: str, cleared: frozenset[str]) -> list[Row]:
    """The thin rows the fill must reach: not cleared, on a template the fill runs on."""
    return [
        r
        for r in rows
        if r.thin == thin and r.source_hash not in cleared and r.template in FILL_TEMPLATES
    ]


def _holds(made: dict[str, str], row: Row, word: str) -> bool:
    name = made.get(row.source_hash)
    return name is not None and word in judged_stem(name).split("_")


def check_coverage(rows: Sequence[Row], made: dict[str, str], cleared: frozenset[str]) -> None:
    """DOC-027's paths ran: a cleared row's `{reference}` reaches its name and no other row's
    does, and the fill completed thin names from the visual fields and the original name.

    DOC-032.D1, D2: a missing marker is reported (`fill_report`), not a failure. What still
    fails is a source whose thin rows the fill reached none of: no eligible row's name holds
    any of its own fill words."""

    def holds(row: Row, word: str) -> bool:
        return _holds(made, row, word)

    shown = [r for r in rows if r.source_hash in cleared and r.template in REFERENCE_TEMPLATES]
    if not shown or not all(holds(r, _first_word(r.coin)) for r in shown):
        raise GateRunError(
            "a cleared row's {reference} did not reach its name (R-SAN-10; check "
            "naming.fictional_names): the run did not cover DOC-027"
        )
    if any(holds(r, _first_word(r.coin)) for r in rows if r.source_hash not in cleared):
        raise GateRunError("a {reference} reached the name of a row that is not cleared (R-SAN-10)")
    for thin, source in ((THIN_VISUAL, "the visual fields"), (THIN_ORIGINAL, "the original name")):
        eligible = fill_rows(rows, thin, cleared)
        if not any(any(holds(r, w) for w in fill_words(r)) for r in eligible):
            raise GateRunError(
                f"the R-NAME-14 fill did not complete any thin name from {source}: the run did "
                "not cover DOC-027"
            )


# --- The fill report (DOC-032.D1): report-only, synthetic rows only ---------------------
# Per shape: markers kept and lost, a loss split by whether the run's sanitize_log holds a
# redaction by a loaded `entity` rule of a span of the raw synthetic text holding the marker.
# Fixed text and counts of synthetic rows: never a word, a value, a hash or a row.

REPORT_HEAD = "fill words (synthetic, report-only)"
REPORT_SHAPES = (*VISUAL_SHAPES, THIN_ORIGINAL)


def _marker_source(row: Row) -> tuple[str, tuple[str, ...]]:
    """The raw synthetic text holding the marker and the `sanitize_log` fields it is logged
    under: a caption visual field, or the path (FILENAME, PATH_SEGMENT)."""
    from classifier.sanitize.rules import FILENAME, PATH_SEGMENT

    if row.thin == THIN_ORIGINAL:
        return row.path, (FILENAME, PATH_SEGMENT)
    place = next(f for f in VISUAL_FIELDS if row.marker in getattr(row.caption, f).split())
    return getattr(row.caption, place), (f"caption:{place}",)


def marker_span_hashes(text: str, word: str, key: bytes) -> frozenset[str]:
    """The keyed `before_hash` of every span of `text`, word to word, that holds `word`: an
    entity redaction of the marker is logged under one of them (R-SAN-6)."""
    from classifier.sanitize.rules import before_hash

    spans = [(m.start(), m.end(), m.group()) for m in re.finditer(r"[^\W_]+", text)]
    at = [k for k, (_, _, w) in enumerate(spans) if w.lower() == word.lower()]
    return frozenset(
        before_hash(text[spans[i][0] : spans[j][1]], key)
        for i in range(len(spans))
        for j in range(i, len(spans))
        if any(i <= k <= j for k in at)
    )


def fill_report(
    rows: Sequence[Row],
    made: dict[str, str],
    cleared: frozenset[str],
    logged: Iterable[Logged],
    entity_ids: Iterable[str],
    key: bytes,
) -> list[str]:
    """One line per shape, then the shapes with no kept marker (the "one surviving row per
    shape" condition, report-only). Never changes the exit code (DOC-032.D1)."""
    ids = set(entity_ids)
    by_row: dict[str, list[Logged]] = {}
    for entry in logged:
        if entry.rule_id in ids:
            by_row.setdefault(entry.source_hash, []).append(entry)
    eligible = [*fill_rows(rows, THIN_VISUAL, cleared), *fill_rows(rows, THIN_ORIGINAL, cleared)]
    lines, empty = [], 0
    for shape in REPORT_SHAPES:
        mine = [r for r in eligible if (r.shape or r.thin) == shape]
        kept = sum(_holds(made, r, r.marker) for r in mine)
        recorded = 0
        for r in mine:
            if _holds(made, r, r.marker):
                continue
            text, fields = _marker_source(r)
            hashes = marker_span_hashes(text, r.marker, key)
            entries = by_row.get(r.source_hash, ())
            recorded += any(e.log_field in fields and e.before_hash in hashes for e in entries)
        lost = len(mine) - kept
        empty += kept == 0
        lines.append(
            f"{REPORT_HEAD}: {shape}: {kept} kept, {lost} lost ({recorded} with a recorded "
            f"entity redaction, {lost - recorded} with no recorded redaction)"
        )
    lines.append(f"{REPORT_HEAD}: shapes with no kept marker: {empty} of {len(REPORT_SHAPES)}")
    return lines


def measure_synthetic(
    dsn: str,
    rules_path: Path,
    rules: Any,
    names: Any,
    entity: Any,
    entity_transport: Any,
    detail: bool,
) -> tuple[tuple[bool, str], list[str]]:
    """The synthetic section: the judged line, plus the box-only `--detail` lines."""
    import os
    import tempfile

    from classifier.sanitize.clearing import entity_rule_ids
    from tests.integration.schema_support import migrated_schema

    rows = draw_rows(literal_values(rules.rules), names)
    check_held(rows)
    tokens = replacement_tokens(rules.rules)
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        (base / "source").mkdir()
        (base / "results").mkdir()
        with migrated_schema(dsn) as schema:
            config = _gate_2.load_config(base / "source", str(base / "results"), schema, rules_path)
            served: list[int] = []
            transport = replay_transport(rows, entity_transport, served)
            ran = run_nodes(schema, config, rows, rules, entity, transport)
            cleared = expected_cleared(rows, rules, config.naming.fictional_names)
    check_served(rows, served)
    by_hash = ran.names
    made = list(by_hash.values())
    seeds = [seed for row in rows for seed in row.seeds]
    found = residues(seeds, made, tokens)
    # A run that would pass must have covered DOC-027's paths; a failing one already fails on
    # its public line (judge_names), and keeps that line.
    if len(made) == TOTAL_NAMES and not any(found):
        check_coverage(rows, by_hash, cleared)
    lines = []
    if len(made) == TOTAL_NAMES:  # DOC-032.D1: reported, never judged
        ids = entity_rule_ids(rules)
        lines = fill_report(rows, by_hash, cleared, ran.logged, ids, rules.log_key)
    if detail:
        lines += detail_lines(rows, found, os.environ["SANITIZE_LOG_KEY"].encode())
    return judge_names(len(made), found), lines


def entity_for(config: Any, entity_transport: Any) -> Any:
    """The entity callable as ingest builds it: live Ollama, or a test's transport."""
    from classifier.models.ollama import OllamaClient
    from classifier.sanitize.entity import entity_detector

    if entity_transport is None:
        return _gate_2.real_entity(config)
    return entity_detector(config, OllamaClient.from_env(transport=entity_transport))


def measure(
    dsn: str,
    detail: bool = False,
    rules_path: Path | None = None,
    entity_data: Path = ENTITY_DATA,
    names_path: Path = NAMES_LOCAL,
    entity_transport: Any = None,
) -> tuple[Verdict, list[str]]:
    import tempfile

    from classifier.sanitize.rules import EntityRule

    names = _gate_2.load_entity_names(entity_data)
    with tempfile.TemporaryDirectory() as scratch:
        config = _gate_2.load_config(Path(scratch) / "s", str(Path(scratch) / "r"), dsn)
    if rules_path is None:
        rules_path = Path(config.sanitizer.rules_file)
        rules_path = rules_path if rules_path.is_absolute() else REPO / rules_path
    rules = _gate_2.load_local_rules(rules_path)
    entity = entity_for(config, entity_transport)
    if rules.of_type(EntityRule):
        _gate_2.probe_entity(entity)
    synthetic, lines = measure_synthetic(
        dsn, rules_path, rules, names, entity, entity_transport, detail
    )
    real = measure_real_names(names_path, rules, entity, config.naming)
    return verdict(synthetic, real), lines


def main(
    argv: Sequence[str] | None = None,
    *,
    rules_path: Path | None = None,
    entity_data: Path = ENTITY_DATA,
    names_path: Path = NAMES_LOCAL,
    entity_transport: Any = None,
) -> int:
    """`rules_path`, `entity_data`, `names_path` and `entity_transport` are test seams;
    `make gate-5` passes none."""
    import os

    args = list(sys.argv[1:] if argv is None else argv)
    if any(arg not in ("--detail",) for arg in args):
        print("gate 5 FAIL: usage: gate_5.py [--detail]", file=sys.stderr)
        return 1
    try:
        dsn = os.environ.get("DB_DSN")
        if not dsn:
            raise GateSetupError(
                "DB_DSN is not set: gate 5 needs the throwaway Postgres of the `test` compose "
                "profile. Run it with `make gate-5`."
            )
        result, lines = measure(
            dsn, "--detail" in args, rules_path, entity_data, names_path, entity_transport
        )
    except (GateSetupError, GateRunError) as exc:  # fixed text by construction
        print(f"gate 5 FAIL: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # the type only: a message can carry a value, a path or the DSN
        print(f"gate 5 FAIL: run errored ({type(exc).__name__})", file=sys.stderr)
        return 1
    print("\n".join([*result.lines[:-1], *lines, result.lines[-1]]))
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
