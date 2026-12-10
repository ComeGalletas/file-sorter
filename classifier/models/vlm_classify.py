"""The VLM classify client (CLS-004.2, CLS-004.D1, D2, D4, D6, D8, D9).

`vlm_classify` is the node's one entry point. It makes two calls on the same model: one for
format and topic (the schema's enums come from the categories) and one for the NSFW level (scale
A, never given a file name). Both go through `OllamaClient.generate_json` with the prompt files
`classify_v1` and `nsfw_level_v1`; nothing about sampling, context or images is hard-coded here.

The node opens the image (`open_working_frames`, P-2) and passes the PIL image in. This module reads
frames from it with `n_frames` and `seek`, converts each frame it uses to RGB itself, scales the
longest side down to `max_side` (never up) and sends it as JPEG, in memory only.

Failure kinds (CLS-004.D4):
- A failed answer is an HTTP error, a body that is not JSON, an answer cut off at the token limit,
  or a missing or out-of-enum field. It is retried once, at `retry_temperature`, and then raises
  `VlmUnanswered`.
- `OllamaUnavailable` (Ollama unreachable or timed out) propagates at once: it says nothing about
  one file, so the caller rolls the node back instead of marking files as failed.

Errors are fixed text, raised outside any `except` block, so they carry no cause or context and
never quote the file name, a category name or the model's answer.
"""

import base64
import io
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

from classifier.config import NsfwLevel
from classifier.models.classify_rules import UNSORTED, VlmAnswer
from classifier.models.ollama import (
    OllamaBadAnswer,
    OllamaClient,
    OllamaCutOff,
    OllamaError,
    OllamaUnavailable,
)
from classifier.models.prompts import Prompt, load_effective_prompt, neutralize

CLASSIFY_PROMPT = "classify_v1"
NSFW_PROMPT = "nsfw_level_v1"
NO_TOPIC = "none"  # the topic enum's "no topic clearly applies" (CLS-004.D1)
# CLS-004.D4: the registered `mark_error` reason for a file the VLM never answered.
UNANSWERED_REASON = "classify_vlm_unanswered"
MAX_FRAMES = 3  # first, middle and last (CLS-004.D2)
# Used when a prompt file sets no image keys; the committed files do (CLS-004.2.2).
DEFAULT_MAX_SIDE = 1024
DEFAULT_JPEG_QUALITY = 90

# CLS-007.D1: the lines of the two definition slots. The last two are the committed prompt's own.
FALLBACK_DEFINITION = "a category the user added; use it when its name fits the image"
UNSORTED_DEFINITION = "none of the above fits."
NO_TOPIC_DEFINITION = "no topic clearly applies."
_WHITESPACE = re.compile(r"\s+")

_ERR_IMAGE = "the image cannot be read as a picture"
_ERR_ENUM = "a category list is empty or holds a non-text name"


class VlmUnanswered(Exception):
    """The VLM gave no usable answer after one retry. The text is the registered reason.

    `causes` (CAP-003.1.1) holds one fixed code per attempt, in order: a check's `Rejected`
    code (e.g. `subject_empty`), `rejected` for a check without one, `cut_off`, `bad_answer`
    or `ollama_error`. Codes
    only, never answer text, so they may be logged and counted.
    """

    def __init__(self, reason: str, causes: tuple[str, ...] = ()) -> None:
        super().__init__(reason)
        self.causes = causes


@dataclass(frozen=True)
class Rejected:
    """A check's failed answer, with a fixed code naming the rule it broke (CAP-003.1.1)."""

    code: str


class VlmImageError(Exception):
    """A frame could not be decoded or encoded. Fixed text; the Pillow error is not quoted."""


@dataclass(frozen=True)
class ClassifyAnswer:
    """The format/topic call's result. `topic` is None for the schema's `none`."""

    format: str = field(repr=False)
    topic: str | None = field(repr=False)


def pick_frames(n_frames: int) -> list[int]:
    """The frame indexes the NSFW call looks at: first, middle and last, without repeats."""
    if n_frames <= 1:
        return [0]
    return sorted({0, n_frames // 2, n_frames - 1})


def encode_frame(frame: Image.Image, *, max_side: int, quality: int) -> str:
    """One frame as base64 JPEG: RGB, longest side at most `max_side`, never scaled up."""
    buffer = io.BytesIO()
    ok = True
    try:
        rgb = frame.convert("RGB")
        rgb.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        rgb.save(buffer, format="JPEG", quality=quality)
    except (OSError, ValueError, EOFError, SyntaxError):
        ok = False
    if not ok:  # raised outside the `except`, so no __context__ holds the Pillow error
        raise VlmImageError(_ERR_IMAGE)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def encode_frames(
    image: Image.Image, indexes: Iterable[int], *, max_side: int, quality: int
) -> list[str]:
    """The frames at `indexes`, each seeked to and encoded; the image is left on frame 0."""
    encoded: list[str] = []
    ok = True
    try:
        for index in indexes:
            image.seek(index)
            encoded.append(encode_frame(image, max_side=max_side, quality=quality))
        image.seek(0)
    except (OSError, ValueError, EOFError, SyntaxError, VlmImageError):
        ok = False
    if not ok:
        raise VlmImageError(_ERR_IMAGE)
    return encoded


def _names(base: Sequence[str], extra: str) -> list[str]:
    """`base` without repeats, plus `extra` when it is missing (D1: never duplicated)."""
    names = list(dict.fromkeys(base))
    if not all(isinstance(n, str) and n for n in names):
        raise ValueError(_ERR_ENUM)
    if extra not in names:
        names.append(extra)
    return names


def _one_line(text: str) -> str:
    """`text` on one line (any whitespace run, newlines included, becomes one space), then
    neutralized (CLS-007.D1): the collapse runs first, so a newline can't survive as a break."""
    return neutralize(_WHITESPACE.sub(" ", text).strip())


def render_definitions(
    names: Sequence[str],
    definitions: Mapping[str, str | None] | None,
    *,
    last: str,
    last_definition: str,
) -> str:
    """One `- <name>: <description>` line per name, in order, with `last` after the rest.

    A name with no usable description gets `FALLBACK_DEFINITION`; `last` (`unsorted` or `none`)
    always takes the committed wording, whatever the table says (CLS-007.D1).
    """
    defs = definitions or {}
    lines: list[str] = []
    for name in names:
        if name == last:
            continue
        text = defs.get(name)
        text = _one_line(text) if isinstance(text, str) else ""
        lines.append(f"- {name}: {text or FALLBACK_DEFINITION}")
    lines.append(f"- {last}: {last_definition}")
    return "\n".join(lines)


def usable_hint(hint: str | None) -> str | None:
    """The hint if it is non-blank text that encodes cleanly; otherwise None (fail closed)."""
    if not hint or not hint.strip():
        return None
    try:
        hint.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return hint


def run_vlm_call[T](
    client: OllamaClient,
    model: str,
    prompt: Prompt,
    *,
    user: str,
    system: str,
    schema: dict[str, Any],
    images: list[str],
    check: Callable[[dict[str, Any]], T | Rejected | None],
    reason: str = UNANSWERED_REASON,
) -> T:
    """Run the call; one retry at `retry_temperature`; `VlmUnanswered(reason)` after two failures.

    `check` turns the JSON answer into a result, or `Rejected` / None for a failed answer.
    `OllamaUnavailable` propagates at once. Shared by the classify and caption clients
    (CAP-001.1.2). The error carries each attempt's fixed cause code (CAP-003.1.1).
    """
    causes: list[str] = []
    for options in (prompt.options, prompt.retry_options):
        result: T | Rejected | None = None
        try:
            answer = client.generate_json(
                model,
                user,
                schema,
                options,
                prompt.keep_alive,
                think=prompt.think,
                images=images,
                system=system,
            )
            result = check(answer)
        except OllamaUnavailable:
            raise
        except OllamaCutOff:
            result = Rejected("cut_off")
        except OllamaBadAnswer:
            result = Rejected("bad_answer")
        except OllamaError:
            result = Rejected("ollama_error")
        if result is None:
            result = Rejected("rejected")
        if not isinstance(result, Rejected):
            return result
        causes.append(result.code)
    raise VlmUnanswered(reason, tuple(causes))


def _check_classify(
    formats: list[str], topics: list[str]
) -> Callable[[dict[str, Any]], ClassifyAnswer | None]:
    def check(answer: dict[str, Any]) -> ClassifyAnswer | None:
        fmt, topic = answer.get("format"), answer.get("topic")
        # Exact names: the enums come from the table (CLS-004.2 contract, point 6).
        if not isinstance(fmt, str) or fmt not in formats:
            return None
        if not isinstance(topic, str) or topic not in topics:
            return None
        # A topic that repeats the format is the topic twin: dropped, not retried (the same
        # request would repeat it). `decide` removes twins again as the backstop.
        if topic == NO_TOPIC or topic == fmt:
            return ClassifyAnswer(fmt, None)
        return ClassifyAnswer(fmt, topic)

    return check


def classify_image(
    client: OllamaClient,
    model: str,
    image: Image.Image,
    *,
    hint: str | None,
    formats: Sequence[str],
    topics: Sequence[str],
    prompt: Prompt | None = None,
    format_definitions: Mapping[str, str | None] | None = None,
    topic_definitions: Mapping[str, str | None] | None = None,
) -> ClassifyAnswer:
    """Format and topic of `image` from frame 0, with the sanitized name as a weak hint."""
    prompt = prompt or load_effective_prompt(CLASSIFY_PROMPT)
    format_names = _names(formats, UNSORTED)
    topic_names = _names(topics, NO_TOPIC)
    system = prompt.render(
        formats=", ".join(format_names),
        topics=", ".join(topic_names),
        format_definitions=render_definitions(
            format_names, format_definitions, last=UNSORTED, last_definition=UNSORTED_DEFINITION
        ),
        topic_definitions=render_definitions(
            topic_names, topic_definitions, last=NO_TOPIC, last_definition=NO_TOPIC_DEFINITION
        ),
    )
    schema = prompt.schema_with_enums(format=format_names, topic=topic_names)
    name = usable_hint(hint)
    user = prompt.render_user() if name is None else prompt.render_user(alt=True, name=name)
    images = encode_frames(
        image,
        [0],
        max_side=prompt.max_side or DEFAULT_MAX_SIDE,
        quality=prompt.jpeg_quality or DEFAULT_JPEG_QUALITY,
    )
    return run_vlm_call(
        client,
        model,
        prompt,
        user=user,
        system=system,
        schema=schema,
        images=images,
        check=_check_classify(format_names, topic_names),
    )


@dataclass(frozen=True)
class LevelAnswer:
    """The NSFW call's result: the model's raw level and its `traces` flag (CLS-007.D2)."""

    level: NsfwLevel
    traces: bool


def _check_level(answer: dict[str, Any]) -> LevelAnswer | None:
    level, traces = answer.get("nsfw_level"), answer.get("traces")
    if not isinstance(level, str) or level not in NsfwLevel.__members__:
        return None
    # CLS-007.D2: `traces` must be a real boolean; a missing or other value fails the answer.
    if not isinstance(traces, bool):
        return None
    return LevelAnswer(NsfwLevel[level], traces)


def rate_nsfw(
    client: OllamaClient,
    model: str,
    image: Image.Image,
    *,
    prompt: Prompt | None = None,
) -> LevelAnswer:
    """The NSFW level and `traces` flag of `image`; with no name argument, no name reaches the call.

    An animated image is rated in one call on its first, middle and last frames (CLS-004.D2).
    """
    prompt = prompt or load_effective_prompt(NSFW_PROMPT)
    indexes = pick_frames(getattr(image, "n_frames", 1))
    images = encode_frames(
        image,
        indexes,
        max_side=prompt.max_side or DEFAULT_MAX_SIDE,
        quality=prompt.jpeg_quality or DEFAULT_JPEG_QUALITY,
    )
    return run_vlm_call(
        client,
        model,
        prompt,
        user=prompt.render_user(alt=len(images) > 1),
        system=prompt.render(),
        schema=prompt.output_schema,
        images=images,
        check=_check_level,
    )


def vlm_classify(
    client: OllamaClient,
    model: str,
    image: Image.Image,
    *,
    hint: str | None,
    formats: Sequence[str],
    topics: Sequence[str],
    format_definitions: Mapping[str, str | None] | None = None,
    topic_definitions: Mapping[str, str | None] | None = None,
) -> VlmAnswer:
    """Both calls for one image: the node's entry point (CLS-004.2 contract).

    `formats` and `topics` are category names from the node's query; `unsorted` and `none` are
    added when missing. `format_definitions` and `topic_definitions` map a category name to its
    description, one mapping per axis, because a name can exist on both (CLS-007.D1; None, or a
    missing one, renders the fallback line). `hint` is `files.original_sanitized` as stored
    (None or blank: no hint).
    Raises `VlmUnanswered` after a failed retry and lets `OllamaUnavailable` propagate.
    """
    classify_prompt = load_effective_prompt(CLASSIFY_PROMPT)
    nsfw_prompt = load_effective_prompt(NSFW_PROMPT)
    chosen = classify_image(
        client,
        model,
        image,
        hint=hint,
        formats=formats,
        topics=topics,
        prompt=classify_prompt,
        format_definitions=format_definitions,
        topic_definitions=topic_definitions,
    )
    rated = rate_nsfw(client, model, image, prompt=nsfw_prompt)
    # CLS-004.8: the NSFW version joins only when its prompt is replaced locally.
    version = classify_prompt.effective_version
    if nsfw_prompt.replacement_hash is not None:
        version = f"{version}/{nsfw_prompt.effective_version}"
    return VlmAnswer(
        format=chosen.format,
        topic=chosen.topic,
        level=rated.level,
        prompt_version=version,
        nsfw_traces=rated.traces,
    )
