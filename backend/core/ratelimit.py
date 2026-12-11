"""Async per-host ATS politeness limiter & SQLite-backed provider rate limiter."""

from __future__ import annotations

import asyncio
import email.utils
import random
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Final
from urllib.parse import urlsplit

import httpx

ATS_RETRYABLE_STATUS: Final[frozenset[int]] = frozenset({408, 429, 500, 502, 503, 504})
DEFAULT_BLOCKED_HOSTS: Final[tuple[str, ...]] = ("linkedin.com", "indeed.com")
DEFAULT_HOST_MIN_DELAYS: Final[dict[str, float]] = {
    "service.bund.de": 5.0,
    "rest.arbeitsagentur.de": 0.35,
    "workingstudentjobs.de": 1.0,
    "4dayweek.io": 1.0,
}


class BlockedHostError(ValueError):
    """Raised when attempting to fetch a blocked domain."""


class ResponseTooLargeError(ValueError):
    """Raised when an HTTP payload exceeds its configured byte limit."""


@dataclass(frozen=True, slots=True)
class FetchResult:
    url: str
    status_code: int
    headers: dict[str, str]
    content: bytes

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")


def parse_retry_after(header_value: str | None, max_wait_s: float = 30.0) -> float | None:
    if not header_value:
        return None
    raw = header_value.strip()
    try:
        return min(max_wait_s, max(0.0, float(raw)))
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        return min(max_wait_s, max(0.0, delta))
    except (TypeError, ValueError):
        return None


class ProviderRateLimiter:
    """Cross-process SQLite-backed rate limiter keyed by provider_id."""

    def acquire(self, conn: sqlite3.Connection | None, provider_id: str, rpm_limit: float = 40.0) -> None:
        if conn is None or rpm_limit <= 0:
            return
        interval = 60.0 / max(1.0, float(rpm_limit))
        jitter = random.uniform(0.05, min(0.25, interval * 0.15))
        if conn.in_transaction:
            time.sleep(interval * 0.25)
            return

        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "INSERT OR IGNORE INTO api_rate_state (provider_id, next_allowed_at) VALUES (?, 0.0)",
                (provider_id,),
            )
            row = conn.execute(
                "SELECT next_allowed_at FROM api_rate_state WHERE provider_id = ?",
                (provider_id,),
            ).fetchone()
            now = time.time()
            next_allowed = float(row[0]) if row else 0.0
            ready = max(now, next_allowed)
            conn.execute(
                "UPDATE api_rate_state SET next_allowed_at = ? WHERE provider_id = ?",
                (ready + interval + jitter, provider_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

        remaining = ready - time.time()
        if remaining > 0:
            time.sleep(remaining)

    @staticmethod
    def record_usage(
        conn: sqlite3.Connection | None,
        *,
        llm_calls: int = 0,
        retrieval_calls: int = 0,
        decision_calls: int = 0,
        ai_passes: int = 0,
        drafts_created: int = 0,
        spend_usd: float = 0.0,
    ) -> None:
        if conn is None:
            return
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with conn:
            conn.execute(
                """
                INSERT INTO daily_spend (
                    utc_date, spend_usd, llm_calls, retrieval_calls, decision_calls, ai_passes, drafts_created
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(utc_date) DO UPDATE SET
                    spend_usd = spend_usd + excluded.spend_usd,
                    llm_calls = llm_calls + excluded.llm_calls,
                    retrieval_calls = retrieval_calls + excluded.retrieval_calls,
                    decision_calls = decision_calls + excluded.decision_calls,
                    ai_passes = ai_passes + excluded.ai_passes,
                    drafts_created = drafts_created + excluded.drafts_created
                """,
                (today, float(spend_usd), llm_calls, retrieval_calls, decision_calls, ai_passes, drafts_created),
            )


class AsyncAtsLimiter:
    """High-throughput polite async HTTP client with per-host semaphores & spacing."""

    def __init__(
        self,
        *,
        max_concurrent_per_host: int = 2,
        global_concurrency: int = 12,
        min_delay_s: float = 0.25,
        max_delay_s: float = 0.55,
        timeout_s: float = 15.0,
        max_retries: int = 2,
        default_max_bytes: int = 16 * 1024 * 1024,
        blocked_hosts: tuple[str, ...] | list[str] = DEFAULT_BLOCKED_HOSTS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.max_concurrent_per_host = max(1, max_concurrent_per_host)
        self.global_sem = asyncio.Semaphore(max(1, global_concurrency))
        self.min_delay_s = min_delay_s
        self.max_delay_s = max_delay_s
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.default_max_bytes = default_max_bytes
        self.blocked_hosts = tuple(h.lower().lstrip(".") for h in blocked_hosts if h)
        self._host_sems: dict[str, asyncio.Semaphore] = {}
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._next_allowed: dict[str, float] = {}
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_s),
            follow_redirects=True,
            headers={
                "User-Agent": "ZYREN-AI-JobPilot/2.0 (+https://github.com/MONaser04/zyren-ai-jobpilot)",
                "Accept": "application/json, application/xml, text/xml, text/html;q=0.9, */*;q=0.8",
            },
            transport=transport,
        )

    async def __aenter__(self) -> AsyncAtsLimiter:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.aclose()

    def is_blocked_host(self, url: str) -> bool:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
        if not host:
            return False
        return any(host == b or host.endswith(f".{b}") for b in self.blocked_hosts)

    def assert_allowed(self, url: str) -> str:
        parts = urlsplit(url)
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            raise ValueError(f"Invalid HTTP(S) URL: {url!r}")
        host = parts.hostname.lower().rstrip(".")
        if self.is_blocked_host(url):
            raise BlockedHostError(f"Host {host!r} is blocked by policy")
        return host

    async def _wait_slot(self, host: str) -> None:
        lock = self._host_locks.setdefault(host, asyncio.Lock())
        min_d = max(self.min_delay_s, DEFAULT_HOST_MIN_DELAYS.get(host, 0.0))
        max_d = max(self.max_delay_s, min_d)
        async with lock:
            now = time.monotonic()
            ready = max(now, self._next_allowed.get(host, 0.0))
            self._next_allowed[host] = ready + random.uniform(min_d, max_d)
        wait_s = ready - time.monotonic()
        if wait_s > 0:
            await asyncio.sleep(wait_s)

    async def get(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        max_bytes: int | None = None,
    ) -> FetchResult:
        host = self.assert_allowed(url)
        host_sem = self._host_sems.setdefault(host, asyncio.Semaphore(self.max_concurrent_per_host))
        byte_cap = max_bytes or self.default_max_bytes

        for attempt in range(self.max_retries + 1):
            retry_delay: float | None = None
            async with self.global_sem, host_sem:
                await self._wait_slot(host)
                try:
                    async with self._client.stream("GET", url, headers=headers, params=params) as resp:
                        final_url = str(resp.url)
                        if self.is_blocked_host(final_url):
                            raise BlockedHostError(f"Redirect target {final_url!r} is blocked")
                        if resp.status_code in ATS_RETRYABLE_STATUS and attempt < self.max_retries:
                            ra = parse_retry_after(resp.headers.get("retry-after"), max_wait_s=15.0)
                            retry_delay = ra if ra is not None else (0.6 * (2**attempt) + random.uniform(0.05, 0.25))
                        else:
                            chunks: list[bytes] = []
                            total = 0
                            async for chunk in resp.aiter_bytes():
                                total += len(chunk)
                                if total > byte_cap:
                                    raise ResponseTooLargeError(f"Response exceeded {byte_cap} bytes")
                                chunks.append(chunk)
                            return FetchResult(
                                url=final_url,
                                status_code=resp.status_code,
                                headers=dict(resp.headers),
                                content=b"".join(chunks),
                            )
                except (httpx.TimeoutException, httpx.TransportError):
                    if attempt >= self.max_retries:
                        raise
                    retry_delay = 0.6 * (2**attempt) + random.uniform(0.05, 0.25)

            if retry_delay and retry_delay > 0:
                await asyncio.sleep(retry_delay)

        raise RuntimeError("Unreachable retry loop exit")
