"""Shared async HTTP client with a small in-memory TTL cache.

Every upstream (Open-Meteo, NDBC, NOAA CO-OPS) is free and keyless, but we still
cache aggressively: model runs update every ~6 h, buoys every 30-60 min.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

_client: httpx.AsyncClient | None = None
_cache: dict[str, tuple[float, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}

USER_AGENT = "ocean-forecast-engine/0.1 (+https://github.com)"


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def fetch(url: str, params: dict | None = None, *, ttl: float, as_json: bool) -> Any:
    """GET a URL, returning parsed JSON or text. Results are cached for ``ttl`` seconds."""
    key = url + "?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))
    hit = _cache.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _cache.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
        data = await _get_with_retry(url, params, as_json)
        _cache[key] = (time.time() + ttl, data)
        return data


RETRY_STATUS = {429, 500, 502, 503, 504}


async def _get_with_retry(url: str, params: dict | None, as_json: bool, attempts: int = 3) -> Any:
    """GET with exponential backoff on timeouts, connection errors, 429 and 5xx."""
    # Without this the state's advisory feed answers with a web page.
    headers = {"Accept": "application/json"} if as_json else None
    for i in range(attempts):
        try:
            resp = await client().get(url, params=params, headers=headers)
            if resp.status_code in RETRY_STATUS and i < attempts - 1:
                await asyncio.sleep(float(resp.headers.get("Retry-After", 1.5 * 2 ** i)))
                continue
            resp.raise_for_status()
            return resp.json() if as_json else resp.text
        except (httpx.TimeoutException, httpx.TransportError):
            if i == attempts - 1:
                raise
            await asyncio.sleep(1.5 * 2 ** i)
    raise RuntimeError("unreachable")


def clear_cache() -> None:
    _cache.clear()
