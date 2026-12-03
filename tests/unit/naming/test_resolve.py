"""NAME-002.1.1: template resolution (R-NAME-4; NAME-002.D3, D7). Synthetic coinages only."""

import pytest

from classifier.config import NamingConfig
from classifier.naming.resolve import ResolveError, build_table, resolve
from classifier.naming.templates import parse


def _naming(**over: object) -> NamingConfig:
    values: dict[str, object] = {
        "default_template": "hash",
        "nsfw_template": None,
        "nsfw_prefix": "nsfw_",
        "max_len": 120,
    }
    values.update(over)
    return NamingConfig(**values)  # type: ignore[arg-type]


TEXTS = {"qorvex-style": "{subject}_{seq:2}", "zhyndel-style": "{short_hash}_x"}


def _table(
    by_category: dict[tuple[str, str], str] | None = None,
    global_name: str | None = None,
    texts: dict[str, str] | None = None,
    **naming: object,
):
    return build_table(texts or TEXTS, by_category or {}, global_name, _naming(**naming))


def test_default_when_nothing_is_assigned() -> None:
    got = resolve(_table(), format="Glorpic", topic="Vexmoor", branch="safe")
    assert (got.name, got.fell_back, got.bad_name) == ("hash", False, None)


def test_global_beats_the_default() -> None:
    got = resolve(_table(global_name="qorvex-style"), format="Glorpic", topic=None, branch="safe")
    assert got.name == "qorvex-style"


def test_format_beats_global() -> None:
    table = _table({("format", "Glorpic"): "zhyndel-style"}, "qorvex-style")
    assert resolve(table, format="Glorpic", topic=None, branch="safe").name == "zhyndel-style"
    assert resolve(table, format="Other", topic=None, branch="safe").name == "qorvex-style"


def test_topic_beats_format() -> None:
    table = _table(
        {("format", "Glorpic"): "zhyndel-style", ("topic", "Vexmoor"): "qorvex-style"},
        "descriptive",
    )
    assert resolve(table, format="Glorpic", topic="Vexmoor", branch="safe").name == "qorvex-style"
    assert resolve(table, format="Glorpic", topic="Else", branch="safe").name == "zhyndel-style"


def test_axes_are_separate_namespaces() -> None:
    # A topic named like a format must not pick up the format's assignment.
    table = _table({("format", "Vexmoor"): "qorvex-style"})
    assert resolve(table, format="Glorpic", topic="Vexmoor", branch="safe").name == "hash"


def test_builtin_names_resolve_without_a_stored_row() -> None:
    got = resolve(_table(global_name="dated"), format=None, topic=None, branch="safe")
    assert got.name == "dated"


def test_nsfw_override_applies_to_adult_rows_only() -> None:
    table = _table({("topic", "Vexmoor"): "qorvex-style"}, nsfw_template="zhyndel-style")
    assert resolve(table, format=None, topic="Vexmoor", branch="nsfw").name == "zhyndel-style"
    assert resolve(table, format=None, topic="Vexmoor", branch="safe").name == "qorvex-style"


def test_adult_rows_use_the_category_template_when_no_override() -> None:
    table = _table({("topic", "Vexmoor"): "qorvex-style"})  # R-NAME-4: nsfw_template unset
    assert resolve(table, format=None, topic="Vexmoor", branch="nsfw").name == "qorvex-style"


def test_unknown_override_name_is_skipped() -> None:
    table = _table({("topic", "Vexmoor"): "qorvex-style"}, nsfw_template="no-such")
    assert resolve(table, format=None, topic="Vexmoor", branch="nsfw").name == "qorvex-style"


def test_a_broken_stored_template_falls_back_to_the_default() -> None:
    # NAME-002.D7: the default, not the next level; the name is reported, never the text.
    secret = "{zhyndel-secret"
    table = _table(
        {("topic", "Vexmoor"): "broken"},
        "qorvex-style",
        texts={**TEXTS, "broken": secret},
    )
    got = resolve(table, format=None, topic="Vexmoor", branch="safe")
    assert (got.name, got.fell_back, got.bad_name) == ("hash", True, "broken")
    assert secret not in repr(got) and secret not in repr(table)


def test_an_unusable_default_is_refused_with_fixed_text() -> None:
    with pytest.raises(ResolveError) as raised:
        build_table(TEXTS, {}, None, _naming(default_template="no-such"))
    assert str(raised.value) == "naming.default_template names no usable template"
    assert raised.value.__cause__ is None and raised.value.__context__ is None
    with pytest.raises(ResolveError):
        build_table({"hash": "{oops"}, {}, None, _naming())


def test_a_stored_row_shadows_a_builtin_of_the_same_name() -> None:
    table = build_table({"hash": "{short_hash}_y"}, {}, None, _naming())
    got = resolve(table, format=None, topic=None, branch="safe")
    assert got.template == parse("{short_hash}_y")
