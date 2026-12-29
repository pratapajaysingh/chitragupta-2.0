"""LLM client for calling the configured model endpoint (OpenAI-compatible API)."""

from __future__ import annotations

import json
import logging
import asyncio
import os
import time
import threading
from email.utils import parsedate_to_datetime

_gate = threading.Lock()
_next_call = 0.0
_blocked_until = 0.0


async def _reserve_request():
    global _next_call
    interval = 60 / max(1, float(os.getenv("LLM_RPM", "30")))
    while True:
        with _gate:
            now = time.monotonic()
            if now < _blocked_until:
                raise LLMError("Provider cooldown (429)")
            delay = _next_call - now
            if delay <= 0:
                _next_call = now + interval
                return
        await asyncio.sleep(delay)


def _cooldown(exc, fallback):
    global _blocked_until
    raw = getattr(getattr(exc, "response", None), "headers", {}).get("retry-after")
    try:
        delay = float(raw)
    except (ValueError, TypeError):
        try:
            delay = parsedate_to_datetime(raw).timestamp() - time.time()
        except (TypeError, ValueError, OverflowError, AttributeError):
            delay = fallback
    with _gate:
        _blocked_until = max(_blocked_until, time.monotonic() + max(1, delay))
    return max(1, delay)

import re
from typing import Any

from openai import AsyncOpenAI, APITimeoutError

from .config import get_settings

logger = logging.getLogger(__name__)


class LLMError(Exception):
    """Raised when the LLM call fails."""


class LLMTimeoutError(LLMError):
    """The provider exceeded its configured per-request deadline."""


class LLMNotConfiguredError(LLMError):
    """Raised when LLM_BASE_URL or LLM_MODEL is not configured."""


def _get_client() -> AsyncOpenAI:
    """Create an AsyncOpenAI client from current settings."""
    settings = get_settings()
    if not settings.llm_base_url:
        raise LLMNotConfiguredError(
            "LLM_BASE_URL is not set. Configure it in .env to use AI agents."
        )
    if not settings.llm_model:
        raise LLMNotConfiguredError(
            "LLM_MODEL is not set. Configure it in .env to use AI agents."
        )
    return AsyncOpenAI(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key or "none",
        timeout=float(settings.llm_timeout_seconds),
    )


def _extract_json_text(raw: str) -> str:
    """Extract and clean JSON payload from raw LLM output."""
    # 1. Strip <think>...</think> blocks
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()

    # 2. Extract from code block if present
    code_block = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, flags=re.IGNORECASE)
    if code_block:
        candidate = code_block.group(1).strip()
        try:
            json.loads(candidate)
            return candidate
        except Exception:
            pass

    # 3. Direct parse test
    try:
        json.loads(text)
        return text
    except Exception:
        pass

    # 4. Search for outermost { ... } or [ ... ]
    first_brace = text.find("{")
    first_bracket = text.find("[")

    if first_brace != -1 and (first_bracket == -1 or first_brace < first_bracket):
        last_brace = text.rfind("}")
        if last_brace > first_brace:
            candidate = text[first_brace : last_brace + 1].strip()
            try:
                json.loads(candidate)
                return candidate
            except Exception:
                pass

    if first_bracket != -1:
        last_bracket = text.rfind("]")
        if last_bracket > first_bracket:
            candidate = text[first_bracket : last_bracket + 1].strip()
            try:
                json.loads(candidate)
                return candidate
            except Exception:
                pass

    return text


async def chat(
    messages: list[dict[str, str]],
    temperature: float = 0.3,
    model: str | None = None,
) -> str:
    """
    Call the LLM with the given messages and return the response text.

    Args:
        messages: List of {role, content} dicts (system/user/assistant).
        temperature: Sampling temperature (0.0 = deterministic).
        model: Override model name; defaults to settings.llm_model.

    Returns:
        The assistant's text response.

    Raises:
        LLMNotConfiguredError: If LLM_BASE_URL or LLM_MODEL are not set.
        LLMError: On any API error.
    """
    settings = get_settings()
    client = _get_client()
    effective_model = model or settings.llm_model

    try:
        transport = client.with_options(max_retries=0)
        extra_body = None
        if (
            settings.llm_base_url.rstrip("/") == "https://integrate.api.nvidia.com/v1"
            and effective_model in {"nvidia/nemotron-3.5-lightning-30b-a3b", "qwen/qwen4-35b-a3b"}
        ):
            extra_body = {"chat_template_kwargs": {"enable_thinking": False}}
        for attempt in range(3):
            await _reserve_request()
            try:
                response = await asyncio.wait_for(transport.chat.completions.create(
                    model=effective_model, messages=messages, stream=False, extra_body=extra_body,
                    temperature=temperature), timeout=float(settings.llm_timeout_seconds))
                break
            except (TimeoutError, APITimeoutError) as exc:
                raise LLMTimeoutError(f"Provider timeout ({settings.llm_timeout_seconds}s)") from exc
            except Exception as exc:
                if getattr(exc, "status_code", None) != 429:
                    raise
                delay = _cooldown(exc, 30 if attempt == 2 else 2 ** (attempt+1))
                if attempt == 2 or delay > 15:
                    raise LLMError("Quota or rate limit (429)") from exc
                await asyncio.sleep(delay)
        return response.choices[0].message.content or ""
    except LLMError:
        raise
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        logger.error("LLM call failed: %s HTTP %s", type(exc).__name__, status)
        raise LLMError(f"LLM call failed: {type(exc).__name__} HTTP {status}") from exc
    finally:
        await client.close()


async def chat_json(
    messages: list[dict[str, str]],
    temperature: float = 0.1,
    model: str | None = None,
) -> Any:
    """
    Call the LLM and parse the response as JSON.

    Strips <think> blocks, markdown fences, and extracts JSON objects/arrays.

    Returns:
        Parsed JSON object (dict, list, etc.)

    Raises:
        LLMError: If the response cannot be parsed as JSON.
    """
    last_error = None
    for attempt in range(2):
        request = messages if attempt == 0 else messages + [{
            "role": "user",
            "content": "Your previous response was invalid or incomplete JSON. Return the complete JSON value only. Do not use markdown fences.",
        }]
        raw = await chat(request, temperature=temperature, model=model)
        try:
            return json.loads(_extract_json_text(raw))
        except json.JSONDecodeError as exc:
            last_error = exc
            logger.warning("LLM returned invalid JSON (attempt %s): %s", attempt + 1, exc)
    raise LLMError(f"LLM response is not valid JSON after retry: {last_error}")
