"""Bound a media inference request and retry transient transport failures once."""
import asyncio
import math
import os
import httpx
from openai import APIConnectionError, APIStatusError


class ModelUnavailable(RuntimeError):
    pass


def transient(exc):
    while exc is not None:
        if isinstance(exc, (TimeoutError, httpx.TimeoutException, httpx.NetworkError, APIConnectionError)):
            return True
        if isinstance(exc, (httpx.HTTPStatusError, APIStatusError)):
            return exc.response.status_code in (408, 429, 502, 503, 504)
        exc = exc.__cause__
    return False


async def media_request(operation, timeout_var, default_seconds):
    seconds = float(os.getenv(timeout_var, default_seconds))
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"{timeout_var} must be a positive finite timeout")
    for attempt in range(2):
        try:
            return await asyncio.wait_for(operation(), timeout=seconds)
        except Exception as exc:
            if not transient(exc):
                raise
            if attempt:
                raise ModelUnavailable("Model unavailable after two attempts") from exc
            await asyncio.sleep(0.25)
