"""The VLM caption client (CAP-001.1; CAP-001.D2, D3, D4; R-CAP-1 to R-CAP-3).

`vlm_caption` is the caption node's one entry point. One call per image on the branch's model,
with the branch's prompt file (`caption_safe_v2` or `caption_nsfw_v2`, each replaceable on the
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
# CAP-004.D1: v2 adds R-CAP-4 (people and characters by visible traits); the v1 files stay.
CAPTION_PROMPTS: dict[str, str] = {"safe": "caption_safe_v2", "nsfw": "caption_nsfw_v2"}
# CAP-001.2: the registered `mark_error` reason for a file the caption VLM never answered.
UNANSWERED_REASON = "caption_vlm_unanswered"
MAX_SUBJECT_WORDS = 3  # R-CAP-1: `{subject}` is one to three words
MAX_TAGS = 8  # CAP-001.D2
_WHITESPACE = re.compile(r"\s+")
_ERR_BRANCH = "the caption branch must be 'safe' or 'nsfw'"


@dataclass(frozen=True)
class CaptionAnswer:
    """One image's caption. Every text field is image content: none is in the repr."""

    subject: str = field(repr=False)
    detail: str = field(repr=False)
    caption: str = field(repr=False)
    tags: tuple[str, ...] = field(repr=False)
    prompt_version: str  # the prompt's effective version (CAP-001.D3)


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


def _check(version: str) -> Callable[[dict[str, Any]], CaptionAnswer | Rejected]:
    def check(answer: dict[str, Any]) -> CaptionAnswer | Rejected:
        subject = _one_line(answer.get("subject"))
        detail = _one_line(answer.get("detail"))
        caption = _one_line(answer.get("caption"))
        raw_tags = answer.get("tags")
        if subject is None or detail is None or caption is None:
            return MISSING_FIELD
        if not subject:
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

    `model` is the branch's tag (`models.vlm_safe` or `models.vlm_nsfw`). `hint` is
    `files.original_sanitized` as stored, never the source path or the raw name (P-2, CAP-001.D4);
    None or blank gives no hint. Raises `VlmUnanswered` after a failed retry and lets
    `OllamaUnavailable` propagate.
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
        check=_check(prompt.effective_version),
        reason=UNANSWERED_REASON,
    )
