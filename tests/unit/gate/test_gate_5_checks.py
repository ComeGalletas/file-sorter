"""TST-016.1: gate 5's draw, residue matcher, judges and verdict (TST-016.D1, D3, D5).

Synthetic rules, coined values and a fake entity detector only: no sanitize.yaml, no Ollama,
no db. The pipeline below (sanitize the path, sanitize the caption on write, render through
the real templates) is a stand-in for the caption and name nodes, which the runner drives at
`make gate-5` (TST-016.1.3).
"""

import builtins
import dataclasses
import importlib.util
import os
import re
import uuid
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from classifier.config import NamingConfig
from classifier.naming.templates import BUILTINS, Tokens, parse, render
from classifier.sanitize.rules import (
    FILENAME,
    LOG_KEY_ENV,
    EntityRule,
    ExifSettings,
    LiteralRule,
    RegexRule,
    Rules,
    load_rules,
    log_key,
    sanitize_name,
    sanitize_text,
)

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "gate_5.py"
_spec = importlib.util.spec_from_file_location("gate_5_checks", SCRIPT)
assert _spec is not None and _spec.loader is not None
gate_5 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate_5)

KEY_HEX = "00112233445566778899aabbccddeeff"
KEY = log_key({LOG_KEY_ENV: KEY_HEX})
SECRET = "Zyxwq Plonkravel"  # stands in for the human's value: must never surface

# Invented for this test, in entity_synthetic.yaml's shape (no word of FILLER inside).
NAMES = gate_5.entity_names(
    {
        "people": {"first": ["Quorbel", "Ystrava", "Ox"], "last": ["Vantrex", "Odderwick"]},
        "orgs": ["Glimfold Works", "Tarrowby Club"],
        "places": ["Murrowfen Bay", "Ostrivel"],
        "separators": ["_", "-", " ", ".", ""],
    }
)
NAMING = NamingConfig(
    default_template="descriptive", nsfw_template=None, nsfw_prefix="nsfw_", max_len=120
)

EMAIL = RegexRule(id="email", type="regex", pattern=r"[\w.+-]+@[\w-]+\.[\w.]+", replace="[EMAIL]")
PHONE = RegexRule(id="phone", type="regex", pattern=r"\+?\d[\d\s().-]{7,}\d", replace="[PHONE]")
ENTITIES = EntityRule(
    id="entities", type="entity", labels=["PERSON", "ORG", "LOCATION"], replace="[{label}]"
)


def make_rules(pool: Sequence[str] = (SECRET,)) -> Rules:
    literal = LiteralRule(id="mine", type="literal", values=list(pool), replace="[PERSON]")
    return Rules(
        exif=ExifSettings(mode="strip_all"),
        rules=(literal, EMAIL, PHONE, ENTITIES),
        log_key=KEY,
    )


def draw(pool: Sequence[str] = (SECRET,)) -> tuple:
    return gate_5.draw_rows(list(pool), NAMES)


def fake_entity(rows: Sequence) -> Callable[[str, Sequence[str]], list[tuple[str, str]]]:
    """Finds exactly the seeded fictional names, as a perfect detector would."""
    known = {(s.value, s.label) for row in rows for s in row.seeds if s.kind == gate_5.ENTITY}

    def entity(text: str, labels: Sequence[str]) -> list[tuple[str, str]]:
        return [(span, label) for span, label in known if span in text and label in labels]

    return entity


def stand_in_names(rows: Sequence, rules: Rules, *, leak: bool = False) -> list[str]:
    """What the ingest, caption and name nodes do to each row, on the real engine.

    `leak=True` skips every sanitize step: the gate must then find residues.
    """
    entity = fake_entity(rows)
    templates = {**BUILTINS, **gate_5.GATE_TEMPLATES}

    def clean(text: str) -> str:
        return text if leak else sanitize_text(text, FILENAME, rules, entity)[0]

    names = []
    for row in rows:
        if leak:
            original = Path(row.path).stem
        else:
            original = sanitize_name(row.path, rules, entity).stem
        tokens = Tokens(
            short_hash=row.short_hash,
            branch=row.branch,
            seq=row.index + 1,
            subject=clean(row.caption.subject),
            detail=clean(row.caption.detail),
            caption=clean(row.caption.caption),
            tags=tuple(clean(tag) for tag in row.caption.tags),
            format="Photo",
            topic="Qorvexland",
            original_sanitized=original,
            ext="png",
        )
        names.append(render(templates[row.template], tokens, config=NAMING, sanitize=clean))
    return names


def all_seeds(rows: Sequence) -> list:
    return [seed for row in rows for seed in row.seeds]


def visual_seed(row):
    """The row's visual seed, or None on a no-seed shape."""
    return next((s for s in row.seeds if s.place in gate_5.VISUAL_FIELDS), None)


# --- the draw ---------------------------------------------------------------------------


SHARES = {
    ("literal", ""): 200,
    ("contact", "email"): 50,
    ("contact", "phone"): 50,
    ("entity", "PERSON"): 100,
    ("entity", "ORG"): 50,
    ("entity", "LOCATION"): 50,
}


def test_the_draw_is_pinned_and_has_the_fixed_shares() -> None:
    rows = draw()
    assert rows == draw()
    assert len(rows) == gate_5.TOTAL_NAMES == 500
    assert len({row.source_hash for row in rows}) == 500
    assert len({row.short_hash for row in rows}) == 500
    plain = [row for row in rows if row.shape not in ("", gate_5.SEEDED)]
    assert all(len(row.seeds) == 3 for row in plain)  # no visual seed (DOC-030's shapes)
    assert all(len(row.seeds) == 4 for row in rows if row not in plain)
    for at in (0, 1):
        assert Counter((row.seeds[at].kind, row.seeds[at].label) for row in rows) == SHARES
    visual = [s for s in (visual_seed(row) for row in rows) if s is not None]
    # 80 rows plant no visual seed: 8 blocks of 10, one per kind slot each.
    assert Counter((s.kind, s.label) for s in visual) == {
        ("literal", ""): 168,
        ("contact", "email"): 42,
        ("contact", "phone"): 42,
        ("entity", "PERSON"): 84,
        ("entity", "ORG"): 42,
        ("entity", "LOCATION"): 42,
    }
    assert {row.seeds[0].place for row in rows} == {"path"}
    assert {row.seeds[1].place for row in rows} == set(gate_5.CAPTION_FIELDS)
    assert {s.place for s in visual} == set(gate_5.VISUAL_FIELDS)
    assert {row.seeds[-1].place for row in rows} == {"reference"}


def test_the_draw_covers_doc_027s_paths_at_fixed_shares() -> None:
    rows = draw()
    assert Counter(row.privacy for row in rows) == {"cleared": 150, "blocked": 50, "": 300}
    assert Counter(row.thin for row in rows) == {"visual": 100, "original": 100, "": 300}
    # Every template meets every privacy profile and every thin profile.
    for attribute in ("privacy", "thin"):
        values = {getattr(row, attribute) for row in rows}
        assert {(row.template, getattr(row, attribute)) for row in rows} == {
            (t, value) for t in gate_5.TEMPLATE_NAMES for value in values
        }
    cleared = [row for row in rows if row.privacy == "cleared"]
    # TST-020.D2: a cleared row's reference seed is never entity-class.
    assert Counter((r.seeds[-1].kind, r.seeds[-1].label) for r in cleared) == {
        ("literal", ""): 76,  # 150 over the 4-step cycle: the two literal steps run once more
        ("contact", "email"): 37,
        ("contact", "phone"): 37,
    }
    others = [row for row in rows if row.privacy != "cleared"]
    assert {r.seeds[-1].kind for r in others} == {"literal", "contact", "entity"}
    assert all(r.seeds[0].kind == "entity" and "/" not in r.path for r in cleared)
    assert all(r.seeds[0].kind == "literal" for r in rows if r.privacy == "blocked")


def test_every_row_answers_v3s_fields_with_its_seeds_in_place() -> None:
    for row in draw():
        c = row.caption
        assert len(c.colors.split()) <= 3  # CAP-005.1 cuts `colors` to three words
        assert c.reference.startswith(row.coin) and row.coin in gate_5.REFERENCE_COINS
        visual = visual_seed(row)
        if row.shape not in ("", gate_5.SEEDED):
            assert visual is None
            continue  # test_the_no_seed_shapes_hold_only_synthetic_words
        assert visual.value in getattr(c, visual.place)
        if row.thin == "original":  # the fill must pass the visual fields
            assert all(getattr(c, f) in ("", visual.value) for f in gate_5.VISUAL_FIELDS)
            assert row.path.startswith(f"{row.marker} ") and row.marker in gate_5.ORIGINAL_WORDS
        elif row.thin == "visual":
            # NAME-010.D1: the fill reads `clothing` first; its drawn word leads the field.
            assert row.marker == c.clothing.split()[0] and row.marker in gate_5.CLOTHING
        else:
            assert row.marker == ""


NO_SEED_SHAPES = {
    # shape: (the field it fills, its word count, the words it draws from)
    "two-colours": ("colors", 2, gate_5.COLORS),
    "one-colour": ("colors", 1, gate_5.COLORS),
    "two-clothing": ("clothing", 2, gate_5.CLOTHING),
    "two-setting": ("setting", 2, gate_5.SETTINGS),
}


def test_the_thin_visual_rows_take_every_shape_at_fixed_shares() -> None:
    rows = draw()
    assert Counter(row.shape for row in rows) == {
        "": 400, "seeded": 20, "two-colours": 20, "one-colour": 20,
        "two-clothing": 20, "two-setting": 20,
    }  # fmt: skip
    assert all((row.shape != "") == (row.thin == "visual") for row in rows)
    # Each shape meets every kind slot, and the coverage check reads some of its rows.
    for shape in gate_5.VISUAL_SHAPES:
        mine = [row for row in rows if row.shape == shape]
        assert {row.index % len(gate_5.KINDS) for row in mine} == set(range(len(gate_5.KINDS)))
        assert any(
            row.privacy != "cleared" and row.template in gate_5.FILL_TEMPLATES for row in mine
        )


def test_the_seeded_shape_keeps_a_literal_beside_a_colour() -> None:
    """The lead on #356: the joined case the probe found stays in the draw, on a row the
    coverage check reads. The marker is the clothing word, first in the fill (NAME-010.D1)."""
    held_here = [
        row
        for row in draw()
        if row.shape == "seeded"
        and row.privacy != "cleared"
        and row.template in gate_5.FILL_TEMPLATES
        and (seed := visual_seed(row)) is not None
        and seed.kind == "literal"
        and seed.place == "colors"
        and row.caption.colors.startswith(f"{seed.value} ")
        and row.caption.colors.split()[-1] in gate_5.COLORS
        and row.marker == row.caption.clothing.split()[0]
    ]
    assert held_here


def test_the_no_seed_shapes_hold_only_synthetic_words() -> None:
    for row in draw():
        if row.shape not in NO_SEED_SHAPES:
            continue
        field_name, count, pool = NO_SEED_SHAPES[row.shape]
        c = row.caption
        words = getattr(c, field_name).split()
        assert len(words) == count and len(set(words)) == count and set(words) <= set(pool)
        assert row.marker == words[-1]
        assert all(getattr(c, f) == "" for f in gate_5.VISUAL_FIELDS if f != field_name)


TAGGED_IN_THE_TALLY = ("tabard", "quarry", "jetty")  # tagged 5 of 5 alone (#356, TST-020.1.4)


def test_the_visual_fields_draw_no_word_the_tally_saw_tagged() -> None:
    assert not set(TAGGED_IN_THE_TALLY) & {*gate_5.COLORS, *gate_5.CLOTHING, *gate_5.SETTINGS}
    for row in draw():
        words = {w for f in gate_5.VISUAL_FIELDS for w in getattr(row.caption, f).split()}
        assert not words & set(TAGGED_IN_THE_TALLY)


def test_the_coined_words_hold_no_entity_or_filler_word() -> None:
    """A coverage word that held a seed's word would be judged a residue."""
    import yaml

    data = yaml.safe_load(gate_5.ENTITY_DATA.read_text(encoding="utf-8"))
    pool = {w for w in re.findall(r"[a-z]+", yaml.safe_dump(data).lower()) if len(w) >= 3}
    pool |= set(gate_5.FILLER)
    coined = [w for coin in gate_5.REFERENCE_COINS for w in coin.lower().split()]
    coined += [*gate_5.COLORS, *gate_5.CLOTHING, *gate_5.SETTINGS, *gate_5.ORIGINAL_WORDS]
    assert not [(w, p) for w in coined for p in pool if w in p or p in w]


def test_every_template_runs_on_both_branches() -> None:
    rows = draw()
    assert set(gate_5.TEMPLATE_NAMES) == {*BUILTINS, *gate_5.GATE_TEMPLATES}
    assert {(row.template, row.branch) for row in rows} == {
        (name, branch) for name in gate_5.TEMPLATE_NAMES for branch in ("safe", "nsfw")
    }
    for name, template in gate_5.GATE_TEMPLATES.items():
        assert re.fullmatch(r"[a-z][a-z0-9-]{0,31}", name)  # DB-009.1's name rule
        assert parse(template).has_seq  # parses, and collisions number it
    for row in rows:
        want = gate_5.TEMPLATE_FIELD.get(row.template)
        if want is not None:
            assert row.seeds[1].place == want


def test_a_different_seed_draws_differently() -> None:
    assert gate_5.draw_rows([SECRET], NAMES, 1) != gate_5.draw_rows([SECRET], NAMES, 2)


def test_the_draw_looks_the_same_whatever_the_pool_holds() -> None:
    """TST-005.D4: shapes, templates and every non-literal seed are independent of the pool."""
    small, large = draw(["Aaaqz Bbbqz"]), draw([f"Cccqz{i} Dddqz" for i in range(10)])
    for a, b in zip(small, large, strict=True):
        assert (a.template, a.branch, a.source_hash) == (b.template, b.branch, b.source_hash)
        for sa, sb in zip(a.seeds, b.seeds, strict=True):
            assert (sa.kind, sa.label, sa.place) == (sb.kind, sb.label, sb.place)
            if sa.kind != "literal":
                assert sa == sb


def test_an_empty_literal_pool_fails_with_fixed_text() -> None:
    with pytest.raises(gate_5.GateSetupError) as caught:
        gate_5.draw_rows([], NAMES)
    assert "literal" in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None


# --- held before absent -----------------------------------------------------------------


def test_every_seed_is_held_in_its_raw_path_or_caption() -> None:
    rows = draw()
    assert all(gate_5.held(row) for row in rows)
    gate_5.check_held(rows)  # does not raise
    # ...and, where the row's template reads the planted field, the gate's own matcher finds
    # the seed in the raw, unsanitized name.
    names = stand_in_names(rows, make_rules(), leak=True)
    reachable = [s for row in rows for s in row.seeds if reaches(row, s)]
    assert len(reachable) > 300
    assert all(gate_5.residues(reachable, names))


def reaches(row, s) -> bool:
    if s.place == "path":  # the stem only: a folder segment never reaches a name
        return row.template in ("keep-original", "gate-mixed") and "/" not in row.path
    return gate_5.TEMPLATE_FIELD.get(row.template) == s.place


def test_a_seed_that_is_not_held_fails_the_run_with_fixed_text() -> None:
    row = draw()[0]
    lost = dataclasses.replace(row.seeds[0], value="Qzzvorth Nimblequap")
    broken = dataclasses.replace(row, seeds=(lost, row.seeds[1]))
    assert not gate_5.held(broken)
    with pytest.raises(gate_5.GateRunError) as caught:
        gate_5.check_held([broken])
    assert "Qzzvorth" not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None


# --- the matcher (TST-016.D5) -----------------------------------------------------------


def seed(value: str, words: tuple[str, ...] = ()) -> object:
    return gate_5.Seed("literal", "", "path", value, words)


@pytest.mark.parametrize(
    "name",
    [
        "zyxwq_plonkravel",
        "zyxwqplonkravel_001",  # the separator is gone
        "nsfw_qorvex_zyxwq_plonkravel_007",
        "zyxwq__plonkravel",
    ],
)
def test_the_matcher_finds_a_seed_in_normalized_names(name: str) -> None:
    assert gate_5.residues([seed(SECRET)], [name]) == [True]


def test_the_matcher_folds_accents_and_case() -> None:
    assert gate_5.residues([seed("Žélvorq Ünnath")], ["x_zelvorq_unnath_1"]) == [True]


def test_a_near_miss_is_not_a_residue() -> None:
    assert gate_5.residues([seed(SECRET)], ["zyxwq_plonkrave", "plonkravel_zyxwx"]) == [False]


def test_a_person_word_alone_is_a_residue() -> None:
    person = gate_5.Seed("entity", "PERSON", "subject", "Quorbel Vantrex", ("Quorbel", "Vantrex"))
    assert gate_5.residues([person], ["photo_vantrex_001"]) == [True]


def test_every_seed_is_checked_against_every_name() -> None:
    names = ["qorvex_001", "qorvex_002", "zyxwq_plonkravel_003"]
    assert gate_5.residues([seed(SECRET)], names) == [True]


def test_a_whole_word_replacement_token_is_masked_and_a_glued_one_is_not() -> None:
    spelled_like_token = seed("Person")
    tokens = ("[PERSON]",)
    assert gate_5.residues([spelled_like_token], ["qorvex_person_001"], tokens) == [False]
    assert gate_5.residues([spelled_like_token], ["qorvexpersony_001"], tokens) == [True]


def test_a_value_that_normalizes_to_nothing_cannot_be_in_a_name() -> None:
    assert gate_5.probe_pattern("--- ...") is None
    assert gate_5.residues([seed("--- ...")], ["qorvex_001"]) == [False]


# --- TST-018.1: the stem is judged, an allow-listed extension is not ---------------------

SHORT = seed("If")  # a coined short value, spelled inside `.gif`, `.tif` and `.tiff`


@pytest.mark.parametrize("name", ["qorvex_001.gif", "qorvex_001.tif", "nsfw_qorvex_002.tiff"])
def test_a_short_value_inside_an_allow_listed_extension_is_not_a_residue(name: str) -> None:
    assert gate_5.residues([SHORT], [name]) == [False]


@pytest.mark.parametrize("name", ["qorvex_if_001.gif", "qorvexify_001.png", "qorvex_001_if"])
def test_the_same_short_value_in_the_stem_is_a_residue(name: str) -> None:
    assert gate_5.residues([SHORT], [name]) == [True]


@pytest.mark.parametrize("name", ["qorvex_001.ifz", "qorvex_001.gif.ifz", "qorvex_001.zif"])
def test_a_suffix_outside_the_allow_list_stays_judged(name: str) -> None:
    assert gate_5.residues([SHORT], [name]) == [True]


def test_only_the_final_allow_listed_suffix_is_dropped() -> None:
    assert gate_5.judged_stem("qorvex_001.png") == "qorvex_001"
    assert gate_5.judged_stem("qorvex_001.TIFF") == "qorvex_001"
    assert gate_5.judged_stem("qorvex.if.png") == "qorvex.if"
    assert gate_5.judged_stem("qorvex_001.ifz") == "qorvex_001.ifz"
    assert gate_5.judged_stem("qorvex_001") == "qorvex_001"
    assert gate_5.judged_stem(".png") == ".png"  # no stem: nothing to drop


def test_a_named_rows_extension_is_one_of_the_fixed_allow_list(tmp_path: Path) -> None:
    """TST-018.D1 rests on this: ingest copies the source suffix into `files.ext`, but only a
    suffix in `IMAGE_EXTENSIONS` is queued (and so named); any other is skipped. Pins
    Pipeline's ingest (read only) with coined, content-bearing suffixes."""
    from PIL import Image

    from classifier.graph.ingest import _row
    from classifier.graph.ingest_files import IMAGE_EXTENSIONS, Candidate, discover, hash_file

    odd = ["qorvex.zyxwqplonkravel", "qorvex.png.zyxwq", "qorvex.Plonk Ravel", "qorvex"]
    for name in odd:
        (tmp_path / name).write_bytes(b"not an image")
    allowed = tmp_path / "zyxwq.plonkravel.PNG"
    Image.new("RGB", (4, 4), (10, 20, 30)).save(allowed, "PNG")

    found = list(discover(tmp_path))
    candidates = [item for item in found if isinstance(item, Candidate)]
    assert [item.path.name for item in candidates] == [allowed.name]
    assert {item.path.name for item in found} - {allowed.name} == set(odd)
    row = _row(candidates[0], hash_file(allowed))
    assert row["status"] == "queued"
    assert row["ext"] == "png"
    assert f".{row['ext']}" in IMAGE_EXTENSIONS


# --- the stand-in pipeline on the real engine -------------------------------------------


def test_sanitized_rows_leave_no_residue_and_the_gate_passes() -> None:
    rules = make_rules()
    rows = draw()
    names = stand_in_names(rows, rules)
    found = gate_5.residues(all_seeds(rows), names, gate_5.replacement_tokens(rules.rules))
    assert not any(found)
    ok, line = gate_5.judge_names(len(names), found)
    assert ok
    assert line == "names: 500 synthetic names, 0 residual seeded values (required 0): ok"


def test_a_leaking_pipeline_fails_the_gate() -> None:
    rules = make_rules()
    rows = draw()
    names = stand_in_names(rows, rules, leak=True)
    found = gate_5.residues(all_seeds(rows), names, gate_5.replacement_tokens(rules.rules))
    ok, line = gate_5.judge_names(len(names), found)
    assert not ok
    assert line == "names: 500 synthetic names, seeded values survived (required 0): FAIL"
    assert SECRET.casefold() not in line.casefold()


def test_one_rule_dropped_is_caught() -> None:
    """The literal rule left out: the human's own values would reach names."""
    full = make_rules()
    without_literal = Rules(exif=full.exif, rules=(EMAIL, PHONE, ENTITIES), log_key=KEY)
    rows = draw()
    names = stand_in_names(rows, without_literal)
    found = gate_5.residues(all_seeds(rows), names, gate_5.replacement_tokens(full.rules))
    hits = {(s.kind, s.label) for s, hit in zip(all_seeds(rows), found, strict=True) if hit}
    assert hits == {("literal", "")}


# --- the public lines and the verdict (TST-016.D1, D3) ----------------------------------


def test_a_wrong_name_count_fails() -> None:
    assert gate_5.judge_names(499, [False]) == (
        False,
        "names: the run did not make 500 names: FAIL",
    )


def test_the_failing_line_carries_no_residue_count() -> None:
    _, line = gate_5.judge_names(500, [True, True, False])
    assert re.findall(r"\d+", line) == ["500", "0"]


def test_the_exit_follows_the_synthetic_section_only() -> None:
    passed = gate_5.verdict((True, "names: ok"), "real names (box-only, informational): FAIL")
    assert passed.passed
    assert passed.lines[-1] == f"gate 5 PASS: {gate_5.CRITERION}"
    failed = gate_5.verdict((False, "names: FAIL"), "real names (box-only, informational): ok")
    assert not failed.passed
    assert failed.lines[-1].startswith("gate 5 FAIL: ")


def test_the_criterion_says_the_names_are_synthetic() -> None:
    assert "synthetic" in gate_5.CRITERION
    assert "real images" not in gate_5.CRITERION


def test_detail_lines_carry_digests_never_values() -> None:
    rules = make_rules()
    rows = draw()
    names = stand_in_names(rows, rules, leak=True)
    found = gate_5.residues(all_seeds(rows), names)
    lines = gate_5.detail_lines(rows, found, KEY)
    assert lines and len(lines) == sum(found)
    text = "\n".join(lines).casefold()
    for s in all_seeds(rows):
        assert s.value.casefold() not in text
        for word in s.words:
            assert word.casefold() not in text
    for row, name in zip(rows, names, strict=True):
        if row.template != "hash":  # that name is the short hash, which detail lines show
            assert name not in text
    assert all(re.search(r"#[0-9a-f]{12}$", line) for line in lines)
    other = gate_5.detail_lines(rows, found, log_key({LOG_KEY_ENV: "ff" * 16}))
    assert other != lines  # keyed: the digest is not a plain hash of the value


# --- privacy: reprs, the local values in memory only ------------------------------------


def test_reprs_never_show_a_seed_a_path_or_a_caption() -> None:
    rows = draw()
    held_secret = [s for s in all_seeds(rows) if s.kind == "literal"]
    assert held_secret and all(SECRET.split()[1].casefold() in s.value.casefold()
                               for s in held_secret)  # fmt: skip
    for row in rows:
        shown = (repr(row) + repr(row.caption) + "".join(map(repr, row.seeds))).casefold()
        assert "plonkravel" not in shown
        assert row.path.casefold() not in shown
        assert row.caption.subject.casefold() not in shown
        for s in row.seeds:
            assert s.value.casefold() not in shown


def test_local_values_stay_in_memory_and_out_of_the_committed_replay_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lead's approval: a seeded path or caption that holds a local `literal` value is
    built in memory at gate time, never written to the repo or to tests/recordings/."""
    planted = [f"Vq{uuid.uuid4().hex[:8]} Drelmorth", f"Kz{uuid.uuid4().hex[:8]}"]
    rules_file = tmp_path / "sanitize.yaml"
    rules_file.write_text(
        "exif:\n  mode: strip_all\nrules:\n  - id: mine\n    type: literal\n"
        f'    values: [{planted[0]!r}, {planted[1]!r}]\n    replace: "[PERSON]"\n',
        encoding="utf-8",
    )
    rules = load_rules(rules_file, {LOG_KEY_ENV: KEY_HEX})

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the draw wrote to the filesystem")

    real_open = builtins.open

    def read_only_open(file: object, mode: str = "r", *args: object, **kwargs: object):
        if any(flag in mode for flag in "wax+"):
            refuse()
        return real_open(file, mode, *args, **kwargs)  # type: ignore[call-overload]

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "open", read_only_open)
        patch.setattr(Path, "write_text", refuse)
        patch.setattr(Path, "write_bytes", refuse)
        patch.setattr(os, "open", refuse)
        rows = gate_5.draw_rows(gate_5.literal_values(rules.rules), NAMES)
        gate_5.check_held(rows)

    held_values = {s.value.casefold() for s in all_seeds(rows) if s.kind == "literal"}
    for value in planted:
        assert any(value.split()[0].casefold() in v for v in held_values)  # held first
    committed = [SCRIPT, *sorted((REPO / "tests" / "recordings").rglob("*"))]
    for path in committed:
        if path.is_file():
            text = path.read_bytes().decode("utf-8", "replace").casefold()
            for value in planted:
                assert value.split()[0].casefold() not in text, path.name


# --- the box-only real-name section (DOC-020.D2, TST-016.D2, D4) ------------------------
# names_local.example.txt-style placeholders only: coined values in a tmp file, never the
# real fixtures/names_local.txt.

HEAD = "real names (box-only, informational)"
PLANTED_NAMES = (
    "IMG_0001.jpg",
    "Screenshot 2026-01-01 120000.png",
    f"{SECRET} at the quay (2).jpeg",  # a literal value
    f"{SECRET.upper().replace(' ', '_')}_v2.gif",  # the same, respelled
    "vorpq.zinth@qlarvex.invalid.png",  # a regex value (email)
    "call +44 123 456 7890 later.webp",  # a regex value (phone)
    "Quorbel Vantrex birthday.jpg",  # an entity the fake detector finds
)


def names_file(tmp_path: Path, lines: Sequence[str] = PLANTED_NAMES) -> Path:
    path = tmp_path / "names_local.txt"
    body = "# synthetic placeholders\n\n" + "\n".join(lines) + "\n"
    path.write_text(body, encoding="utf-8")
    return path


def real_entity_fake(text: str, labels: Sequence[str]) -> list[tuple[str, str]]:
    return [("Quorbel Vantrex", "PERSON")] if "Quorbel Vantrex" in text else []


def never_shows_a_name(text: str) -> None:
    lowered = text.casefold()
    for name in PLANTED_NAMES:
        assert name.casefold() not in lowered
        assert Path(name).stem.casefold() not in lowered
    for word in ("zyxwq", "plonkravel", "vorpq", "qlarvex", "7890", "quorbel"):
        assert word not in lowered


def measure(path: Path, entity=real_entity_fake) -> str:
    return gate_5.measure_real_names(path, make_rules(), entity, NAMING)


def test_the_planted_names_are_held_and_none_survives(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = names_file(tmp_path)
    held_names = gate_5.read_names_local(path).names
    assert held_names == PLANTED_NAMES  # held: comments and blanks skipped
    rules = make_rules()
    assert gate_5.literal_values(rules.rules) == [SECRET]
    assert gate_5.regex_values(PLANTED_NAMES[4], rules.rules)
    assert gate_5.regex_values(PLANTED_NAMES[5], rules.rules)
    assert measure(path) == f"{HEAD}: ok"
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


def test_an_unsanitized_rendering_fails_and_shows_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import classifier.sanitize.rules as rules_module

    monkeypatch.setattr(rules_module, "sanitize_text", lambda text, *a, **k: (text, []))
    line = measure(names_file(tmp_path))
    assert line == f"{HEAD}: FAIL"
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


@pytest.mark.parametrize("planted", [PLANTED_NAMES[2], PLANTED_NAMES[4], PLANTED_NAMES[5]])
def test_each_kind_of_value_is_caught_on_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, planted: str
) -> None:
    import classifier.sanitize.rules as rules_module

    monkeypatch.setattr(rules_module, "sanitize_text", lambda text, *a, **k: (text, []))
    assert measure(names_file(tmp_path, ["IMG_0001.jpg", planted])) == f"{HEAD}: FAIL"
    assert measure(names_file(tmp_path, ["IMG_0001.jpg"])) == f"{HEAD}: ok"


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        ("missing", "fixtures/names_local.txt is missing (DOC-020.D2)"),
        ("empty", "fixtures/names_local.txt holds no name (DOC-020.D2)"),
        ("latin1", "fixtures/names_local.txt is not UTF-8 text (DOC-020.D2)"),
        ("directory", "fixtures/names_local.txt is not a regular file (DOC-020.D2)"),
        ("symlink", "fixtures/names_local.txt is not a regular file (DOC-020.D2)"),
    ],
)
def test_a_file_problem_fails_the_section_with_fixed_text(
    tmp_path: Path, setup: str, reason: str
) -> None:
    path = tmp_path / "names_local.txt"
    if setup == "empty":
        path.write_text("# only a comment\n\n", encoding="utf-8")
    elif setup == "latin1":
        path.write_bytes(f"{SECRET} \xe9t\xe9.jpg\n".encode("latin-1"))
    elif setup == "directory":
        path.mkdir()
    elif setup == "symlink":
        target = tmp_path / "elsewhere"
        target.mkdir()
        path.symlink_to(names_file(target, ["IMG_0001.jpg"]))
    with pytest.raises(gate_5.RealNamesError) as caught:
        gate_5.read_names_local(path)
    assert str(caught.value) == reason
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert measure(path) == f"{HEAD}: FAIL: {reason}"


def test_a_failing_entity_rule_fails_with_fixed_text(tmp_path: Path) -> None:
    def down(text: str, labels: Sequence[str]) -> list[tuple[str, str]]:
        raise RuntimeError(f"sanitize_entity_unavailable for {text}")  # quotes the name

    line = measure(names_file(tmp_path), entity=down)
    assert line.startswith(f"{HEAD}: FAIL: a name could not be sanitized")
    never_shows_a_name(line)


def test_the_name_list_repr_hides_the_names(tmp_path: Path) -> None:
    held_list = gate_5.read_names_local(names_file(tmp_path))
    assert held_list.names == PLANTED_NAMES
    never_shows_a_name(repr(held_list) + str(held_list))


def test_every_section_line_is_free_of_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import classifier.sanitize.rules as rules_module

    lines = [measure(names_file(tmp_path)), measure(tmp_path / "absent.txt")]
    monkeypatch.setattr(rules_module, "sanitize_text", lambda text, *a, **k: (text, []))
    lines.append(measure(names_file(tmp_path)))
    for line in lines:
        never_shows_a_name(line)
        assert re.fullmatch(rf"{re.escape(HEAD)}: (ok|FAIL(: .*)?)", line)
    assert not re.search(r"\d", "".join(line.split("DOC-020.D2")[0] for line in lines))


def test_the_example_file_holds_placeholders_and_is_read_like_the_real_one() -> None:
    example = gate_5.read_names_local(REPO / "fixtures" / "names_local.example.txt").names
    assert example and all(not name.startswith("#") for name in example)


def test_the_real_file_is_read_only_from_the_gate_path() -> None:
    """The section's path is fixtures/names_local.txt, and nothing at import reads it."""
    assert gate_5.NAMES_LOCAL == REPO / "fixtures" / "names_local.txt"


# --- main --------------------------------------------------------------------------------


def test_main_refuses_unknown_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    assert gate_5.main(["--names-from", "x"]) == 1
    assert capsys.readouterr().err == "gate 5 FAIL: usage: gate_5.py [--detail]\n"


def test_main_without_a_database_fails_with_fixed_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DB_DSN", raising=False)
    assert gate_5.main([]) == 1
    err = capsys.readouterr().err
    assert err.startswith("gate 5 FAIL: DB_DSN is not set") and "make gate-5" in err


# --- the runner's pieces (TST-016.1.3) ---------------------------------------------------


def test_every_row_has_its_own_colour_code_and_reads_back() -> None:
    codes = {gate_5.code_of(i) for i in range(gate_5.TOTAL_NAMES)}
    assert len(codes) == gate_5.TOTAL_NAMES
    for i in range(gate_5.TOTAL_NAMES):
        red, green, _ = gate_5.code_of(i)
        assert gate_5.index_of(red, green) == i
        # JPEG may move a solid colour by a few steps: the nearest code still wins.
        assert gate_5.index_of(red + 3, green - 3) == i


def _image_body(index: int, model: str) -> dict:
    import base64
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), gate_5.code_of(index)).save(buffer, "JPEG", quality=85)
    return {"model": model, "images": [base64.b64encode(buffer.getvalue()).decode()]}


def test_the_replay_answers_each_image_with_its_own_rows_caption() -> None:
    import httpx

    rows = draw()
    transport = gate_5.replay_transport(rows)
    with httpx.Client(transport=transport, base_url="http://ollama") as client:
        for index in (0, 1, 24, 25, 499):
            body = _image_body(index, "vlm-model")
            answer = client.post("/api/generate", json=body).json()["response"]
            import json

            said = json.loads(answer)
            caption = rows[index].caption
            assert said["subject"] == caption.subject
            assert said["caption"] == caption.caption
            assert tuple(said["tags"]) == caption.tags
            for key in ("colors", "clothing", "setting", "reference"):  # TST-020.1
                assert said[key] == getattr(caption, key)


def test_the_replay_routes_on_images_not_on_the_model_tag() -> None:
    import httpx

    seen: list[str] = []

    def entity(request: httpx.Request) -> httpx.Response:
        seen.append("entity")
        return httpx.Response(200, json={"response": "{}"})

    transport = gate_5.replay_transport(draw(), httpx.MockTransport(entity))
    with httpx.Client(transport=transport, base_url="http://ollama") as client:
        client.post("/api/generate", json={"model": "text-model", "prompt": "x"})
        client.post("/api/generate", json=_image_body(3, "vlm-model"))
        # The same tag on a caption call: it still has images, so it is still a replay.
        same = client.post("/api/generate", json=_image_body(3, "text-model"))
        assert "response" in same.json()
    assert seen == ["entity"]


def test_the_replay_refuses_an_image_that_is_no_rows_code() -> None:
    import httpx

    transport = gate_5.replay_transport(draw())
    with httpx.Client(transport=transport, base_url="http://ollama") as client:
        assert client.post("/api/generate", json=_image_body(900, "vlm")).status_code == 500


def test_the_working_copy_names_hold_nothing_of_the_path(tmp_path: Path) -> None:
    rows = draw()
    for row in rows[:12]:
        gate_5.write_working_copy(tmp_path, row)
    names = " ".join(p.name for p in tmp_path.iterdir())
    assert SECRET.lower() not in names.lower()
    assert all(
        p.name.startswith(row.source_hash)
        for p, row in zip(
            sorted(tmp_path.iterdir()), sorted(rows[:12], key=lambda r: r.source_hash), strict=True
        )
    )


def test_no_committed_replay_data_holds_a_value_from_a_local_rules_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lead's privacy point on the draw: the seeded captions are built in memory from the
    local `literal` values, and nothing under tests/recordings/ or scripts/ may hold one."""
    planted = f"Vrethkol{uuid.uuid4().hex[:8]} Plonkarn"
    rules_file = tmp_path / "sanitize.yaml"
    rules_file.write_text(
        "exif:\n  mode: strip_all\nrules:\n"
        f"  - id: mine\n    type: literal\n    values: ['{planted}']\n    replace: '[PERSON]'\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(LOG_KEY_ENV, KEY_HEX)
    values = gate_5.literal_values(load_rules(rules_file).rules)
    assert values == [planted]
    rows = draw(values)
    assert any(
        planted.lower().split()[0] in row.caption.caption.lower()
        or any(s.value == planted for s in row.seeds)
        for row in rows
    )  # held in memory
    needle = planted.split()[0].lower()
    for folder in (REPO / "tests" / "recordings", REPO / "scripts", REPO / "eval" / "data"):
        for path in folder.rglob("*"):
            if path.is_file() and path.suffix in {".py", ".json", ".yaml", ".yml", ".md", ".txt"}:
                assert needle not in path.read_text(encoding="utf-8", errors="ignore").lower()


def test_the_replay_records_each_row_it_answers() -> None:
    import httpx

    served: list[int] = []
    transport = gate_5.replay_transport(draw(), served=served)
    with httpx.Client(transport=transport, base_url="http://ollama") as client:
        for index in (7, 3, 7):
            client.post("/api/generate", json=_image_body(index, "vlm-model"))
        client.post("/api/generate", json=_image_body(900, "vlm-model"))  # no row: not served
    assert served == [7, 3, 7]


def test_check_served_wants_every_row_exactly_once() -> None:
    rows = draw()
    every = [row.index for row in rows]
    gate_5.check_served(rows, list(reversed(every)))  # order does not matter
    for bad in (every[:-1], [*every, 0], [0] * len(every)):
        with pytest.raises(gate_5.GateRunError) as caught:
            gate_5.check_served(rows, bad)
        assert "exactly once" in str(caught.value)
        assert caught.value.__cause__ is None and caught.value.__context__ is None


# --- DOC-027's paths (TST-020.1) ----------------------------------------------------------


def test_the_cleared_rows_are_the_ones_r_san_10_must_clear() -> None:
    rows, rules = draw(), make_rules()
    cleared = gate_5.expected_cleared(rows, rules, fictional_names=True)
    assert cleared == {row.source_hash for row in rows if row.privacy == "cleared"}
    # A blocked row has the same facts, but a literal rule redacts its name (SAN-010.D8).
    for row in rows:
        if row.privacy == "blocked":
            assert sanitize_name(row.path, rules).redactions
    assert gate_5.expected_cleared(rows, rules, fictional_names=False) == frozenset()


def test_a_cleared_row_whose_path_a_deterministic_rule_takes_is_not_expected_cleared() -> None:
    rows = draw()
    row = next(r for r in rows if r.privacy == "cleared")
    rules = make_rules((SECRET, row.seeds[0].value))  # a local literal that names it
    assert row.source_hash not in gate_5.expected_cleared(rows, rules, fictional_names=True)


def test_a_lost_visual_or_reference_seed_fails_held() -> None:
    row = draw()[0]
    for at in (2, 3):
        lost = dataclasses.replace(row.seeds[at], value="Qzzvorth Nimblequap")
        seeds = tuple(lost if i == at else s for i, s in enumerate(row.seeds))
        assert not gate_5.held(dataclasses.replace(row, seeds=seeds))


def render_row(row, rules: Rules, entity, cleared: bool) -> str:
    """The name node's render for one row (R-SAN-7 re-check, R-NAME-9, the R-NAME-14 fill),
    on captions sanitized as the caption node does: a stand-in, without collisions."""
    from classifier.naming.templates import render_name

    def clean(text: str) -> str:
        return sanitize_text(text, FILENAME, rules, entity)[0]

    def deterministic(text: str) -> str:
        return sanitize_text(text, FILENAME, rules, None)[0]

    c = row.caption
    tokens = Tokens(
        short_hash=row.short_hash,
        branch=row.branch,
        subject=clean(c.subject),
        detail=clean(c.detail),
        caption=clean(c.caption),
        tags=tuple(clean(tag) for tag in c.tags),
        colors=clean(c.colors),
        clothing=clean(c.clothing),
        setting=clean(c.setting),
        reference=deterministic(c.reference) if cleared else "",
        format="Photo",
        topic="Qorvexland",
        original_sanitized=sanitize_name(row.path, rules, entity).stem,
        ext="png",
    )
    templates = dict(BUILTINS)
    templates.update(gate_5.GATE_TEMPLATES)
    return render_name(
        templates[row.template],
        tokens,
        config=NAMING,
        sanitize=clean,
        sanitize_generated=deterministic,
        placeholder_words=rules.placeholder_words(),
        fill=row.template not in ("category-seq", "keep-original", "hash"),
    ).stem


def coverage_names() -> tuple[tuple, dict[str, str], frozenset[str]]:
    rows, rules = draw(), make_rules()
    entity = fake_entity(rows)
    cleared = gate_5.expected_cleared(rows, rules, fictional_names=True)
    made = {r.source_hash: render_row(r, rules, entity, r.source_hash in cleared) for r in rows}
    return rows, made, cleared


def test_the_draw_reaches_every_path_on_the_real_templates() -> None:
    """The stand-in names pass the coverage check: thin rows are filled from the visual fields
    and from the original name, and cleared rows show their reference, no other row does."""
    rows, made, cleared = coverage_names()
    gate_5.check_coverage(rows, made, cleared)
    assert not any(gate_5.residues(all_seeds(rows), list(made.values()), ("[PERSON]",)))


def assert_fixed_coverage_failure(rows, made, cleared, words: str) -> None:
    with pytest.raises(gate_5.GateRunError) as caught:
        gate_5.check_coverage(rows, made, cleared)
    message = str(caught.value)
    assert words in message
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    for coin in gate_5.REFERENCE_COINS:  # fixed text: never a coined word or a name
        assert all(w not in message.lower() for w in coin.lower().split())


def test_a_run_with_no_reference_shown_fails_coverage() -> None:
    rows, made, cleared = coverage_names()
    assert_fixed_coverage_failure(rows, made, frozenset(), "did not reach its name")
    # One cleared row's reference missing is enough.
    row = next(r for r in rows if r.source_hash in cleared and r.template == "descriptive")
    word = gate_5.normalize(row.coin).split("_")[0]
    broken = dict(made)
    broken[row.source_hash] = made[row.source_hash].replace(word, "qq")
    assert_fixed_coverage_failure(rows, broken, cleared, "did not reach its name")


def test_a_reference_on_a_row_that_is_not_cleared_fails_coverage() -> None:
    rows, made, cleared = coverage_names()
    row = next(r for r in rows if r.privacy == "blocked")
    shown = dict(made)
    shown[row.source_hash] = gate_5.normalize(row.coin) + "_" + made[row.source_hash]
    assert_fixed_coverage_failure(rows, shown, cleared, "not cleared")


def without_fill_words(made: dict[str, str], row) -> None:
    """`row`'s name with every fill word of its own replaced: the fill did not reach it."""
    stem = made[row.source_hash]
    for word in gate_5.fill_words(row):
        stem = "_".join("qq" if w == word else w for w in stem.split("_"))
    made[row.source_hash] = stem


@pytest.mark.parametrize(
    ("thin", "source"), [("visual", "visual fields"), ("original", "original name")]
)
def test_no_thin_row_filled_at_all_fails_coverage(thin: str, source: str) -> None:
    """DOC-032.D2: a source the fill reached on no row still fails, with fixed text."""
    rows, made, cleared = coverage_names()
    eligible = gate_5.fill_rows(rows, thin, cleared)
    unfilled = dict(made)
    for row in eligible:
        without_fill_words(unfilled, row)
    assert_fixed_coverage_failure(rows, unfilled, cleared, "did not complete any thin name")
    assert_fixed_coverage_failure(rows, unfilled, cleared, source)
    missing = {h: n for h, n in made.items() if h not in {r.source_hash for r in eligible}}
    assert_fixed_coverage_failure(rows, missing, cleared, source)
    # One row the fill reached is enough.
    unfilled[eligible[-1].source_hash] = made[eligible[-1].source_hash]
    gate_5.check_coverage(rows, unfilled, cleared)


def test_a_draw_with_no_eligible_thin_row_fails_coverage() -> None:
    rows, made, cleared = coverage_names()
    flat = tuple(dataclasses.replace(r, thin="", shape="", marker="") for r in rows)
    assert_fixed_coverage_failure(flat, made, cleared, "visual fields")


def lose_marker(lost: dict[str, str], made: dict[str, str], row) -> None:
    lost[row.source_hash] = "_".join(
        "qq" if w == row.marker else w for w in made[row.source_hash].split("_")
    )


def loss_tail(lost: int, recorded: int, unrecorded: int) -> str:
    return (
        f"{lost} lost ({recorded} with a recorded entity redaction, "
        f"{unrecorded} with no recorded redaction)"
    )


def report(rows, made, cleared, logged=()) -> list[str]:
    return gate_5.fill_report(rows, made, cleared, logged, ["entities"], KEY)


def report_line(lines: list[str], shape: str) -> str:
    return next(line for line in lines if line.startswith(f"{gate_5.REPORT_HEAD}: {shape}: "))


def first_fill_row(rows, cleared, shape: str):
    thin = "original" if shape == "original" else "visual"
    return next(r for r in gate_5.fill_rows(rows, thin, cleared) if (r.shape or r.thin) == shape)


@pytest.mark.parametrize("shape", gate_5.REPORT_SHAPES)
def test_a_lost_marker_is_reported_not_failed(shape: str) -> None:
    """DOC-032.D1: one row without its marker passes, and the report counts it lost, with no
    recorded redaction when the run logged none."""
    rows, made, cleared = coverage_names()
    row = first_fill_row(rows, cleared, shape)
    assert row.marker in gate_5.judged_stem(made[row.source_hash]).split("_")
    mine = [r for r in gate_5.fill_rows(rows, row.thin, cleared) if (r.shape or r.thin) == shape]
    before = report_line(report(rows, made, cleared), shape)
    assert before.endswith(f": {len(mine)} kept, " + loss_tail(0, 0, 0))
    lost = dict(made)
    lose_marker(lost, made, row)
    gate_5.check_coverage(rows, lost, cleared)  # no raise
    after = report_line(report(rows, lost, cleared), shape)
    assert after.endswith(f": {len(mine) - 1} kept, " + loss_tail(1, 0, 1))


def logged_for(row, value: str, rule_id: str = "entities", log_field: str | None = None):
    from classifier.sanitize.rules import before_hash

    _, fields = gate_5._marker_source(row)
    return gate_5.Logged(row.source_hash, rule_id, log_field or fields[0], before_hash(value, KEY))


@pytest.mark.parametrize("shape", gate_5.REPORT_SHAPES)
def test_a_loss_the_log_explains_is_counted_as_recorded(shape: str) -> None:
    rows, made, cleared = coverage_names()
    row = first_fill_row(rows, cleared, shape)
    lost = dict(made)
    lose_marker(lost, made, row)
    tail = loss_tail(1, 1, 0)
    line = report_line(report(rows, lost, cleared, [logged_for(row, row.marker)]), shape)
    assert line.endswith(tail)
    # A span holding the marker, as a joined tag would log it, counts too.
    text, _ = gate_5._marker_source(row)
    first = re.search(r"[^\W_]+", text)
    assert first is not None
    end = max(m.end() for m in re.finditer(r"[^\W_]+", text) if m.group() == row.marker)
    span = text[first.start() : end]
    assert report_line(report(rows, lost, cleared, [logged_for(row, span)]), shape).endswith(tail)


def test_a_log_entry_that_is_not_the_markers_does_not_count() -> None:
    """A seed's own redaction in the marker's field, a literal rule's, or another field's,
    leaves the loss with no recorded redaction."""
    rows, made, cleared = coverage_names()
    row = first_fill_row(rows, cleared, gate_5.SEEDED)
    lost = dict(made)
    lose_marker(lost, made, row)
    seed = visual_seed(row)
    entries = [
        logged_for(row, seed.value),  # the seed, not the marker
        logged_for(row, row.marker, rule_id="mine"),  # not an entity rule
        logged_for(row, row.marker, log_field=FILENAME),  # not the marker's field
    ]
    line = report_line(report(rows, lost, cleared, entries), gate_5.SEEDED)
    assert line.endswith(loss_tail(1, 0, 1))


def test_a_shape_with_no_kept_marker_is_reported_not_failed() -> None:
    """The "one surviving row per shape" condition is report-only (DOC-032)."""
    rows, made, cleared = coverage_names()
    none_kept = f"{gate_5.REPORT_HEAD}: shapes with no kept marker"
    assert report(rows, made, cleared)[-1] == f"{none_kept}: 0 of 6"
    lost = dict(made)
    for row in gate_5.fill_rows(rows, "visual", cleared):
        if row.shape == gate_5.TWO_SETTING:
            lose_marker(lost, made, row)
    gate_5.check_coverage(rows, lost, cleared)  # no raise: other rows were filled
    lines = report(rows, lost, cleared)
    assert lines[-1] == f"{none_kept}: 1 of 6"
    assert ": two-setting: 0 kept, " in report_line(lines, gate_5.TWO_SETTING)


def test_the_report_is_fixed_text_and_counts_only() -> None:
    rows, made, cleared = coverage_names()
    lines = report(rows, made, cleared)
    assert len(lines) == len(gate_5.REPORT_SHAPES) + 1
    words = {*gate_5.COLORS, *gate_5.CLOTHING, *gate_5.SETTINGS, *gate_5.ORIGINAL_WORDS, SECRET}
    words |= {w for coin in gate_5.REFERENCE_COINS for w in coin.split()}
    for line in lines:
        assert re.fullmatch(r"[a-z0-9 ,:()\-]+", line), line
        assert not any(w.lower() in line.lower().split() for w in words)
