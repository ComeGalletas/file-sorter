"""CFG-001.1: typed config loading and the R-FOP-9 root check."""

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from classifier.config import Config, ConfigError, NsfwLevel, check_roots, load_config
from classifier.models.classify_rules import nsfw_cross_check

REPO = Path(__file__).resolve().parents[3]
REAL_CONFIG = REPO / "config.yaml"


def real_data() -> dict:
    return yaml.safe_load(REAL_CONFIG.read_text(encoding="utf-8"))


def test_real_config_validates() -> None:
    config = Config.model_validate(real_data())
    assert config.paths.source_root == "/source"
    assert config.paths.results_root == "/results"


def test_undecided_values_stay_none() -> None:
    config = Config.model_validate(real_data())
    assert config.classify.format.default_min_score is None
    assert config.classify.topic.default_min_score is None
    assert config.db.dsn is None


def test_real_config_holds_the_vlm_values() -> None:
    config = Config.model_validate(real_data())
    assert config.nsfw.min_level is NsfwLevel.nudity  # the human's value (CLS-004.D3)
    assert config.nsfw.cross_check.safe_above == 0.90  # the human's values (CLS-004.D5, H3)
    assert config.nsfw.cross_check.adult_below == 0.10
    assert config.nsfw.conservative_traces is True  # the human's value (CLS-007.D3)
    assert config.models.vlm_safe == "qwen3-vl:8b-instruct"  # CLS-004.D8
    assert config.models.text_llm == "qwen3-vl:8b"  # SAN-004.2, after gate 2


# MOD-004.1.1: the adult caption model is the human's Q-1 answer, the classifier model.


def _pulled_models() -> set[str]:
    """The tags `make models` pulls: the Makefile's `OLLAMA_MODELS` line, comment stripped."""
    for line in (REPO / "Makefile").read_text(encoding="utf-8").splitlines():
        if line.startswith("OLLAMA_MODELS"):
            return set(line.split(":=", 1)[1].split("#", 1)[0].split())
    raise AssertionError("no OLLAMA_MODELS line in the Makefile")


def test_vlm_nsfw_is_the_q1_answer() -> None:
    models = Config.model_validate(real_data()).models
    assert models.vlm_nsfw == "qwen3-vl:8b-instruct"  # the human, Q-1 (2026-11-15)
    assert models.vlm_nsfw == models.vlm_safe  # one resident model, no swap


def test_both_caption_branches_use_a_pulled_model() -> None:
    models = Config.model_validate(real_data()).models
    pulled = _pulled_models()
    assert "qwen3-vl:8b-instruct" in pulled  # the parse found the real line
    assert {models.vlm_safe, models.vlm_nsfw} <= pulled


@pytest.mark.parametrize("present", [False, True])
def test_vlm_nsfw_is_required_and_not_null(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, present: bool
) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    data = real_data()
    del data["models"]["vlm_nsfw"]
    if present:
        data["models"]["vlm_nsfw"] = None
    error = load_error(write_config(tmp_path, data))
    expected = "models.vlm_nsfw: string_type" if present else "models.vlm_nsfw: missing"
    assert expected in str(error)
    assert error.__cause__ is None and error.__context__ is None


def test_deletion_defaults_to_disabled() -> None:
    data = real_data()
    del data["deletion"]
    assert Config.model_validate(data).deletion.enabled is False
    assert Config.model_validate(real_data()).deletion.enabled is False


def test_unknown_top_level_key_is_an_error() -> None:
    data = real_data()
    data["surprise"] = 1
    with pytest.raises(ValidationError, match="surprise"):
        Config.model_validate(data)


def test_unknown_section_key_is_an_error() -> None:
    data = real_data()
    data["paths"]["extra_root"] = "/x"
    with pytest.raises(ValidationError, match="extra_root"):
        Config.model_validate(data)


def test_invalid_choice_is_an_error() -> None:
    data = real_data()
    data["classify"]["score"] = "euclid"
    with pytest.raises(ValidationError, match="score"):
        Config.model_validate(data)


FAKE_DSN = "postgresql://user:pw@db:5432/test"  # placeholder, not a real DSN


def write_config(tmp_path: Path, data: dict) -> Path:
    file = tmp_path / "config.yaml"
    file.write_text(yaml.safe_dump(data), encoding="utf-8")
    return file


def test_load_real_config_takes_dsn_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    config = load_config(REAL_CONFIG)
    assert config.db.dsn == FAKE_DSN


def test_load_reads_path_from_classifier_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CLASSIFIER_CONFIG", str(write_config(tmp_path, real_data())))
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    assert load_config().paths.source_root == "/source"


def test_load_without_any_path_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLASSIFIER_CONFIG", raising=False)
    with pytest.raises(ConfigError, match="CLASSIFIER_CONFIG"):
        load_config()


def test_load_missing_file_fails(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")


def test_load_without_dsn_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DB_DSN", raising=False)
    with pytest.raises(ConfigError, match="DB_DSN"):
        load_config(REAL_CONFIG)


def test_null_dsn_in_the_file_falls_back_to_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    data = real_data()
    data["db"] = {"dsn": None}
    assert load_config(write_config(tmp_path, data)).db.dsn == FAKE_DSN


def test_load_rejects_non_mapping(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    file = tmp_path / "config.yaml"
    file.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="mapping"):
        load_config(file)


def with_roots(source: str, results: str) -> Config:
    data = real_data()
    data["paths"] = {"source_root": source, "results_root": results}
    return Config.model_validate(data)


def test_real_roots_pass_the_check() -> None:
    check_roots(Config.model_validate(real_data()))


@pytest.mark.parametrize(
    ("source", "results"),
    [
        ("/data", "/data"),
        ("/data", "/data/"),
        ("/data", "/data/results"),
        ("/data/source", "/data"),
        ("/data", "/data/sub/../results"),
        ("/data/a/..", "/data/results"),
        ("/data//", "/data/results/"),
        ("/data/source", "/data/source/../.."),
    ],
)
def test_nested_or_equal_roots_are_refused(source: str, results: str) -> None:
    with pytest.raises(ConfigError, match="R-FOP-9"):
        check_roots(with_roots(source, results))


@pytest.mark.parametrize(
    ("source", "results"),
    [
        ("/results", "/results2"),
        ("/data/source", "/data/source-out"),
        ("/data/a/../source", "/data/results"),
    ],
)
def test_sibling_roots_pass(source: str, results: str) -> None:
    check_roots(with_roots(source, results))


def test_load_config_refuses_nested_roots(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    data = real_data()
    data["paths"]["results_root"] = "/source/out"
    with pytest.raises(ConfigError, match="R-FOP-9"):
        load_config(write_config(tmp_path, data))


# CFG-002.1.1: load errors carry no value from the file, and no exception chain.

PLANTED = "PLANTED-SECRET-cfg002"
PLANTED_INT = 424242987


def assert_value_free(error: ConfigError) -> None:
    assert PLANTED not in str(error)
    assert PLANTED not in repr(error)
    assert error.__cause__ is None
    assert error.__context__ is None


def load_error(file: Path) -> ConfigError:
    with pytest.raises(ConfigError) as info:
        load_config(file)
    return info.value


def test_invalid_yaml_names_the_line_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    file = tmp_path / "config.yaml"
    file.write_text(f"paths:\n  source_root: [{PLANTED}\n", encoding="utf-8")
    error = load_error(file)
    assert "not valid YAML at line" in str(error)
    assert_value_free(error)


def test_non_utf8_file_is_refused_without_its_bytes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    file = tmp_path / "config.yaml"
    file.write_bytes(PLANTED.encode() + b"\xff\xfe\n")
    error = load_error(file)
    assert "not UTF-8" in str(error)
    assert_value_free(error)


def test_invalid_value_names_the_key_and_type_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    data = real_data()
    data["classify"]["score"] = PLANTED
    data["thumbs"]["size"] = PLANTED
    error = load_error(write_config(tmp_path, data))
    assert "classify.score: literal_error" in str(error)
    assert "thumbs.size: int_parsing" in str(error)
    assert_value_free(error)


def test_unknown_key_is_not_named(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    data = real_data()
    data["paths"][PLANTED] = PLANTED
    data[PLANTED] = 1
    data["thumbs"][PLANTED_INT] = 1  # int and bool YAML keys stay int in pydantic's loc
    data["watch"][True] = 1
    file = tmp_path / "config.yaml"
    file.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")  # mixed key types
    error = load_error(file)
    assert "paths.<unknown key>: extra_forbidden" in str(error)
    assert "thumbs.<unknown key>: invalid_key" in str(error)
    assert "watch.<unknown key>: invalid_key" in str(error)
    assert_value_free(error)
    for text in (str(error), repr(error)):
        assert str(PLANTED_INT) not in text
        assert "True" not in text


def test_unreadable_file_is_a_fixed_unchained_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    file = write_config(tmp_path, real_data())

    def refuse(self: Path, *args: object, **kwargs: object) -> str:
        raise PermissionError(13, PLANTED)

    monkeypatch.setattr(Path, "read_text", refuse)
    error = load_error(file)
    assert "can't be read" in str(error)
    assert_value_free(error)


# CFG-002.1.2: absolute roots only, a leading `//` collapsed, no path in the message.


@pytest.mark.parametrize(
    ("source", "results"),
    [
        ("//data", "/data/results"),
        ("/data", "//data/results"),
        ("//data", "//data"),
        ("//data/source", "/data/source/"),
    ],
)
def test_leading_double_slash_is_collapsed(source: str, results: str) -> None:
    with pytest.raises(ConfigError, match="nested"):
        check_roots(with_roots(source, results))


def test_double_slash_siblings_pass() -> None:
    check_roots(with_roots("//source", "/results"))


@pytest.mark.parametrize(
    ("source", "results"),
    [
        ("source", "results"),
        ("source", "/results"),
        ("/source", "results"),
        ("./source", "/results"),
        ("", "/results"),
    ],
)
def test_relative_or_mixed_roots_are_refused(source: str, results: str) -> None:
    with pytest.raises(ConfigError, match="absolute") as info:
        check_roots(with_roots(source, results))
    assert info.value.__cause__ is None


@pytest.mark.parametrize(
    ("source", "results"),
    [(f"/{PLANTED}", f"/{PLANTED}/out"), (PLANTED, "/results")],
)
def test_root_errors_name_the_keys_not_the_paths(source: str, results: str) -> None:
    with pytest.raises(ConfigError) as info:
        check_roots(with_roots(source, results))
    assert "paths.source_root" in str(info.value)
    assert PLANTED not in str(info.value)
    assert PLANTED not in repr(info.value)


# CFG-002.1.3: CFG-001.D2, DB_DSN always wins and a DSN in the file is refused.

PLANTED_DSN = f"postgresql://user:{PLANTED}@db:5432/x"  # placeholder, not a real DSN


@pytest.mark.parametrize("env_dsn", [FAKE_DSN, None])
@pytest.mark.parametrize("file_dsn", [PLANTED_DSN, ""])
def test_dsn_in_the_file_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, env_dsn: str | None, file_dsn: str
) -> None:
    if env_dsn is None:
        monkeypatch.delenv("DB_DSN", raising=False)
    else:
        monkeypatch.setenv("DB_DSN", env_dsn)
    data = real_data()
    data["db"]["dsn"] = file_dsn
    error = load_error(write_config(tmp_path, data))
    assert "db.dsn must be null" in str(error)
    assert "DB_DSN" in str(error)
    assert_value_free(error)


def test_dsn_is_not_in_the_config_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_DSN", PLANTED_DSN)
    config = load_config(REAL_CONFIG)
    assert config.db.dsn == PLANTED_DSN
    assert PLANTED not in repr(config)
    assert PLANTED not in str(config)
    assert PLANTED not in repr(config.db)


# CFG-003.1: the VLM classifier settings (CLS-004.D3, D5, D7)


def with_nsfw(**changes: object) -> dict:
    data = real_data()
    data["nsfw"].update(changes)
    return data


def cross_check(**values: object) -> dict:
    return with_nsfw(cross_check=values)


def test_conservative_traces_defaults_off_and_takes_a_bool() -> None:  # CLS-007.D3
    data = with_nsfw()
    data["nsfw"].pop("conservative_traces", None)
    assert Config.model_validate(data).nsfw.conservative_traces is False
    assert Config.model_validate(with_nsfw(conservative_traces=True)).nsfw.conservative_traces


@pytest.mark.parametrize("value", ["maybe", 1.5, None, []])
def test_conservative_traces_refuses_a_non_bool(value: object) -> None:
    with pytest.raises(ValidationError):
        Config.model_validate(with_nsfw(conservative_traces=value))


def test_level_enum_is_ordered_with_safe_below_all() -> None:
    assert NsfwLevel.safe < NsfwLevel.suggestive < NsfwLevel.nudity < NsfwLevel.explicit


@pytest.mark.parametrize("name", ["suggestive", "nudity", "explicit"])
def test_min_level_accepts_the_three_adult_levels(name: str) -> None:
    config = Config.model_validate(with_nsfw(min_level=name))
    assert config.nsfw.min_level is NsfwLevel[name]


@pytest.mark.parametrize("value", ["safe", "Nudity", "", "adult", 2, 0, True, 1.5, ["nudity"]])
def test_min_level_refuses_anything_else(value: object) -> None:
    with pytest.raises(ValidationError):
        Config.model_validate(with_nsfw(min_level=value))


@pytest.mark.parametrize("present", [False, True])
def test_min_level_is_required_and_not_null(present: bool) -> None:
    data = real_data()
    del data["nsfw"]["min_level"]
    if present:
        data["nsfw"]["min_level"] = None
    with pytest.raises(ValidationError):
        Config.model_validate(data)


def test_missing_min_level_error_names_the_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    data = real_data()
    del data["nsfw"]["min_level"]
    error = load_error(write_config(tmp_path, data))
    assert "nsfw.min_level: missing" in str(error)
    assert_value_free(error)


def test_cross_check_defaults_to_off() -> None:
    data = real_data()
    data["nsfw"].pop("cross_check", None)
    check = Config.model_validate(data).nsfw.cross_check
    assert check.safe_above is None
    assert check.adult_below is None


def test_cross_check_accepts_the_bounds_and_null() -> None:
    both = Config.model_validate(cross_check(safe_above=1, adult_below=0)).nsfw.cross_check
    assert (both.safe_above, both.adult_below) == (1.0, 0.0)
    only_one = Config.model_validate(cross_check(safe_above=0.5)).nsfw.cross_check
    assert only_one.adult_below is None


@pytest.mark.parametrize("key", ["safe_above", "adult_below"])
@pytest.mark.parametrize(
    "value", [-0.01, 1.01, float("nan"), float("inf"), -float("inf"), "high", True, False, [0.5]]
)
def test_cross_check_refuses_a_bad_value(key: str, value: object) -> None:
    with pytest.raises(ValidationError):
        Config.model_validate(cross_check(**{key: value}))


@pytest.mark.parametrize("pair", [(0.5, 0.5), (0.3, 0.6)])
def test_cross_check_refuses_adult_below_not_under_safe_above(pair: tuple[float, float]) -> None:
    with pytest.raises(ValidationError):
        Config.model_validate(cross_check(safe_above=pair[0], adult_below=pair[1]))


def test_cross_check_accepts_adult_below_under_safe_above() -> None:
    config = Config.model_validate(cross_check(safe_above=0.75, adult_below=0.25))
    assert config.nsfw.cross_check.safe_above == 0.75


def test_obsolete_siglip_keys_are_not_required() -> None:
    data = real_data()
    del data["classify"]
    del data["nsfw"]["threshold"]
    config = Config.model_validate(data)
    assert config.nsfw.threshold is None
    assert config.classify.score is None
    assert config.classify.format.margin is None


def test_obsolete_siglip_keys_still_parse() -> None:
    data = real_data()
    data["nsfw"]["threshold"] = 0.5
    data["classify"] = dict(
        score="cosine",
        format=dict(default_min_score=0.4, margin=0.1),
        topic=dict(margin=0.2),
    )
    config = Config.model_validate(data)
    assert config.nsfw.threshold == 0.5
    assert config.classify.format.margin == 0.1
    assert config.classify.topic.default_min_score is None


def test_cross_check_errors_name_the_key_and_never_the_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    data = with_nsfw(min_level=PLANTED, cross_check=dict(safe_above=7.77123, adult_below=PLANTED))
    error = load_error(write_config(tmp_path, data))
    assert "nsfw.min_level: value_error" in str(error)
    assert "nsfw.cross_check.safe_above: value_error" in str(error)
    assert "nsfw.cross_check.adult_below: float_parsing" in str(error)
    assert "7.77123" not in str(error)
    assert_value_free(error)


def test_inverted_cross_check_error_is_value_free(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    error = load_error(write_config(tmp_path, cross_check(safe_above=0.1234, adult_below=0.9876)))
    assert "nsfw.cross_check: value_error" in str(error)
    for text in (str(error), repr(error)):
        assert "0.1234" not in text
        assert "0.9876" not in text
    assert_value_free(error)


def test_real_config_turns_the_cross_check_on() -> None:
    config = Config.model_validate(real_data())
    check = config.nsfw.cross_check
    min_level = config.nsfw.min_level
    assert nsfw_cross_check(NsfwLevel.safe, min_level, 0.95, check)  # VLM safe, score high
    assert nsfw_cross_check(NsfwLevel.explicit, min_level, 0.05, check)  # VLM adult, score low
    assert not nsfw_cross_check(NsfwLevel.safe, min_level, 0.50, check)
    assert not nsfw_cross_check(NsfwLevel.explicit, min_level, 0.50, check)


# MOD-004.1.2: the nsfw_ prefix must fit inside the name cap (R-NAME-8; #267's review).

PLANTED_PREFIX = "Qorvexzhyndel_PLANTED_prefix_"


def with_naming(**changes: object) -> dict:
    data = real_data()
    data["naming"].update(changes)
    return data


@pytest.mark.parametrize(("prefix", "max_len"), [("x" * 119, 120), ("", 120), ("", 1), ("q", 2)])
def test_a_prefix_shorter_than_the_cap_is_accepted(prefix: str, max_len: int) -> None:
    naming = Config.model_validate(with_naming(nsfw_prefix=prefix, max_len=max_len)).naming
    assert (naming.nsfw_prefix, naming.max_len) == (prefix, max_len)


@pytest.mark.parametrize(("prefix", "max_len"), [("x" * 120, 120), ("x" * 121, 120), ("q", 1)])
def test_a_prefix_as_long_as_the_cap_is_refused(prefix: str, max_len: int) -> None:
    with pytest.raises(ValidationError, match="nsfw_prefix must be shorter than max_len"):
        Config.model_validate(with_naming(nsfw_prefix=prefix, max_len=max_len))


# A numeric string is coerced like every other int key in this config (pydantic's lax mode).
@pytest.mark.parametrize("max_len", [0, -1, True, False, "zero", 1.5, None])
def test_max_len_must_be_a_positive_int(max_len: object) -> None:
    with pytest.raises(ValidationError):
        Config.model_validate(with_naming(nsfw_prefix="", max_len=max_len))


def test_the_real_naming_values_pass() -> None:
    naming = Config.model_validate(real_data()).naming
    assert (naming.nsfw_prefix, naming.max_len) == ("nsfw_", 120)


def test_a_long_prefix_error_is_value_free(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    # Held first: the plant passes when the cap leaves room, so its absence below means something.
    held = load_config(write_config(tmp_path, with_naming(nsfw_prefix=PLANTED_PREFIX)))
    assert held.naming.nsfw_prefix == PLANTED_PREFIX
    data = with_naming(nsfw_prefix=PLANTED_PREFIX, max_len=len(PLANTED_PREFIX))
    error = load_error(write_config(tmp_path, data))
    assert "naming: value_error" in str(error)
    for text in (str(error), repr(error)):
        assert PLANTED_PREFIX not in text
        assert "Qorvexzhyndel" not in text
        assert str(len(PLANTED_PREFIX)) not in text
    assert error.__cause__ is None and error.__context__ is None


# --- NAME-007.1.1: naming.generic_words (R-NAME-9, NAME-007.D3, D5) -------------------------


def test_generic_words_default_to_empty() -> None:
    config = Config.model_validate(real_data())
    assert config.naming.generic_words == []
    assert config.naming.folded_generic_words() == frozenset()


def test_generic_words_fold_like_names() -> None:
    data = real_data()
    data["naming"]["generic_words"] = ["Glorbix", "  QUÏNTAP ", "snerk-"]
    config = Config.model_validate(data)
    assert config.naming.folded_generic_words() == {"glorbix", "quintap", "snerk"}
    assert "Glorbix" not in repr(config.naming)


@pytest.mark.parametrize(
    "entry",
    ["", "  ", "--_.", "Vexmor Quintap", "vexmor_quintap", "0042", "中"],
    ids=["empty", "spaces", "separators", "two-words", "underscored", "digits", "no-ascii-fold"],
)
def test_a_generic_word_that_isnt_one_word_fails_the_load(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, entry: str
) -> None:
    # NAME-007.D3, D5: empty, several words or all digits. Fixed text, nothing chained.
    monkeypatch.setenv("DB_DSN", FAKE_DSN)
    data = real_data()
    data["naming"]["generic_words"] = ["Glorbix", entry]
    error = load_error(write_config(tmp_path, data))
    assert "naming.generic_words: value_error" in str(error)
    assert error.__cause__ is None and error.__context__ is None
    shown = str(error) + repr(error)
    assert "Glorbix" not in shown
    if entry.strip():
        assert entry not in shown
    with pytest.raises(ValidationError, match="must fold to one word that isn't all digits"):
        Config.model_validate(data)


# --- NAME-008.1.2: the R-NAME-14 keys (DOC-027.D3) ------------------------------------------


def test_the_fill_keys_default_as_designed() -> None:
    naming = Config.model_validate(real_data()).naming
    assert (naming.min_informative_words, naming.original_fallback_chars) == (3, 15)
    assert naming.folded_camera_words() == {
        "img",
        "dsc",
        "dscn",
        "dcim",
        "pxl",
        "mvimg",
        "vid",
        "screenshot",
        "photo",
        "image",
    }


def test_the_fill_keys_keep_their_defaults_when_left_out() -> None:
    data = real_data()
    for key in ("min_informative_words", "original_fallback_chars", "camera_words"):
        del data["naming"][key]
    naming = Config.model_validate(data).naming
    assert (naming.min_informative_words, naming.original_fallback_chars) == (3, 15)
    assert "img" in naming.folded_camera_words()


def test_zero_turns_the_fill_keys_off() -> None:
    data = real_data()
    data["naming"].update(min_informative_words=0, original_fallback_chars=0, camera_words=[])
    naming = Config.model_validate(data).naming
    assert (naming.min_informative_words, naming.original_fallback_chars) == (0, 0)
    assert naming.folded_camera_words() == frozenset()


@pytest.mark.parametrize("key", ["min_informative_words", "original_fallback_chars"])
@pytest.mark.parametrize("value", [-1, True])
def test_a_negative_or_boolean_fill_count_fails_the_load(key: str, value: object) -> None:
    data = real_data()
    data["naming"][key] = value
    with pytest.raises(ValidationError):
        Config.model_validate(data)


def test_camera_words_fold_like_names() -> None:
    data = real_data()
    data["naming"]["camera_words"] = ["Zorpcam", " QUÏBSHOT "]
    assert Config.model_validate(data).naming.folded_camera_words() == {"zorpcam", "quibshot"}


@pytest.mark.parametrize("entry", ["", "zorp quib", "0042"], ids=["empty", "two-words", "digits"])
def test_a_camera_word_that_isnt_one_word_fails_the_load(entry: str) -> None:
    data = real_data()
    data["naming"]["camera_words"] = ["zorpcam", entry]
    with pytest.raises(ValidationError, match="must fold to one word that isn't all digits"):
        Config.model_validate(data)


# --- CAP-005.2.1: naming.fictional_names (R-SAN-10, DESIGN section 6) ---------------------


def test_fictional_names_is_on_in_the_committed_config_and_by_default() -> None:
    assert Config.model_validate(real_data()).naming.fictional_names is True
    data = real_data()
    del data["naming"]["fictional_names"]
    assert Config.model_validate(data).naming.fictional_names is True


def test_fictional_names_can_be_turned_off() -> None:
    data = real_data()
    data["naming"]["fictional_names"] = False
    assert Config.model_validate(data).naming.fictional_names is False


@pytest.mark.parametrize("value", ["false", "no", 0, 1, None])
def test_fictional_names_takes_only_a_real_boolean(value: object) -> None:
    # A privacy switch: a quoted or numeric value is a mistake, never a guess.
    data = real_data()
    data["naming"]["fictional_names"] = value
    with pytest.raises(ValidationError):
        Config.model_validate(data)


# --- NAME-010.2.1: naming.joining_words (R-NAME-9, DOC-031.D2) -------------------------------

JOINING = {"a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"}


def test_joining_words_default_as_designed() -> None:
    # DESIGN §6's list, in config.yaml and as the model's default when the key is left out.
    assert Config.model_validate(real_data()).naming.folded_joining_words() == JOINING
    data = real_data()
    del data["naming"]["joining_words"]
    assert Config.model_validate(data).naming.folded_joining_words() == JOINING


def test_an_empty_joining_list_turns_the_trim_off() -> None:
    data = real_data()
    data["naming"]["joining_words"] = []
    assert Config.model_validate(data).naming.folded_joining_words() == frozenset()


def test_joining_words_fold_like_names() -> None:
    data = real_data()
    data["naming"]["joining_words"] = ["Zorp", " QUÏB "]
    assert Config.model_validate(data).naming.folded_joining_words() == {"zorp", "quib"}


@pytest.mark.parametrize("entry", ["", "zorp quib", "0042"], ids=["empty", "two-words", "digits"])
def test_a_joining_word_that_isnt_one_word_is_refused(entry: str) -> None:
    data = real_data()
    data["naming"]["joining_words"] = ["of", entry]
    with pytest.raises(ValidationError, match="must fold to one word that isn't all digits"):
        Config.model_validate(data)
