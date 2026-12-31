"""The VLM caption client (CAP-001.1; CAP-001.D2, D3, D4; R-CAP-1 to R-CAP-3).

`vlm_caption` is the caption node's one entry point. One call per image on the branch's model,
with the branch's prompt file (`caption_safe_v4` or `caption_nsfw_v4`, each replaceable on the
box by `prompts/local/`, answer 5). It reuses classify's pieces: `pick_frames` (a still sends
frame 0; an animated image its unique first, middle and last frames), `encode_frames`, the hint
check and `run_vlm_call` (one retry, then `VlmUnanswered`; `OllamaUnavailable` propagates).

The answer is model output about image content, so every text field of `CaptionAnswer` stays out
of its repr, and this module never logs. It is raw: the caption node sanitizes it before anything
is stored (CAP-001.D1). Errors are fixed text and never quote the hint or the answer.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from PIL import Image

from classifier.models.ollama import OllamaClient
from classifier.models.prompts import Prompt, load_effective_prompt
from classifier.models.vlm_classify import (
    DEFAULT_JPEG_QUALITY,
    DEFAULT_MAX_SIDE,
    Rejected,
    encode_frames,
    pick_frames,
    run_vlm_call,
    usable_hint,
)

Branch = Literal["safe", "nsfw"]
# CAP-004.D1: v2 added R-CAP-4 (people and characters by visible traits). CAP-005.1: v3 adds
# R-CAP-5's visual fields and `reference`. CAP-007.2: v4 gives `reference` only with evidence.
# The v1 to v3 files stay (R-CAP-3).
CAPTION_PROMPTS: dict[str, str] = {"safe": "caption_safe_v4", "nsfw": "caption_nsfw_v4"}
# CAP-001.2: the registered `mark_error` reason for a file the caption VLM never answered.
UNANSWERED_REASON = "caption_vlm_unanswered"
MAX_SUBJECT_WORDS = 3  # R-CAP-1: `{subject}` is one to three words
MAX_TAGS = 8  # CAP-001.D2
MAX_COLOR_WORDS = 3  # R-CAP-5: the one to three main colors (CAP-005.1, the lead's answer c)
VISUAL_FIELDS = ("colors", "clothing", "setting")  # R-CAP-5
_WHITESPACE = re.compile(r"\s+")
# CAP-007.1: a `reference` that is wholly one of these "no title" phrases means none, like "".
# Matched on the whole value, lowercased, with wrapping quotes, brackets and trailing punctuation
# dropped, so a real title that only starts with "No" (synthetic: "No Zorp Left") stays.
_NO_TITLE = re.compile(
    r"none|nothing|n/?a|unknown|not (?:recogni[sz]ed|known|identified|applicable)"
    r"|(?:no|not an?|none)(?: (?:known|recogni[sz]ed|recogni[sz]able|identifiable|existing|"
    r"specific|clear|fictional|visible))*"
    r" (?:reference|title|name|character|franchise|artwork|work|match|series)s?"
    r"(?: (?:found|available|identified|given|recogni[sz]ed|present|visible|detected|known))?"
)
_NO_TITLE_TRIM = " \"'`()[]{}.!?,;:"  # `_one_line` has already made whitespace single spaces
_ERR_BRANCH = "the caption branch must be 'safe' or 'nsfw'"


@dataclass(frozen=True)
class CaptionAnswer:
    """One image's caption. Every text field is image content: none is in the repr."""

    subject: str = field(repr=False)
    detail: str = field(repr=False)
    caption: str = field(repr=False)
    tags: tuple[str, ...] = field(repr=False)
    prompt_version: str  # the prompt's effective version (CAP-001.D3)
    # R-CAP-5: set from v3 on; None from a v1 or v2 prompt, which does not ask for them.
    colors: str | None = field(default=None, repr=False)
    clothing: str | None = field(default=None, repr=False)
    setting: str | None = field(default=None, repr=False)
    # R-CAP-1, R-SAN-10: a fictional name, or None: "" (CAP-005.D5) or a "no title" phrase
    # (CAP-007.1) means none.
    reference: str | None = field(default=None, repr=False)


def _one_line(value: Any) -> str | None:
    """`value` trimmed, with every whitespace run made one space; None when it is not text."""
    if not isinstance(value, str):
        return None
    return _WHITESPACE.sub(" ", value).strip()


# CAP-003.1.1: the fixed code of each rule an answer can break, carried by `VlmUnanswered.causes`.
MISSING_FIELD = Rejected("missing_field")
SUBJECT_EMPTY = Rejected("subject_empty")
CAPTION_EMPTY = Rejected("caption_empty")
TAGS_SHAPE = Rejected("tags_shape")
TAGS_COUNT = Rejected("tags_count")


def _reference(value: str) -> str | None:
    """The `reference` value, or None for "" (CAP-005.D5) or a "no title" phrase (CAP-007.1)."""
    bare = value.lower().strip(_NO_TITLE_TRIM)  # '""' or "." alone are empty too
    if not bare or _NO_TITLE.fullmatch(bare):
        return None
    return value


def _visual(answer: dict[str, Any]) -> dict[str, str | None] | Rejected:
    """The v3 fields: every key required as text, `colors` cut to three words.

    CAP-005.D9 (provisional; narrows D6): the keys are required, but a visual field may be ""
    (a plain or abstract picture has no outfit or object), so an empty auxiliary field never
    costs the file its caption. A generic word alone is measured by the eval, not rejected.
    """
    values: dict[str, str | None] = {}
    for name in (*VISUAL_FIELDS, "reference"):
        value = _one_line(answer.get(name))
        if value is None:
            return MISSING_FIELD
        values[name] = value
    values["colors"] = " ".join(str(values["colors"]).split(" ")[:MAX_COLOR_WORDS])
    values["reference"] = _reference(str(values["reference"]))
    return values


def _check(
    version: str, visual: bool = False
) -> Callable[[dict[str, Any]], CaptionAnswer | Rejected]:
    """The answer check; `visual` when the prompt's schema asks for R-CAP-5's fields (v3 on)."""

    def check(answer: dict[str, Any]) -> CaptionAnswer | Rejected:
        subject = _one_line(answer.get("subject"))
        detail = _one_line(answer.get("detail"))
        caption = _one_line(answer.get("caption"))
        raw_tags = answer.get("tags")
        if subject is None or detail is None or caption is None:
            return MISSING_FIELD
        extra: dict[str, str | None] = {}
        if visual:
            checked = _visual(answer)
            if isinstance(checked, Rejected):
                return checked
            extra = checked
            # CAP-005.D10 (provisional): a picture with no figure or object can leave `subject`
            # empty under v3; its `colors` (at most three words, so R-CAP-1 holds) stands in.
            if not subject and extra["colors"]:
                subject = str(extra["colors"])
        if not subject:  # also when both `subject` and `colors` are empty
            return SUBJECT_EMPTY
        # CAP-003.1.3 (provisional, listed for the human): a longer subject keeps its first
        # three words, which still meets R-CAP-1, instead of costing the file its caption.
        subject = " ".join(subject.split(" ")[:MAX_SUBJECT_WORDS])
        if not caption:
            return CAPTION_EMPTY
        if not isinstance(raw_tags, list):
            return TAGS_SHAPE
        tags: list[str] = []
        for raw in raw_tags:
            tag = _one_line(raw)
            if tag is None:
                return TAGS_SHAPE
            if tag:  # CAP-003.1.3 (provisional): an empty tag is dropped, not a failed answer
                tags.append(tag)
        if len(tags) > MAX_TAGS:  # counted after the drop (PR #325 review)
            return TAGS_COUNT
        return CaptionAnswer(
            subject=subject,
            detail=detail,
            caption=caption,
            tags=tuple(dict.fromkeys(tags)),
            prompt_version=version,
            **extra,
        )

    return check


def load_caption_prompt(branch: Branch) -> Prompt:
    """The branch's effective caption prompt; any other branch is a `ValueError`."""
    name = CAPTION_PROMPTS.get(branch) if isinstance(branch, str) else None
    if name is None:
        raise ValueError(_ERR_BRANCH)
    return load_effective_prompt(name)


def vlm_caption(
    client: OllamaClient,
    model: str,
    image: Image.Image,
    *,
    hint: str | None,
    branch: Branch,
) -> CaptionAnswer:
    """Caption `image` with the branch's prompt (CAP-001.1 contract, `docs/plans/m5.md`).

    `model` is the branch's tag (`models.vlm_safe` or `models.vlm_nsfw`). `hint` is the one name
    the node passes: `files.original_sanitized` as stored, or, for a file the privacy check
    clears, the original stem with only the `literal` and `regex` rules applied (P-2's one
    exception, R-SAN-10). It is never the source path or the raw name (P-2, CAP-001.D4); the
    client treats both alike. None or blank gives no hint. Raises `VlmUnanswered` after a failed
    retry and lets `OllamaUnavailable` propagate.
    """
    prompt = load_caption_prompt(branch)
    images = encode_frames(
        image,
        pick_frames(getattr(image, "n_frames", 1)),
        max_side=prompt.max_side or DEFAULT_MAX_SIDE,
        quality=prompt.jpeg_quality or DEFAULT_JPEG_QUALITY,
    )
    name = usable_hint(hint)
    user = prompt.render_user() if name is None else prompt.render_user(alt=True, name=name)
    return run_vlm_call(
        client,
        model,
        prompt,
        user=user,
        system=prompt.render(),
        schema=prompt.output_schema,
        images=images,
        check=_check(prompt.effective_version, "colors" in prompt.output_schema["properties"]),
        reason=UNANSWERED_REASON,
    )
