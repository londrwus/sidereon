"""Anthropic Claude (Haiku) wrapper implementing the LLMClient protocol.

Every public method returns None instead of raising, so callers can fall back to rule-based logic.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import anthropic

from app.core.config import Settings
from app.core.http import sdk_http_client

log = logging.getLogger(__name__)

_FENCE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)


def cached_system(text: str, *extra: str) -> list[dict[str, Any]]:
    """System blocks with a cache breakpoint on the stable first block; volatile extras go after it."""
    blocks: list[dict[str, Any]] = [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]
    blocks.extend({"type": "text", "text": e} for e in extra if e)
    return blocks


def _salvage_array(text: str, start: int) -> list | None:
    """Decode the elements of a (possibly truncated or malformed) array that starts at text[start] == "["."""
    decoder = json.JSONDecoder()
    items: list[Any] = []
    i = start + 1
    n = len(text)
    while i < n:
        while i < n and (text[i].isspace() or text[i] == ","):
            i += 1
        if i >= n or text[i] == "]":
            break
        try:
            value, i = decoder.raw_decode(text, i)
        except ValueError:
            break
        items.append(value)
    return items or None


def extract_json(text: str | None) -> dict | list | None:
    """Best-effort JSON extraction that keeps top-level arrays intact.

    Order: whole stripped text, fenced blocks, the outermost span starting at the first "{" or "[" (whichever comes
    first), a raw decode from that position, and for arrays the salvageable leading elements. Never returns an inner
    element of a top-level array on its own.
    """
    if not text:
        return None
    candidates = [text.strip()]
    candidates.extend(m.strip() for m in _FENCE.findall(text))
    for cand in candidates:
        try:
            value = json.loads(cand)
        except (ValueError, TypeError):
            continue
        if isinstance(value, dict | list):
            return value
    for source in [*(c for c in candidates[1:]), text]:
        starts = [i for i in (source.find("{"), source.find("[")) if i >= 0]
        if not starts:
            continue
        start = min(starts)
        opener = source[start]
        closer = "}" if opener == "{" else "]"
        end = source.rfind(closer)
        if end > start:
            try:
                value = json.loads(source[start : end + 1])
            except ValueError:
                pass
            else:
                if isinstance(value, dict | list):
                    return value
        try:
            value, _ = json.JSONDecoder().raw_decode(source, start)
        except ValueError:
            if opener == "[":
                value = _salvage_array(source, start)
            else:  # a truncated {"items": [ ... ] wrapper: keep the complete leading items of its first array
                inner = source.find("[", start)
                value = _salvage_array(source, inner) if inner >= 0 else None
        if isinstance(value, dict | list):
            return value
    return None


def text_of(message: Any) -> str:
    return "".join(b.text for b in message.content if getattr(b, "type", None) == "text")


THINKING_ROOM = 14_000


class AnthropicLLM:
    def __init__(self, settings: Settings, timeout: float = 120.0) -> None:
        self.model = settings.anthropic_model
        self.effort = settings.anthropic_effort
        self._client: anthropic.AsyncAnthropic | None = None
        if settings.anthropic_api_key:
            self._client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key, timeout=timeout, max_retries=1,
                                                    http_client=sdk_http_client("anthropic", anthropic.DefaultAsyncHttpxClient))

    @property
    def available(self) -> bool:
        return self._client is not None

    @property
    def client(self) -> anthropic.AsyncAnthropic | None:
        return self._client

    async def _create(self, system: str, user: str, max_tokens: int) -> Any | None:
        if self._client is None:
            return None
        try:
            msg = await self._client.messages.create(
                model=self.model,
                # adaptive thinking (on by default) shares max_tokens with the answer: leave room for it
                max_tokens=max_tokens + THINKING_ROOM,
                system=cached_system(system),
                output_config={"effort": self.effort},
                messages=[{"role": "user", "content": user}],
            )
        except anthropic.APIConnectionError as exc:
            log.warning("anthropic connection error: %s", exc)
            return None
        except anthropic.APIStatusError as exc:
            log.warning("anthropic API error %s: %s", exc.status_code, exc.message)
            return None
        except Exception:
            log.exception("anthropic call failed")
            return None
        if msg.stop_reason == "refusal":
            log.info("anthropic refusal")
            return None
        return msg

    async def complete_json_fast(self, system: str, user: str, max_tokens: int = 400) -> dict | list | None:
        """Short extraction / classification on the hot path: no thinking, low effort (~0.5-1 s instead of 5-10 s)."""
        if self._client is None:
            return None
        sys = system.rstrip() + "\n\nRespond with a single valid JSON value only. No prose, no markdown fences."
        try:
            msg = await self._client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=cached_system(sys),
                thinking={"type": "disabled"},
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": user}],
            )
        except anthropic.APIStatusError as exc:
            log.warning("anthropic fast API error %s: %s", exc.status_code, exc.message)
            return None
        except Exception as exc:  # noqa: BLE001
            log.warning("anthropic fast call failed: %s", exc)
            return None
        if msg.stop_reason == "refusal":
            return None
        return extract_json(text_of(msg))

    async def complete_text(self, system: str, user: str, max_tokens: int = 800) -> str | None:
        msg = await self._create(system, user, max_tokens)
        if msg is None:
            return None
        return text_of(msg).strip() or None

    async def complete_json(self, system: str, user: str, max_tokens: int = 1200) -> dict | list | None:
        sys = system.rstrip() + "\n\nRespond with a single valid JSON value only. No prose, no markdown fences."
        msg = await self._create(sys, user, max_tokens)
        if msg is None:
            return None
        parsed = extract_json(text_of(msg))
        if parsed is None:
            log.info("anthropic JSON extraction failed (stop_reason=%s)", msg.stop_reason)
        return parsed
