"""LLM client for calling the configured model endpoint (OpenAI-compatible API)."""

from __future__ import annotations

import json
import logging
import asyncio
import os
import time
import threading
from contextlib import asynccontextmanager
from email.utils import parsedate_to_datetime

_gate = threading.Lock()
_next_call = 0.0
_blocked_until = 0.0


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


_active = 0
_breakers = {}
_recent = {}


def model_health(endpoint, model):
    key = endpoint, model
    with _gate:
        _, until = _breakers.get(key, (0, 0))
        return dict(_recent.get(key, {}), cooldown_seconds=max(0, round(until-time.monotonic())),
                    active_requests=_active)


class CircuitOpen(LLMTimeoutError):
    """Fail fast while a model recovers."""


@asynccontextmanager
async def _slot(key):
    global _active, _next_call
    limit = max(1, int(os.getenv("LLM_MAX_CONCURRENT_REQUESTS", "2")))
    threshold = max(1, int(os.getenv("LLM_CIRCUIT_BREAKER_THRESHOLD", "3")))
    cooldown = max(1, float(os.getenv("LLM_CIRCUIT_BREAKER_COOLDOWN", "120")))
    queued = time.monotonic()
    interval = 60 / max(1, float(os.getenv("LLM_RPM", "30")))
    # Analysis workers and HTTP handlers may run on different event loops.
    while True:
        with _gate:
            now = time.monotonic()
            failures, until = _breakers.get(key, (0, 0))
            if now < until:
                raise CircuitOpen("Model temporarily unavailable after timeouts")
            if now < _blocked_until:
                raise LLMError("Provider cooldown (429)")
            if _active < limit and now >= _next_call:
                _active += 1
                _next_call = now + interval
                break
        await asyncio.sleep(0.1)
    outcome = "error"
    try:
        yield
        outcome = "success"
    except LLMTimeoutError:
        outcome = "timeout"
        raise
    finally:
        with _gate:
            _active -= 1
            _recent[key] = dict(outcome=outcome, latency_ms=round((time.monotonic()-now)*1000),
                                queue_ms=round((now-queued)*1000))
            failures, until = _breakers.get(key, (0, 0))
            if outcome == "success":
                _breakers.pop(key, None)
            elif outcome == "timeout":
                failures += 1
                until = time.monotonic() + cooldown if failures >= threshold else 0
                _breakers[key] = (failures, until)
        logger.info("LLM model=%s outcome=%s queue_ms=%d latency_ms=%d", key[1], outcome,
                    (now-queued)*1000, (time.monotonic()-now)*1000)


def _get_client(settings) -> AsyncOpenAI:
    """Create an AsyncOpenAI client from current settings."""
    if not settings.llm_base_url:
        raise LLMNotConfiguredError(
            "LLM_BASE_URL is not set. Configure it in .env to use AI agents."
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
    primary = (model or settings.llm_model).strip()
    if not primary:
        raise LLMNotConfiguredError("No model configured for this request.")
    if model and model == os.getenv("VISION_MODEL") and os.getenv("VISION_BASE_URL"):
        from dataclasses import replace
        settings = replace(settings, llm_base_url=os.environ["VISION_BASE_URL"],
                           llm_api_key=os.getenv("VISION_API_KEY", "none"))
    fallback = os.getenv("LLM_FALLBACK_MODEL", "").strip()
    try:
        return await _request(settings, primary, messages, temperature)
    except LLMTimeoutError:
        # Explicit overrides include vision models and cannot use a text fallback.
        if model or not fallback or fallback == primary:
            raise
        logger.warning("Switching from %s to %s after timeout", primary, fallback)
        return await _request(settings, fallback, messages, temperature)


async def _request(settings, effective_model, messages, temperature):
    with _gate:
        if _breakers.get((settings.llm_base_url, effective_model), (0, 0))[1] > time.monotonic():
            raise CircuitOpen("Model temporarily unavailable after timeouts")
    client = _get_client(settings)
    try:
        transport = client.with_options(max_retries=0)
        extra_body = None
        if (
            settings.llm_base_url.rstrip("/") == "https://integrate.api.nvidia.com/v1"
            and effective_model in {"nvidia/nemotron-3.5-lightning-30b-a3b", "qwen/qwen4-35b-a3b"}
        ):
            extra_body = {"chat_template_kwargs": {"enable_thinking": False}}
        retries = max(0, int(os.getenv("LLM_MAX_RETRIES", "1")))
        for attempt in range(retries + 1):
            try:
                async with _slot((settings.llm_base_url, effective_model)):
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
                delay = _cooldown(exc, 30 if attempt == retries else 2 ** (attempt+1))
                if attempt == retries or delay > 15:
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


def retry_enabled():
    return int(os.getenv("LLM_MAX_RETRIES", "1")) > 0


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
    for attempt in range(1 + int(retry_enabled())):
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
