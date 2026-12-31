"""The privacy check (SAN-010.1; R-SAN-10, R-NAME-11, R-CAP-3, P-2).

One call per file on `models.vlm_safe` with `prompts/privacy_v2.md` (replaceable on the box by
`prompts/local/`, R-CLS-8). It receives **the image only**: there is no name, hint or caption
parameter, and the user line has no slot. It answers `real_face` (`none`, `real` or
`identifiable`) and `personal_data`, with the prompt's effective version.

**Fail-safe (R-SAN-10):** an answer that fails twice (cut off, not JSON, a value outside the
schema, an Ollama error) or an image that cannot be encoded gives `identifiable` and
`personal_data = true`, with fixed cause codes; it never raises for one file. `OllamaUnavailable`
propagates: a down Ollama is not an answer about the file, as in classify and caption
(SAN-010.D5).

The schema's `observation` is asked first, so the model looks before it answers, and is then
discarded: never returned, stored, logged or put in a repr (SAN-010.1, the lead on #349).

`check_privacy_batch` runs one stage's images in order on one model, so the per-stage batch
(R-PIPE-1) keeps R-MOD-1's single resident model; `privacy_v2` pins the same `num_ctx` as every
prompt file. The classify-node wiring is SAN-010.3.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from PIL import Image

from classifier.models.ollama import OllamaClient
from classifier.models.prompts import Prompt, load_effective_prompt
from classifier.models.vlm_classify import (
    DEFAULT_JPEG_QUALITY,
    DEFAULT_MAX_SIDE,
    Rejected,
    VlmImageError,
    VlmUnanswered,
    encode_frames,
    pick_frames,
    run_vlm_call,
)

# CAP-006.1: v2 tells game screens and stylized game characters from photos and documents.
# v1 stays loadable and traceable (R-CAP-3).
PRIVACY_PROMPT = "privacy_v2"
UNANSWERED_REASON = "privacy_vlm_unanswered"
IMAGE_UNREADABLE = "image_unreadable"  # the cause code when the frames cannot be encoded


class RealFace(StrEnum):
    """R-SAN-10's three values; anything but NONE blocks the fictional-name exception."""

    NONE = "none"
    REAL = "real"
    IDENTIFIABLE = "identifiable"


@dataclass(frozen=True)
class PrivacyAnswer:
    """One file's privacy check. `causes` is empty for a real answer, else the fail-safe's codes."""

    real_face: RealFace
    personal_data: bool
    prompt_version: str
    causes: tuple[str, ...] = ()

    @property
    def failed_safe(self) -> bool:
        return bool(self.causes)


def _fail_safe(version: str, causes: tuple[str, ...]) -> PrivacyAnswer:
    # R-SAN-10: when unsure or when the call fails, identifiable; R-NAME-11: personal data true.
    return PrivacyAnswer(RealFace.IDENTIFIABLE, True, version, causes or ("rejected",))


def _check(version: str) -> Callable[[dict[str, Any]], PrivacyAnswer | Rejected]:
    def check(answer: dict[str, Any]) -> PrivacyAnswer | Rejected:
        face, personal = answer.get("real_face"), answer.get("personal_data")
        if not isinstance(face, str) or face not in RealFace._value2member_map_:
            return Rejected("real_face")
        if not isinstance(personal, bool):  # a real boolean only, like the NSFW `traces`
            return Rejected("personal_data")
        # `observation` is read by nobody: it is dropped here with the rest of the answer.
        return PrivacyAnswer(RealFace(face), personal, version)

    return check


def check_privacy(
    client: OllamaClient,
    model: str,
    image: Image.Image,
    *,
    prompt: Prompt | None = None,
) -> PrivacyAnswer:
    """The privacy check of `image` on `model` (`models.vlm_safe`); never raises for this file.

    An animated image is checked in one call on its first, middle and last frames.
    """
    prompt = prompt or load_effective_prompt(PRIVACY_PROMPT)
    version = prompt.effective_version
    try:
        images = encode_frames(
            image,
            pick_frames(getattr(image, "n_frames", 1)),
            max_side=prompt.max_side or DEFAULT_MAX_SIDE,
            quality=prompt.jpeg_quality or DEFAULT_JPEG_QUALITY,
        )
    except VlmImageError:
        return _fail_safe(version, (IMAGE_UNREADABLE,))
    try:
        return run_vlm_call(
            client,
            model,
            prompt,
            user=prompt.render_user(alt=len(images) > 1),
            system=prompt.render(),
            schema=prompt.output_schema,
            images=images,
            check=_check(version),
            reason=UNANSWERED_REASON,
        )
    except VlmUnanswered as exc:
        return _fail_safe(version, exc.causes)


def check_privacy_batch(
    client: OllamaClient, model: str, images: Iterable[Image.Image]
) -> list[PrivacyAnswer]:
    """One stage's privacy checks, in order, on one model and one loaded prompt (R-PIPE-1).

    Each image's failure is its own fail-safe answer; only `OllamaUnavailable` stops the batch.
    """
    prompt = load_effective_prompt(PRIVACY_PROMPT)
    return [check_privacy(client, model, image, prompt=prompt) for image in images]
