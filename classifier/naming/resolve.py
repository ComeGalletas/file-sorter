"""NAME-002.1.1: which template a file gets (R-NAME-1, R-NAME-4; NAME-002.D3, D7).

Precedence: the topic's assignment, then the format's, then the global one, then
`naming.default_template` (NAME-002.D3). An adult row uses `naming.nsfw_template` instead when
that is set (R-NAME-4). Templates are looked up by name in `naming_templates`, and a name the
table doesn't hold falls back to the built-in of that name in code.

A stored template that fails `parse()` is skipped for the default template (NAME-002.D7): it can
only happen after an edit outside the CLI, which validates. `Resolved.fell_back` says so, and
`Resolved.bad_name` is the template's *name*, never its text, so the caller can log it.

No logging and no file access here. Errors are fixed text, raised outside any `except` block.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

import psycopg

from classifier.config import NamingConfig
from classifier.naming.templates import BUILTINS, Template, TemplateError, parse

_ERR_DEFAULT = "naming.default_template names no usable template"

_TEMPLATES = "select name, template from naming_templates"
_ASSIGNMENTS = """
select a.scope, c.axis, c.name, t.name
  from template_assignments a
  join naming_templates t on t.id = a.template_id
  left join categories c on c.id = a.category_id
"""


class ResolveError(Exception):
    """The settings and the table leave no usable default template. Fixed text only."""


@dataclass(frozen=True)
class Resolved:
    """The template chosen for one row: its name, its parsed form, and whether it is a fallback."""

    name: str
    template: Template = field(repr=False)
    fell_back: bool = False
    bad_name: str | None = None  # the stored template that failed to parse (D7)


@dataclass(frozen=True)
class TemplateTable:
    """Everything resolution needs, loaded once per node run. `parsed` maps a template name to
    its parse, or None when the stored text doesn't parse."""

    parsed: Mapping[str, Template | None] = field(repr=False)
    by_category: Mapping[tuple[str, str], str] = field(repr=False)  # (axis, name) -> template name
    global_name: str | None
    default_name: str
    nsfw_name: str | None


def _parse_all(texts: Mapping[str, str]) -> dict[str, Template | None]:
    parsed: dict[str, Template | None] = {}
    for name, text in texts.items():
        template = None
        try:
            template = parse(text)
        except TemplateError:  # fixed text; the stored text is not quoted anywhere
            template = None
        parsed[name] = template
    return parsed


def build_table(
    texts: Mapping[str, str],
    by_category: Mapping[tuple[str, str], str],
    global_name: str | None,
    naming: NamingConfig,
) -> TemplateTable:
    """A table from stored rows. Names the table lacks resolve to the built-in of that name."""
    merged = {**BUILTINS, **texts}  # a stored row shadows a built-in of the same name
    table = TemplateTable(
        _parse_all(merged),
        dict(by_category),
        global_name,
        naming.default_template,
        naming.nsfw_template,
    )
    if table.parsed.get(table.default_name) is None:
        raise ResolveError(_ERR_DEFAULT)
    return table


def load_table(conn: psycopg.Connection, naming: NamingConfig) -> TemplateTable:
    """Read the templates and their assignments (read-only)."""
    texts = {str(n): str(t) for n, t in conn.execute(_TEMPLATES).fetchall()}
    by_category: dict[tuple[str, str], str] = {}
    global_name: str | None = None
    for scope, axis, category, template in conn.execute(_ASSIGNMENTS).fetchall():
        if scope == "global":
            global_name = str(template)
        else:
            by_category[(str(axis), str(category))] = str(template)
    return build_table(texts, by_category, global_name, naming)


def resolve(
    table: TemplateTable, *, format: str | None, topic: str | None, branch: str
) -> Resolved:
    """The template for a row with this format, topic and branch (R-NAME-4, NAME-002.D3)."""
    candidates: list[str] = []
    if branch == "nsfw" and table.nsfw_name is not None:
        candidates.append(table.nsfw_name)  # R-NAME-4: the override outranks the assignments
    if topic is not None and ("topic", topic) in table.by_category:
        candidates.append(table.by_category[("topic", topic)])
    if format is not None and ("format", format) in table.by_category:
        candidates.append(table.by_category[("format", format)])
    if table.global_name is not None:
        candidates.append(table.global_name)
    bad: str | None = None
    for name in candidates:
        if name not in table.parsed:
            continue  # a name the table doesn't know: next level
        template = table.parsed[name]
        if template is not None:
            return Resolved(name, template)
        bad = name  # NAME-002.D7: the chosen template is broken, so the default, not the next level
        break
    default = table.parsed[table.default_name]
    assert default is not None  # build_table refused otherwise
    return Resolved(table.default_name, default, fell_back=bad is not None, bad_name=bad)
