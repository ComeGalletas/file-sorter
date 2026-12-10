"""The Ollama text client (MOD-001.1, R-MOD-1, P-3, C-13).

Every Ollama call in the app goes through `OllamaClient`. It talks to the compose `ollama`
service (or localhost) over `httpx` and refuses any other host. The request carries an `images`
field only when the caller passes images (CLS-004.2.1), and a `system` field only when it passes
a system prompt.

Nothing about the model is hard-coded here. The caller passes the tag (`models.text_llm`) and
the sampling options and `keep_alive` from the prompt file's front matter (MOD-001.D1).

The `transport` argument is a plain `httpx.BaseTransport`: tests pass an `httpx.MockTransport`,
and the default tiers pass the recorded-response replay (TST-005.1), so they never reach Ollama.

Errors never carry the prompt or the model's answer, only a short hash of the prompt.

`loaded_models()` reads `/api/ps` for the status page (MOD-003.1) and never raises.
"""

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self

import httpx

HOST_ENV = "OLLAMA_HOST"
GENERATE_PATH = "/api/generate"
# MOD-001.D4: the first call after a model swap loads a 6–9 GB model (R-MOD-1).
DEFAULT_TIMEOUT = 300.0
PS_PATH = "/api/ps"
# MOD-003.D1: a status read must not hang a page for a model-load timeout (R-API-2).
PS_TIMEOUT = 5.0
# The compose service and localhost, exactly (CLAUDE.md network rule). Never widen this.
ALLOWED_HOSTS = frozenset({"ollama", "localhost", "127.0.0.1", "::1"})


class OllamaError(Exception):
    """An Ollama call failed: refused host, connection, timeout, HTTP status or bad JSON."""


class OllamaUnavailable(OllamaError):
    """Ollama could not be reached or did not answer in time (CLS-004.2.2).

    Unlike a bad status or a bad body, this says nothing about one answer, so a caller lets it
    propagate instead of marking the file as failed. It is still an `OllamaError`.
    """


class OllamaCutOff(OllamaError):
    """Ollama's answer was cut off at the token limit, `done_reason: length` (MOD-005.1).

    A cut-off answer is an error by design, so the caller fails closed (MOD-001.D5). The type
    lets a caller give it its own reason without matching the message text (SAN-005.D2). It is
    still an `OllamaError`, so every handler of that keeps working, and its message is the same
    fixed text as before.
    """


class OllamaBadAnswer(OllamaError):
    """Ollama answered, but the answer is not a JSON object (CAP-003.1.1).

    The type lets a caller name the cause of a failed call with a fixed code, without matching
    the message text. It is still an `OllamaError`, and its message is the same fixed text.
    """


@dataclass(frozen=True)
class LoadedModel:
    """One model Ollama holds in memory, from `/api/ps` (MOD-003.1, R-API-2)."""

    name: str
    size_vram: int  # bytes


def _loaded_model(entry: object) -> LoadedModel | None:
    """One `/api/ps` entry, or None unless it has a non-empty name and a non-negative int VRAM."""
    if not isinstance(entry, dict):
        return None
    name = entry.get("name")
    size_vram = entry.get("size_vram")
    if not isinstance(name, str) or not name:
        return None
    if type(size_vram) is not int or size_vram < 0:
        return None
    return LoadedModel(name=name, size_vram=size_vram)


def _prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:8]


def check_host(host: str) -> httpx.URL:
    """The parsed host URL, or `OllamaError` unless it is the compose service or localhost."""
    try:
        url = httpx.URL(host)
    except httpx.InvalidURL as exc:
        raise OllamaError(f"invalid Ollama host URL: {exc}") from None
    if url.scheme not in {"http", "https"}:
        raise OllamaError(f"Ollama host must use http or https, not {url.scheme!r}")
    if url.userinfo:
        raise OllamaError("Ollama host must not carry credentials")
    if url.host not in ALLOWED_HOSTS:
        raise OllamaError(
            f"Ollama host {url.host!r} is not allowed: only {', '.join(sorted(ALLOWED_HOSTS))}"
        )
    if url.path not in {"", "/"} or url.query or url.fragment:
        raise OllamaError("Ollama host must be a bare scheme://host[:port]")
    return url


class OllamaClient:
    """A text client for Ollama's `/api/generate`, with structured JSON output."""

    def __init__(
        self,
        host: str,
        transport: httpx.BaseTransport | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        # The check runs even with a transport, so a test transport cannot hide a bad host.
        self.host = check_host(host)
        self._http = httpx.Client(base_url=self.host, transport=transport, timeout=timeout)

    @classmethod
    def from_env(
        cls, transport: httpx.BaseTransport | None = None, timeout: float = DEFAULT_TIMEOUT
    ) -> Self:
        """A client for `OLLAMA_HOST` (compose sets it). There is no default URL."""
        host = os.environ.get(HOST_ENV)
        if not host:
            raise OllamaError(f"{HOST_ENV} is not set")
        return cls(host, transport=transport, timeout=timeout)

    def generate_json(
        self,
        model: str,
        prompt: str,
        schema: Mapping[str, Any],
        options: Mapping[str, Any],
        keep_alive: str | int,
        think: bool | None = None,
        raw: bool = False,
        images: Sequence[str] | None = None,
        system: str | None = None,
    ) -> dict[str, Any]:
        """Run `prompt` on `model` and return its answer, constrained to the JSON `schema`.

        `raw=True` sends the prompt without Ollama's chat template, so the prompt carries its
        own (MOD-001.D5). An answer cut off at the token limit is an error (fail closed).
        `images` are base64 strings and `system` the system prompt; each is sent only when given.
        """
        body: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "format": dict(schema),
            "options": dict(options),
            "keep_alive": keep_alive,
            "stream": False,
        }
        if think is not None:
            body["think"] = think
        if raw:
            body["raw"] = True
        if images:
            body["images"] = list(images)
        if system is not None:
            body["system"] = system
        where = f"model {model!r}, prompt {_prompt_hash(prompt)}"
        # The errors below are raised outside the `except` from fixed text, so neither
        # __cause__ nor __context__ holds the httpx error (CLS-004.2.8, CLS-004.2.9).
        failure: str | None = None
        unavailable = True
        try:
            response = self._http.post(GENERATE_PATH, json=body)
        except httpx.TimeoutException as exc:
            failure = f"Ollama timed out ({where}): {type(exc).__name__}"
        except httpx.TransportError as exc:
            failure = f"cannot reach Ollama ({where}): {type(exc).__name__}"
        except httpx.DecodingError:
            # A body that cannot be decoded is an answer failure, not an outage.
            failure = f"Ollama sent a body that cannot be decoded ({where})"
            unavailable = False
        if failure is not None:
            raise (OllamaUnavailable if unavailable else OllamaError)(failure)
        if response.is_error:
            raise OllamaError(f"Ollama returned HTTP {response.status_code} ({where})")
        try:
            payload = response.json()
        except ValueError:
            raise OllamaError(f"Ollama sent a body that is not JSON ({where})") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("response"), str):
            raise OllamaError(f"Ollama's body has no text `response` field ({where})")
        if payload.get("done_reason") == "length":
            raise OllamaCutOff(f"Ollama's answer was cut off at the token limit ({where})")
        try:
            answer = json.loads(payload["response"])
        except ValueError:
            raise OllamaBadAnswer(f"Ollama's answer is not valid JSON ({where})") from None
        if not isinstance(answer, dict):
            raise OllamaBadAnswer(f"Ollama's answer is not a JSON object ({where})")
        return answer

    def loaded_models(self) -> list[LoadedModel] | None:
        """The models Ollama holds now, from `GET /api/ps`; `[]` when none is loaded.

        Any transport, status or parse failure returns None ("n/a" on the status page), and so
        does one malformed entry: a partial list would look complete (MOD-003.1). Nothing is
        raised and no exception text is kept.
        """
        failed = False
        try:
            response = self._http.get(PS_PATH, timeout=PS_TIMEOUT)
        except httpx.HTTPError:
            failed = True
        if failed or response.is_error:
            return None
        try:
            payload = response.json()
        except ValueError:
            failed = True
        if failed or not isinstance(payload, dict):
            return None
        entries = payload.get("models")
        if not isinstance(entries, list):
            return None
        models = [_loaded_model(entry) for entry in entries]
        if any(model is None for model in models):
            return None
        return [model for model in models if model is not None]

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
