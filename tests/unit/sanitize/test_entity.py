"""SAN-001.3: the entity rule on top of MOD-001.2's detector, failing closed (SAN-001.D2, D6).

A fake detector, or the real `detect_entities` on an `httpx.MockTransport`: never Ollama.
Synthetic strings only, and nothing is recorded (SAN-001.D10). Hosts carry no port (tier audit).
"""

import json
import logging
import traceback
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
import yaml

from classifier.config import Config
from classifier.models.ollama import OllamaClient, OllamaCutOff, OllamaError
from classifier.models.text_llm import Entity
from classifier.sanitize.entity import (
    CUT_OFF_REASON,
    ENTITY_REASON,
    EntityCutOffError,
    EntityDetector,
    EntityUnavailableError,
    check_backend,
    entity_detector,
)
from classifier.sanitize.exif import RESIDUAL_REASON
from classifier.sanitize.rules import (
    _WORD,
    FILENAME,
    EntityRule,
    ExifSettings,
    LiteralRule,
    Redaction,
    RegexRule,
    Rules,
    SanitizeConfigError,
    before_hash,
    load_rules,
    sanitize_name,
    sanitize_text,
    sanitize_visual,
)

REPO = Path(__file__).resolve().parents[3]
KEY = b"00112233445566778899aabbccddeeff"
SECRET = "Qorvex Thimbledrop"  # made up; must never surface outside the returned spans
TEXT = f"{SECRET}_at_Brakmoor_Works_0007"


def client(handler: Callable[[httpx.Request], httpx.Response] | None = None) -> OllamaClient:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError("the fake detector must not reach the transport")

    return OllamaClient("http://ollama", transport=httpx.MockTransport(handler or refuse))


class Fake:
    """A detector that records its calls and answers, or raises, as told."""

    def __init__(self, answer: object = (), raises: BaseException | None = None) -> None:
        self.answer = answer
        self.raises = raises
        self.calls: list[tuple[str, tuple[str, ...], str]] = []

    def __call__(self, text, labels, *, client, model):
        self.calls.append((text, tuple(labels), model))
        if self.raises is not None:
            raise self.raises
        return list(self.answer) if isinstance(self.answer, tuple) else self.answer


def detector(fake: Fake) -> EntityDetector:
    return EntityDetector(client=client(), model="tag:1b", detect=fake)


def rules(*extra) -> Rules:
    entity = EntityRule(id="ner", type="entity", labels=["PERSON", "ORG"], replace="[{label}]")
    return Rules(exif=ExifSettings(mode="strip_all"), rules=(*extra, entity), log_key=KEY)


def config(**sanitizer) -> Config:
    data = yaml.safe_load((REPO / "config.yaml").read_text(encoding="utf-8"))
    data["sanitizer"].update(sanitizer)
    return Config.model_validate(data)


def assert_clean(error: BaseException) -> None:
    """Fixed text, nothing chained, and the secret nowhere in the whole traceback."""
    assert isinstance(error, EntityUnavailableError)
    assert error.reason == ENTITY_REASON == "sanitize_entity_unavailable"
    assert str(error) == "entity detection failed: sanitize_entity_unavailable"
    assert error.__cause__ is None
    assert error.__context__ is None
    shown = "".join(traceback.format_exception(error)) + repr(error)
    for word in SECRET.split():
        assert word not in shown


# --- the adapter --------------------------------------------------------------------------


def test_spans_pass_through_as_pairs() -> None:
    fake = Fake((Entity(SECRET, "PERSON"), Entity("Brakmoor_Works", "ORG")))
    got = detector(fake)(TEXT, ["PERSON", "ORG"])
    assert got == [(SECRET, "PERSON"), ("Brakmoor_Works", "ORG")]
    assert fake.calls == [(TEXT, ("PERSON", "ORG"), "tag:1b")]


@pytest.mark.parametrize(
    "entity",
    [
        Entity("Qorvex  Thimbledrop", "PERSON"),  # not literally in the text
        Entity("", "PERSON"),
        Entity("   ", "PERSON"),
        Entity(SECRET, "LOCATION"),  # a label that wasn't asked for
    ],
)
def test_spans_outside_the_text_or_the_labels_are_dropped(entity: Entity) -> None:
    assert detector(Fake((entity,)))(TEXT, ["PERSON", "ORG"]) == []


def test_no_entities_is_an_empty_list() -> None:
    assert detector(Fake())(TEXT, ["PERSON"]) == []


def test_repr_shows_the_model_only() -> None:
    fake = Fake((Entity(SECRET, "PERSON"),))
    adapter = detector(fake)
    adapter(TEXT, ["PERSON"])
    assert repr(adapter) == "EntityDetector(model='tag:1b')"


# --- failing closed (SAN-001.D2) ----------------------------------------------------------


@pytest.mark.parametrize(
    "raised",
    [
        OllamaError(f"cannot reach Ollama: {SECRET}"),
        TimeoutError(SECRET),
        ValueError(f"unknown entity labels [{SECRET!r}]"),
        RuntimeError(SECRET),
        UnicodeEncodeError("utf-8", SECRET, 0, 1, "surrogates not allowed"),
        KeyError(SECRET),
    ],
)
def test_any_detector_exception_becomes_one_unchained_error(raised: Exception) -> None:
    with pytest.raises(EntityUnavailableError) as info:
        detector(Fake(raises=raised))(TEXT, ["PERSON"])
    assert_clean(info.value)


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {"entities": [{"text": SECRET, "label": "PERSON"}]},
        (SECRET,),
        ((SECRET, "PERSON"),),
        ({"text": SECRET, "label": "PERSON"},),
        (Entity(SECRET, "PERSON"), None),
        (Entity(42, "PERSON"),),  # type: ignore[arg-type]
        (Entity(SECRET, None),),  # type: ignore[arg-type]
        SECRET,
    ],
)
def test_an_answer_out_of_shape_fails_closed(answer: object) -> None:
    with pytest.raises(EntityUnavailableError) as info:
        detector(Fake(answer))(TEXT, ["PERSON"])
    assert_clean(info.value)


def test_base_exceptions_escape() -> None:
    # The replay's RecordingError is a BaseException: a missing recording must fail the test,
    # not pass as a fail-closed file (lead, #52).
    class Missing(BaseException):
        pass

    with pytest.raises(Missing):
        detector(Fake(raises=Missing()))(TEXT, ["PERSON"])
    with pytest.raises(KeyboardInterrupt):
        detector(Fake(raises=KeyboardInterrupt()))(TEXT, ["PERSON"])


def test_a_lone_surrogate_in_the_text_still_fails_with_the_typed_error() -> None:
    text = f"{SECRET}\udcff_0007"
    with pytest.raises(EntityUnavailableError) as info:
        detector(Fake(raises=UnicodeEncodeError("utf-8", text, 19, 20, "bad")))(text, ["PERSON"])
    assert_clean(info.value)
    assert detector(Fake((Entity(SECRET, "PERSON"),)))(text, ["PERSON"]) == [(SECRET, "PERSON")]


def test_nothing_is_logged_or_printed(caplog, capsys) -> None:
    caplog.set_level(logging.DEBUG)
    detector(Fake((Entity(SECRET, "PERSON"),)))(TEXT, ["PERSON"])
    with pytest.raises(EntityUnavailableError):
        detector(Fake(raises=OllamaError(SECRET)))(TEXT, ["PERSON"])
    out = capsys.readouterr()
    for word in SECRET.split():
        assert word not in caplog.text + out.out + out.err


# --- wired into sanitize_text / sanitize_name (R-SAN-4) -----------------------------------


def test_redacts_after_literal_and_regex_and_sees_only_their_output() -> None:
    literal = LiteralRule(id="who", type="literal", values=["Brakmoor"], replace="[L]")
    regex = RegexRule(id="num", type="regex", pattern=r"\d{4}", replace="[N]")
    fake = Fake((Entity(SECRET, "PERSON"), Entity("Works", "ORG")))
    clean, found = sanitize_text(TEXT, FILENAME, rules(literal, regex), detector(fake))
    assert clean == "[PERSON]_at_[L]_[ORG]_[N]"
    assert fake.calls == [(f"{SECRET}_at_[L]_Works_[N]", ("PERSON", "ORG"), "tag:1b")]
    assert [r.rule_id for r in found] == ["who", "num", "ner", "ner"]
    assert found[2].before_hash == before_hash(SECRET, KEY)
    assert all(SECRET not in repr(r) for r in found)


def test_a_failure_leaves_no_partly_redacted_name() -> None:
    fake = Fake(raises=OllamaError(SECRET))
    with pytest.raises(EntityUnavailableError) as info:
        sanitize_name(f"Trip_Brakmoor/{SECRET}.jpg", rules(), detector(fake))
    assert_clean(info.value)


# --- the real detector on a fake transport (pins MOD-001.2's signature and errors) --------


def ollama_answering(answer: object) -> OllamaClient:
    return client(lambda request: httpx.Response(200, json={"response": json.dumps(answer)}))


def test_the_real_detector_through_a_mock_transport() -> None:
    answer = {
        "entities": [{"text": SECRET, "label": "PERSON"}, {"text": "Velquor", "label": "ORG"}]
    }
    adapter = EntityDetector(client=ollama_answering(answer), model="tag:1b")
    assert adapter(TEXT, ["PERSON", "ORG"]) == [(SECRET, "PERSON")]


def _raise(exc: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return handler


@pytest.mark.parametrize(
    "handler",
    [
        _raise(httpx.ConnectError(SECRET)),
        _raise(httpx.ReadTimeout(SECRET)),
        lambda request: httpx.Response(500, text=SECRET),
        lambda request: httpx.Response(200, text=SECRET),
        lambda request: httpx.Response(200, json={"response": SECRET}),
        lambda request: httpx.Response(200, json={"response": "{}"}),
        lambda request: httpx.Response(200, json={"response": json.dumps({"entities": [SECRET]})}),
    ],
    ids=[
        "connect",
        "timeout",
        "http-500",
        "not-json",
        "answer-not-json",
        "no-list",
        "bad-item",
    ],
)
def test_the_real_detector_fails_closed(handler) -> None:
    adapter = EntityDetector(client=client(handler), model="tag:1b")
    with pytest.raises(EntityUnavailableError) as info:
        adapter(TEXT, ["PERSON"])
    assert_clean(info.value)


# --- the backend (SAN-001.D6) -------------------------------------------------------------


def test_local_backend_builds_a_detector_on_models_text_llm() -> None:
    cfg = config(backend="local")
    adapter = entity_detector(cfg, client())
    assert adapter.model == cfg.models.text_llm


def test_claude_backend_fails_fast_naming_the_key() -> None:
    with pytest.raises(SanitizeConfigError, match=r"sanitizer\.backend") as info:
        entity_detector(config(backend="claude"), client())
    assert info.value.__cause__ is None and info.value.__context__ is None
    check_backend(config(backend="local"))


def test_the_two_fail_closed_reasons_are_distinct() -> None:
    # SAN-001.4 maps both to `error` (SAN-001.D2).
    assert {ENTITY_REASON, RESIDUAL_REASON} == {
        "sanitize_entity_unavailable",
        "sanitize_metadata_residual",
    }


# --- SAN-005.D2: a cut-off answer has its own fixed reason --------------------------------


def cut_off(request: httpx.Request) -> httpx.Response:
    body = {"response": '{"entities": []}', "done_reason": "length"}
    return httpx.Response(200, json=body)


def test_a_cut_off_answer_raises_its_own_unchained_reason() -> None:
    adapter = EntityDetector(client=client(cut_off), model="tag:1b")
    with pytest.raises(EntityCutOffError) as info:
        adapter(TEXT, ["PERSON"])
    error = info.value
    assert isinstance(error, EntityUnavailableError)  # every handler of the base still works
    assert error.reason == CUT_OFF_REASON == "sanitize_entity_cut_off"
    assert str(error) == "entity detection failed: sanitize_entity_cut_off"
    assert error.__cause__ is None and error.__context__ is None
    shown = "".join(traceback.format_exception(error)) + repr(error)
    for word in SECRET.split():
        assert word not in shown
    assert "prompt" not in shown and "tag:1b" not in shown  # the client's message is not kept


def test_the_clients_cut_off_is_the_typed_error_the_detector_catches() -> None:
    # MOD-005.2: the type, not the wording, is the contract with the real client (MOD-005.1).
    with pytest.raises(OllamaCutOff) as info:
        client(cut_off).generate_json("tag:1b", "p", {"type": "object"}, {}, "5m")
    assert isinstance(info.value, OllamaError)


def test_a_typed_cut_off_from_the_detector_gives_the_cut_off_reason() -> None:
    # The type alone decides: a reworded message keeps the reason (MOD-005.2).
    raised = OllamaCutOff("zorblat quennix vashtup")
    with pytest.raises(EntityCutOffError) as info:
        detector(Fake(raises=raised))(TEXT, ["PERSON"])
    assert info.value.reason == CUT_OFF_REASON
    assert info.value.__cause__ is None and info.value.__context__ is None
    assert "zorblat" not in "".join(traceback.format_exception(info.value))


CUT_OFF_WORDING = "Ollama's answer was cut off at the token limit (model 'tag:1b')"


@pytest.mark.parametrize(
    "raised",
    [
        OllamaError("Ollama timed out (model 'tag:1b', prompt 0a1b2c3d): ReadTimeout"),
        OllamaError("cannot reach Ollama (model 'tag:1b', prompt 0a1b2c3d): ConnectError"),
        OllamaError("Ollama's answer is not valid JSON (model 'tag:1b', prompt 0a1b2c3d)"),
        OllamaError(CUT_OFF_WORDING),  # MOD-005.2: the wording alone is not a cut-off
        ValueError(CUT_OFF_WORDING),  # nor on a non-Ollama error
    ],
)
def test_every_other_failure_keeps_the_unavailable_reason(raised: Exception) -> None:
    with pytest.raises(EntityUnavailableError) as info:
        detector(Fake(raises=raised))(TEXT, ["PERSON"])
    assert type(info.value) is EntityUnavailableError
    assert_clean(info.value)


def test_the_cut_off_reason_is_registered_and_fits_runs_counts_for_each_node() -> None:
    import re

    from classifier.db.models import RUN_COUNT_FIELD
    from classifier.graph import errors as graph_errors
    from classifier.graph import nodes  # noqa: F401  (importing registers every node's reasons)
    from classifier.graph.caption import CaptionResult
    from classifier.graph.name import NameResult
    from classifier.graph.run_record import flatten
    from classifier.graph.sanitize import ENTITY_CUT_OFF, SanitizeResult

    assert ENTITY_CUT_OFF == CUT_OFF_REASON in graph_errors._REASONS
    for node, kind in (
        ("sanitize", SanitizeResult),
        ("caption", CaptionResult),
        ("name", NameResult),
    ):
        result = kind(errored=1, by_reason={CUT_OFF_REASON: 1})
        keys = flatten(node, result)
        assert keys["errored_entity_cut_off"] == 1, node
        assert all(re.fullmatch(RUN_COUNT_FIELD, key) for key in keys), node


# --- SAN-008.1: the entity keep list, loading (R-SAN-9, SAN-008.D1, D3) -------------------

KEEP_A = "Vornish Plimquat"  # made-up keep entries
KEEP_B = "Grelmid"
LOG_ENV = {"SANITIZE_LOG_KEY": "00112233445566778899aabbccddeeff"}


def rules_file(tmp_path: Path, **entity: object) -> Path:
    rule = {"id": "ner", "type": "entity", "labels": ["PERSON", "ORG"], "replace": "[{label}]"}
    data = {"exif": {"mode": "strip_all"}, "rules": [{**rule, **entity}]}
    path = tmp_path / "sanitize.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def test_keep_defaults_to_empty(tmp_path: Path) -> None:
    (rule,) = load_rules(rules_file(tmp_path), env=LOG_ENV).of_type(EntityRule)
    assert rule.keep == []
    assert rule.kept() == frozenset()


def test_keep_loads_and_folds_like_names(tmp_path: Path) -> None:
    path = rules_file(tmp_path, keep=[KEEP_A, KEEP_B])
    (rule,) = load_rules(path, env=LOG_ENV).of_type(EntityRule)
    assert rule.keep == [KEEP_A, KEEP_B]
    assert rule.kept() == {"vornish_plimquat", "grelmid"}  # R-NAME-5's own fold


def test_keep_never_shows_in_repr(tmp_path: Path) -> None:
    loaded = load_rules(rules_file(tmp_path, keep=[KEEP_A, KEEP_B]), env=LOG_ENV)
    (rule,) = loaded.of_type(EntityRule)
    shown = repr(loaded) + str(loaded) + repr(rule) + str(rule)
    for word in (*KEEP_A.split(), KEEP_B):
        assert word not in shown


@pytest.mark.parametrize(
    "entry",
    ["", "   ", "--_..", "Ж中"],
    ids=["empty", "spaces", "separators", "non-ascii-script"],
)
def test_an_entry_that_folds_to_empty_fails_the_load_without_naming_it(
    tmp_path: Path, entry: str
) -> None:
    # SAN-008.D1: an entry wholly in a script with no ASCII fold is refused too: fails closed.
    with pytest.raises(SanitizeConfigError) as info:
        load_rules(rules_file(tmp_path, keep=[KEEP_A, entry, KEEP_B]), env=LOG_ENV)
    error = info.value
    assert "rules[0].keep: a keep entry folds to empty" in str(error)
    assert "[1]" not in str(error).split("rules[0].keep")[1]  # no index into the list
    assert error.__cause__ is None
    assert error.__context__ is None
    shown = "".join(traceback.format_exception(error))
    for word in (*KEEP_A.split(), KEEP_B, "Ж", "中", "--_.."):
        assert word not in shown


def test_the_example_files_keep_entry_is_a_placeholder() -> None:
    example = load_rules(REPO / "sanitize.example.yaml", env=LOG_ENV)
    (rule,) = example.of_type(EntityRule)
    assert rule.keep == ["<a word or phrase to keep>"]


# --- SAN-008.1: the entity keep list, applied (R-SAN-9, SAN-008.D1, D2, D4) ---------------


def keeping(*entries: str, extra: tuple = ()) -> Rules:
    entity = EntityRule(
        id="ner", type="entity", labels=["PERSON", "ORG"], replace="[{label}]", keep=list(entries)
    )
    return Rules(exif=ExifSettings(mode="strip_all"), rules=(*extra, entity), log_key=KEY)


def spans(*pairs: tuple[str, str]) -> EntityDetector:
    return detector(Fake(tuple(Entity(text, label) for text, label in pairs)))


def test_a_kept_span_stays_and_logs_nothing_while_others_are_redacted() -> None:
    text = f"{KEEP_A}_meets_{SECRET}"
    found_spans = spans((KEEP_A, "PERSON"), (SECRET, "PERSON"))
    clean, found = sanitize_text(text, FILENAME, keeping(KEEP_A), found_spans)
    assert clean == f"{KEEP_A}_meets_[PERSON]"
    assert [r.before_hash for r in found] == [before_hash(SECRET, KEY)]


@pytest.mark.parametrize(
    "span",
    [
        "vornish plimquat",  # case
        "VORNISH_PLIMQUAT",  # the R-SAN-7 form: a rendered name is already `_`-joined
        "vornish_plimquat",
        "Vornish-Plimquat",
        "Vornish.Plimquat",
        "Vornish   Plimquat",  # a run of separators is one
        "_Vornish Plimquat_",  # edges trimmed
        "Vörnish Plîmquat",  # accents fold to ASCII
    ],
)
def test_the_match_ignores_case_accents_and_separators(span: str) -> None:
    text = f"trip_{span}_0007"
    clean, found = sanitize_text(text, FILENAME, keeping(KEEP_A), spans((span, "PERSON")))
    assert clean == text
    assert found == []


@pytest.mark.parametrize(
    "span",
    [
        "Vornish",  # a part of an entry
        "Vornish Plimquat Works",  # an entry inside a longer span
        "Vornishplimquat",  # not the same words
        "Grelmid Vornish Plimquat",  # SAN-008.D2: entries side by side are not an entry
        "Grelmid_Grelmid",
    ],
)
def test_only_a_whole_span_equal_to_an_entry_is_kept(span: str) -> None:
    text = f"trip_{span}_0007"
    clean, found = sanitize_text(text, FILENAME, keeping(KEEP_A, KEEP_B), spans((span, "ORG")))
    assert clean == "trip_[ORG]_0007"
    assert [r.before_hash for r in found] == [before_hash(span, KEY)]


@pytest.mark.parametrize(
    "span",
    [
        f"{KEEP_B} 中文",  # a CJK name beside an entry
        f"Жук_{KEEP_B}",  # a Cyrillic one
        f"{KEEP_B}Ж",  # glued on
        f"{KEEP_B}_٠",  # an Arabic-Indic digit: also alphanumeric, also no ASCII fold
    ],
    ids=["cjk", "cyrillic", "glued", "digit"],
)
def test_a_span_whose_fold_loses_a_letter_or_digit_is_redacted(span: str) -> None:
    # SAN-008.D1, tightened on PR #333: normalize() drops what doesn't fold, so the fold alone
    # would read this span as the entry and let the other name through.
    text = f"trip_{span}_0007"
    clean, found = sanitize_text(text, FILENAME, keeping(KEEP_B), spans((span, "PERSON")))
    assert clean == "trip_[PERSON]_0007"
    assert [r.before_hash for r in found] == [before_hash(span, KEY)]


@pytest.mark.parametrize(
    "span",
    ["Grélmid", "Grélmid", "GRÉLMID", "Grelmid©", "·Grelmid·"],
    ids=["precomposed", "combining", "upper", "symbol", "middle-dots"],
)
def test_a_span_that_folds_whole_still_matches(span: str) -> None:
    # é folds to e (both forms); a symbol or separator may fold away, it isn't a letter or digit.
    text = f"trip_{span}_0007"
    clean, found = sanitize_text(text, FILENAME, keeping(KEEP_B), spans((span, "PERSON")))
    assert clean == text
    assert found == []


def test_a_span_made_of_entries_is_kept_only_when_it_is_listed_itself() -> None:
    joined = f"{KEEP_B} {KEEP_A}"
    detect = spans((joined, "ORG"))
    assert sanitize_text(joined, FILENAME, keeping(KEEP_A, KEEP_B), detect)[0] == "[ORG]"
    assert sanitize_text(joined, FILENAME, keeping(KEEP_A, KEEP_B, joined), detect)[0] == joined


def test_literal_and_regex_rules_still_redact_a_kept_value() -> None:
    # R-SAN-4: the keep list weakens the entity rule only.
    literal = LiteralRule(id="who", type="literal", values=[KEEP_B], replace="[L]")
    regex = RegexRule(id="num", type="regex", pattern=r"Plimquat\d+", replace="[N]")
    text = f"{KEEP_B}_and_Plimquat42"
    fake = Fake()
    rules_ = keeping(KEEP_B, "Plimquat42", extra=(literal, regex))
    clean, found = sanitize_text(text, FILENAME, rules_, detector(fake))
    assert clean == "[L]_and_[N]"
    assert [r.rule_id for r in found] == ["who", "num"]
    assert fake.calls[0][0] == "[L]_and_[N]"  # the model never saw the kept values


def test_each_entity_rule_applies_only_its_own_list() -> None:
    other = EntityRule(id="ner2", type="entity", labels=["ORG"], replace="<{label}>")
    rules_ = keeping(KEEP_B, extra=(other,))
    text = f"{KEEP_B}_works"
    clean, found = sanitize_text(text, FILENAME, rules_, spans((KEEP_B, "ORG")))
    assert clean == "<ORG>_works"  # `ner2`, which runs first, has no keep list
    assert [r.rule_id for r in found] == ["ner2"]


def test_sanitize_name_keeps_entries_in_folders_and_the_stem() -> None:
    path = f"{KEEP_A}/{KEEP_B}_{SECRET}.jpg"
    detect = spans((KEEP_A, "PERSON"), (KEEP_B, "ORG"), (SECRET, "PERSON"))
    name = sanitize_name(path, keeping(KEEP_A, KEEP_B), detect)
    assert name.segments == (KEEP_A,)
    assert name.stem == f"{KEEP_B}_[PERSON]"
    assert name.suffix == ".jpg"
    assert len(name.redactions) == 1


def test_no_keep_list_redacts_as_before() -> None:
    text = f"{KEEP_A}_meets_{SECRET}"
    detect = spans((KEEP_A, "PERSON"), (SECRET, "PERSON"))
    assert sanitize_text(text, FILENAME, rules(), detect)[0] == "[PERSON]_meets_[PERSON]"


def test_keeping_logs_and_prints_nothing(caplog, capsys) -> None:
    caplog.set_level(logging.DEBUG)
    sanitize_text(f"{KEEP_A}_x", FILENAME, keeping(KEEP_A), spans((KEEP_A, "PERSON")))
    out = capsys.readouterr()
    for word in KEEP_A.split():
        assert word not in caplog.text + out.out + out.err


# --- SAN-011.1.1: a caption's visual field, whole field then words (DOC-030.D1) -------------
# Synthetic colours and coinages only. `Script` answers by the exact text it is asked about.

VISUAL = "caption:colors"
PERSON = "[PERSON]"


class Script:
    """An entity function scripted by text; it records every text it is asked about."""

    def __init__(
        self,
        answers: dict[str, list[tuple[str, str]]] | None = None,
        fail_on: frozenset[str] = frozenset(),
    ) -> None:
        self.answers = answers or {}
        self.fail_on = fail_on
        self.calls: list[str] = []

    def __call__(self, text: str, labels: object) -> list[tuple[str, str]]:
        self.calls.append(text)
        if text in self.fail_on:
            raise EntityUnavailableError
        return list(self.answers.get(text, []))


def visual(text: str, script: Script, the_rules: Rules | None = None) -> tuple[str, list]:
    return sanitize_visual(text, VISUAL, the_rules or rules(), script)


def test_the_word_definition() -> None:
    # #371's Q1, pinned: letters and digits; an inner `-` or `'` joins one word; `_`, spaces
    # and other punctuation separate words.
    found = _WORD.findall("sky-blue, o'clock teal_gold 2nd -x y- (zorp)")
    assert found == ["sky-blue", "o'clock", "teal", "gold", "2nd", "x", "y", "zorp"]


def test_a_group_flagged_as_one_span_stays_when_no_word_is_flagged_alone() -> None:
    script = Script({"teal gold": [("teal gold", "PERSON")]})
    assert visual("teal gold", script) == ("teal gold", [])
    assert script.calls == ["teal gold", "teal", "gold"]


def test_a_group_flagged_as_several_spans_stays_when_no_word_is_flagged_alone() -> None:
    script = Script({"teal gold": [("teal", "PERSON"), ("gold", "PERSON")]})
    assert visual("teal gold", script) == ("teal gold", [])
    assert script.calls == ["teal gold", "teal", "gold"]


def test_a_word_flagged_alone_too_is_replaced_and_the_other_stays() -> None:
    script = Script({"teal gold": [("teal gold", "PERSON")], "gold": [("gold", "PERSON")]})
    text, found = visual("teal gold", script)
    assert text == f"teal {PERSON}"
    assert found == [Redaction("ner", VISUAL, before_hash("gold", KEY), PERSON)]  # final only


def test_one_flagged_word_is_replaced_with_no_second_call() -> None:
    script = Script({"teal kimono": [("kimono", "ORG")]})
    text, found = visual("teal kimono", script)
    assert text == "teal [ORG]"
    assert script.calls == ["teal kimono"]
    assert found == [Redaction("ner", VISUAL, before_hash("kimono", KEY), "[ORG]")]


def test_one_word_flagged_twice_counts_once() -> None:
    # #371's Q4: distinct word positions; two spans over one word are one word.
    script = Script({"teal gold": [("teal", "PERSON"), ("tea", "ORG")]})
    assert visual("teal gold", script)[0] == f"{PERSON} gold"
    assert script.calls == ["teal gold"]


def test_a_repeated_word_counts_twice_and_is_asked_once() -> None:
    script = Script({"teal teal": [("teal", "PERSON")]})
    assert visual("teal teal", script) == ("teal teal", [])
    assert script.calls == ["teal teal", "teal"]


def test_words_joined_by_a_hyphen_or_an_underscore() -> None:
    script = Script({"sky-blue teal_gold": [("sky-blue teal_gold", "PERSON")]})
    assert visual("sky-blue teal_gold", script)[0] == "sky-blue teal_gold"
    assert script.calls == ["sky-blue teal_gold", "sky-blue", "teal", "gold"]


def test_a_placeholder_is_never_sent_and_the_colour_beside_it_stays() -> None:
    literal = LiteralRule(id="who", type="literal", values=["Brakmoor"], replace="[L]")
    regex = RegexRule(id="num", type="regex", pattern=r"\d{4}", replace="[N]")
    the_rules = rules(literal, regex)
    script = Script({"teal kimono": [("teal kimono", "PERSON")]})
    text, found = visual("teal Brakmoor kimono 0042", script, the_rules)
    assert text == "teal [L] kimono [N]"
    assert script.calls == ["teal kimono", "teal", "kimono"]
    assert [r.rule_id for r in found] == ["who", "num"]  # the literal and regex ones only


def test_a_field_of_placeholders_only_is_never_sent() -> None:
    literal = LiteralRule(id="who", type="literal", values=["Brakmoor"], replace="[L]")
    script = Script()
    assert visual(" Brakmoor ", script, rules(literal))[0] == " [L] "
    assert script.calls == []


def test_a_placeholder_at_either_end_leaves_no_space_in_the_call() -> None:
    literal = LiteralRule(id="who", type="literal", values=["Brakmoor"], replace="[L]")
    script = Script()
    visual("Brakmoor teal,  gold Brakmoor", script, rules(literal))
    assert script.calls == ["teal,  gold"]  # the rest kept as written


def test_the_keep_list_filters_the_first_call() -> None:
    rule = EntityRule(
        id="ner", type="entity", labels=["PERSON"], replace="[{label}]", keep=["Teal"]
    )
    the_rules = Rules(exif=ExifSettings(mode="strip_all"), rules=(rule,), log_key=KEY)
    script = Script({"teal gold": [("teal", "PERSON"), ("gold", "PERSON")]})
    assert visual("teal gold", script, the_rules)[0] == f"teal {PERSON}"  # one word left
    assert script.calls == ["teal gold"]


def test_the_keep_list_filters_the_call_alone() -> None:
    rule = EntityRule(
        id="ner", type="entity", labels=["PERSON"], replace="[{label}]", keep=["Teal"]
    )
    the_rules = Rules(exif=ExifSettings(mode="strip_all"), rules=(rule,), log_key=KEY)
    script = Script(
        {
            "teal gold": [("teal gold", "PERSON")],
            "teal": [("teal", "PERSON")],
            "gold": [("gold", "PERSON")],
        }
    )
    assert visual("teal gold", script, the_rules)[0] == f"teal {PERSON}"
    assert script.calls == ["teal gold", "teal", "gold"]


@pytest.mark.parametrize("fail_on", ["teal gold", "gold"], ids=["first-call", "call-alone"])
def test_a_failed_call_fails_closed(fail_on: str) -> None:
    script = Script({"teal gold": [("teal gold", "PERSON")]}, fail_on=frozenset({fail_on}))
    with pytest.raises(EntityUnavailableError):
        visual("teal gold", script)


@pytest.mark.parametrize(
    "text", ["teal Brakmoor 0042", "Brakmoor-0042 gold", "", "zorp quib", "Brakmoor0042"]
)
def test_without_entity_it_is_sanitize_text(text: str) -> None:
    literal = LiteralRule(id="who", type="literal", values=["Brakmoor"], replace="[L]")
    regex = RegexRule(id="num", type="regex", pattern=r"\d{4}|\b", replace="[N]")
    the_rules = rules(literal, regex)
    assert sanitize_visual(text, VISUAL, the_rules) == sanitize_text(text, VISUAL, the_rules)
