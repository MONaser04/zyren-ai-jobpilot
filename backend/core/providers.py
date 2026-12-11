"""Universal BYO-Provider Model Router (NVIDIA NIM, OpenAI/Compatible, Google Gemini, Claude, Ollama)."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, Sequence

import httpx

from .config import get_secret, load_providers_config
from .ratelimit import ProviderRateLimiter, parse_retry_after

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


class ProviderAuthError(RuntimeError):
    """HTTP 401/403 authentication failure."""


class ProviderQuotaError(RuntimeError):
    """HTTP 402 quota/billing failure."""


class UpstreamUnavailableError(RuntimeError):
    """All configured providers/models in a role chain failed or are degraded."""


@dataclass(slots=True)
class ModelTarget:
    provider_id: str
    model_id: str
    protocol: str
    family: str
    base_url: str
    api_key_env: str
    rpm_limit: float = 40.0
    max_tokens: int = 4096
    structured_output: bool = True
    json_schema_strict: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class CompletionResult:
    content: str
    parsed: dict[str, Any] | None
    provider_used: str
    model_used: str
    family_used: str
    primary_model: str
    fallback_used: bool
    same_family_degraded: bool
    usage: dict[str, Any] = field(default_factory=dict)
    attempts: list[dict[str, Any]] = field(default_factory=list)


def extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """Robustly extract a JSON object from raw LLM output (handles markdown fences & prose wrappers)."""
    text = (raw_text or "").strip()
    if not text:
        return None
    try:
        loaded = json.loads(text)
        if isinstance(loaded, dict):
            return loaded
    except json.JSONDecodeError:
        pass

    m = _FENCE_RE.search(text)
    if m:
        try:
            loaded = json.loads(m.group(1).strip())
            if isinstance(loaded, dict):
                return loaded
        except json.JSONDecodeError:
            pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            loaded = json.loads(text[start : end + 1])
            if isinstance(loaded, dict):
                return loaded
        except json.JSONDecodeError:
            pass
    return None


class UniversalModelRouter:
    """Provider-agnostic router supporting any user-configured LLM, Embedder, Reranker & Decision model."""

    def __init__(
        self,
        providers_cfg: dict[str, Any] | None = None,
        *,
        limiter: ProviderRateLimiter | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout_seconds: float = 90.0,
    ) -> None:
        self.cfg = providers_cfg if providers_cfg is not None else load_providers_config()
        self.limiter = limiter or ProviderRateLimiter()
        self.transport = transport
        self.timeout_seconds = timeout_seconds
        self._degraded_until: dict[str, float] = {}

    def reload(self, providers_cfg: dict[str, Any] | None = None) -> None:
        self.cfg = providers_cfg if providers_cfg is not None else load_providers_config()

    def is_role_enabled(self, role: str) -> bool:
        route = (self.cfg.get("routing") or {}).get(role) or {}
        return bool(route.get("enabled", True))

    def _resolve_target(self, provider_id: str, model_id: str) -> ModelTarget:
        providers = self.cfg.get("providers") or {}
        p = providers.get(provider_id) or {}
        protocol = str(p.get("protocol") or "openai_compatible")
        base_url = str(p.get("base_url") or "").rstrip("/")
        api_key_env = str(p.get("api_key_env") or "")
        rpm_limit = float(p.get("rpm_limit") or 40.0)
        models = p.get("models") or []
        m_meta = next((m for m in models if str(m.get("id")) == model_id), {})
        family = str(
            m_meta.get("family")
            or (model_id.split("/", 1)[0] if "/" in model_id else provider_id)
        ).lower()
        return ModelTarget(
            provider_id=provider_id,
            model_id=model_id,
            protocol=protocol,
            family=family,
            base_url=base_url,
            api_key_env=api_key_env,
            rpm_limit=rpm_limit,
            max_tokens=int(m_meta.get("max_tokens") or 4096),
            structured_output=bool(m_meta.get("structured_output", protocol in ("openai_compatible", "google_gemini"))),
            json_schema_strict=bool(m_meta.get("json_schema_strict", False)),
            extra={**p, **m_meta},
        )

    def resolve_role_chain(self, role: str) -> list[ModelTarget]:
        route = (self.cfg.get("routing") or {}).get(role) or {}
        entries: list[dict[str, Any]] = []
        if isinstance(route.get("primary"), dict) and route["primary"].get("provider"):
            entries.append(route["primary"])
        for fb in route.get("fallbacks") or []:
            if isinstance(fb, dict) and fb.get("provider"):
                entries.append(fb)
        targets: list[ModelTarget] = []
        for e in entries:
            pid = str(e.get("provider") or "").strip()
            mid = str(e.get("model") or "").strip()
            if pid and mid:
                targets.append(self._resolve_target(pid, mid))
        return targets

    def critic_family(self) -> str:
        chain = self.resolve_role_chain("critic")
        return chain[0].family if chain else ""

    def _resolve_api_key(self, target: ModelTarget) -> str:
        if not target.api_key_env:
            return ""
        key = get_secret(target.api_key_env)
        if not key:
            raise ProviderAuthError(f"Missing API key env var {target.api_key_env!r} for provider {target.provider_id!r}")
        return key

    def _call_openai_chat(
        self,
        client: httpx.Client,
        target: ModelTarget,
        messages: Sequence[dict[str, str]],
        *,
        schema: dict[str, Any] | None,
        schema_name: str,
        temperature: float,
    ) -> tuple[str, dict[str, Any]]:
        api_key = self._resolve_api_key(target)
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        url = f"{target.base_url}/chat/completions"

        modes = ["json_schema", "json_object", "plain"] if (schema and target.json_schema_strict) else (
            ["json_object", "plain"] if (schema and target.structured_output) else ["plain"]
        )
        last_err = ""
        for mode in modes:
            payload: dict[str, Any] = {
                "model": target.model_id,
                "messages": [dict(m) for m in messages],
                "max_tokens": target.max_tokens,
                "temperature": temperature,
            }
            if mode == "json_schema" and schema:
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": schema_name, "strict": True, "schema": schema},
                }
            elif mode == "json_object":
                payload["response_format"] = {"type": "json_object"}

            resp = client.post(url, headers=headers, json=payload)
            if resp.status_code in (401, 403):
                raise ProviderAuthError(f"{target.provider_id} HTTP {resp.status_code}")
            if resp.status_code == 402:
                raise ProviderQuotaError(f"{target.provider_id} HTTP 402 quota exhausted")
            if resp.status_code in (400, 422) and mode != "plain":
                last_err = resp.text[:250]
                continue
            if resp.status_code != 200:
                raise httpx.HTTPStatusError(
                    f"{target.provider_id} HTTP {resp.status_code}: {resp.text[:250]}",
                    request=resp.request,
                    response=resp,
                )
            data = resp.json()
            choice = (data.get("choices") or [{}])[0]
            content = str((choice.get("message") or {}).get("content") or "")
            return content, dict(data.get("usage") or {})
        raise RuntimeError(f"{target.model_id} rejected all response formats: {last_err}")

    def _call_google_gemini_chat(
        self,
        client: httpx.Client,
        target: ModelTarget,
        messages: Sequence[dict[str, str]],
        *,
        expect_json: bool,
        temperature: float,
    ) -> tuple[str, dict[str, Any]]:
        api_key = self._resolve_api_key(target)
        url = f"{target.base_url}/models/{target.model_id}:generateContent"
        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        contents = [
            {
                "role": "model" if m.get("role") == "assistant" else "user",
                "parts": [{"text": m.get("content", "")}],
            }
            for m in messages
            if m.get("role") != "system"
        ]
        body: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": target.max_tokens,
            },
        }
        if expect_json:
            body["generationConfig"]["responseMimeType"] = "application/json"
        if system_parts:
            body["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}

        resp = client.post(url, headers={"x-goog-api-key": api_key, "Content-Type": "application/json"}, json=body)
        if resp.status_code in (401, 403):
            raise ProviderAuthError(f"Google Gemini HTTP {resp.status_code}")
        if resp.status_code == 402:
            raise ProviderQuotaError("Google Gemini HTTP 402")
        if resp.status_code != 200:
            raise httpx.HTTPStatusError(f"Gemini HTTP {resp.status_code}: {resp.text[:250]}", request=resp.request, response=resp)
        data = resp.json()
        cand = (data.get("candidates") or [{}])[0]
        parts = ((cand.get("content") or {}).get("parts") or [])
        text = "".join(str(p.get("text") or "") for p in parts)
        return text, dict(data.get("usageMetadata") or {})

    def _call_anthropic_chat(
        self,
        client: httpx.Client,
        target: ModelTarget,
        messages: Sequence[dict[str, str]],
        *,
        temperature: float,
    ) -> tuple[str, dict[str, Any]]:
        api_key = self._resolve_api_key(target)
        url = f"{target.base_url}/messages"
        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        conv = [
            {"role": "assistant" if m.get("role") == "assistant" else "user", "content": m.get("content", "")}
            for m in messages
            if m.get("role") != "system"
        ]
        body: dict[str, Any] = {
            "model": target.model_id,
            "max_tokens": target.max_tokens,
            "temperature": temperature,
            "messages": conv,
        }
        if system_parts:
            body["system"] = "\n\n".join(system_parts)

        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        resp = client.post(url, headers=headers, json=body)
        if resp.status_code in (401, 403):
            raise ProviderAuthError(f"Anthropic HTTP {resp.status_code}")
        if resp.status_code == 402:
            raise ProviderQuotaError("Anthropic HTTP 402")
        if resp.status_code != 200:
            raise httpx.HTTPStatusError(f"Anthropic HTTP {resp.status_code}: {resp.text[:250]}", request=resp.request, response=resp)
        data = resp.json()
        blocks = data.get("content") or []
        text = "".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text")
        return text, dict(data.get("usage") or {})

    def complete_json(
        self,
        conn: sqlite3.Connection | None,
        role: str,
        messages: Sequence[dict[str, str]],
        *,
        schema: dict[str, Any] | None = None,
        schema_name: str = "structured_output",
        temperature: float = 0.0,
        allow_fallback: bool = True,
    ) -> CompletionResult:
        """Execute a structured JSON chat completion across the configured role chain."""
        chain = self.resolve_role_chain(role)
        if not chain:
            raise UpstreamUnavailableError(f"No models configured for role {role!r}")
        if not allow_fallback:
            chain = chain[:1]

        primary_model = chain[0].model_id
        critic_fam = self.critic_family()
        attempts: list[dict[str, Any]] = []
        now = time.monotonic()

        ordered = [t for t in chain if self._degraded_until.get(f"{t.provider_id}:{t.model_id}", 0.0) <= now]
        if not ordered:
            ordered = list(chain)

        with httpx.Client(timeout=httpx.Timeout(self.timeout_seconds), transport=self.transport) as client:
            for idx, target in enumerate(ordered):
                tkey = f"{target.provider_id}:{target.model_id}"
                try:
                    self.limiter.acquire(conn, target.provider_id, target.rpm_limit)
                    if target.protocol == "google_gemini":
                        content, usage = self._call_google_gemini_chat(
                            client, target, messages, expect_json=True, temperature=temperature
                        )
                    elif target.protocol == "anthropic":
                        content, usage = self._call_anthropic_chat(
                            client, target, messages, temperature=temperature
                        )
                    else:
                        content, usage = self._call_openai_chat(
                            client, target, messages, schema=schema, schema_name=schema_name, temperature=temperature
                        )
                    self.limiter.record_usage(conn, llm_calls=1)
                    parsed = extract_json_object(content)
                    if parsed is None and schema is not None:
                        # Single same-model JSON repair pass
                        repair_msgs = [
                            *messages,
                            {"role": "assistant", "content": content},
                            {"role": "user", "content": "Return ONLY a single strictly valid JSON object with no extra text."},
                        ]
                        self.limiter.acquire(conn, target.provider_id, target.rpm_limit)
                        if target.protocol == "google_gemini":
                            content, usage = self._call_google_gemini_chat(
                                client, target, repair_msgs, expect_json=True, temperature=0.0
                            )
                        elif target.protocol == "anthropic":
                            content, usage = self._call_anthropic_chat(
                                client, target, repair_msgs, temperature=0.0
                            )
                        else:
                            content, usage = self._call_openai_chat(
                                client, target, repair_msgs, schema=schema, schema_name=schema_name, temperature=0.0
                            )
                        self.limiter.record_usage(conn, llm_calls=1)
                        parsed = extract_json_object(content)

                    self._degraded_until.pop(tkey, None)
                    attempts.append({"provider": target.provider_id, "model": target.model_id, "status": "ok"})
                    same_fam = bool(role in ("drafter", "analyzer") and critic_fam and target.family == critic_fam)
                    return CompletionResult(
                        content=content,
                        parsed=parsed,
                        provider_used=target.provider_id,
                        model_used=target.model_id,
                        family_used=target.family,
                        primary_model=primary_model,
                        fallback_used=(idx > 0 or target.model_id != primary_model),
                        same_family_degraded=same_fam,
                        usage=usage,
                        attempts=attempts,
                    )
                except ProviderQuotaError:
                    attempts.append({"provider": target.provider_id, "model": target.model_id, "status": "quota"})
                    raise
                except ProviderAuthError as exc:
                    attempts.append({"provider": target.provider_id, "model": target.model_id, "status": f"auth:{exc}"})
                    if idx == len(ordered) - 1:
                        raise
                    continue
                except Exception as exc:
                    self._degraded_until[tkey] = time.monotonic() + 45.0
                    attempts.append({"provider": target.provider_id, "model": target.model_id, "status": f"err:{exc}"})
                    logger.warning("Role %s target %s failed: %s", role, tkey, exc)
                    continue

        raise UpstreamUnavailableError(f"All models failed for role {role!r}: {attempts}")

    def embed_texts(
        self,
        conn: sqlite3.Connection | None,
        texts: Sequence[str],
        *,
        input_type: str = "passage",
    ) -> list[list[float]]:
        """Generate dense embeddings via configured embed provider (NVIDIA NIM / OpenAI / Gemini / Ollama)."""
        if not texts or not self.is_role_enabled("embed"):
            return []
        chain = self.resolve_role_chain("embed")
        if not chain:
            return []
        target = chain[0]
        api_key = self._resolve_api_key(target)
        vectors: list[list[float]] = []

        with httpx.Client(timeout=httpx.Timeout(90.0), transport=self.transport) as client:
            if target.protocol == "google_gemini":
                url = f"{target.base_url}/models/{target.model_id}:batchEmbedContents"
                for start in range(0, len(texts), 32):
                    batch = texts[start : start + 32]
                    self.limiter.acquire(conn, target.provider_id, target.rpm_limit)
                    reqs = [
                        {
                            "model": f"models/{target.model_id}",
                            "content": {"parts": [{"text": t}]},
                        }
                        for t in batch
                    ]
                    resp = client.post(
                        url,
                        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                        json={"requests": reqs},
                    )
                    self.limiter.record_usage(conn, retrieval_calls=1)
                    resp.raise_for_status()
                    for emb in resp.json().get("embeddings") or []:
                        vectors.append([float(x) for x in emb.get("values") or []])
                return vectors

            # OpenAI-compatible & NVIDIA NIM
            url = f"{target.base_url}/embeddings"
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            for start in range(0, len(texts), 32):
                batch = list(texts[start : start + 32])
                self.limiter.acquire(conn, target.provider_id, target.rpm_limit)
                payload: dict[str, Any] = {"model": target.model_id, "input": batch}
                if target.provider_id == "nvidia_nim":
                    payload["input_type"] = input_type
                    payload["encoding_format"] = "float"
                    payload["truncate"] = "NONE"
                resp = client.post(url, headers=headers, json=payload)
                self.limiter.record_usage(conn, retrieval_calls=1)
                if resp.status_code == 413 and len(batch) > 1:
                    # Halve cleanly on payload too large
                    mid = len(batch) // 2
                    vectors.extend(self.embed_texts(conn, batch[:mid], input_type=input_type))
                    vectors.extend(self.embed_texts(conn, batch[mid:], input_type=input_type))
                    continue
                resp.raise_for_status()
                items = sorted(resp.json().get("data") or [], key=lambda d: int(d.get("index", 0)))
                vectors.extend([[float(x) for x in it["embedding"]] for it in items])
        return vectors

    def rerank_passages(
        self,
        conn: sqlite3.Connection | None,
        query_text: str,
        passages: Sequence[str],
    ) -> list[float]:
        """Score passages against query via configured reranker (NVIDIA NIM or compatible endpoint)."""
        if not passages or not self.is_role_enabled("rerank"):
            return []
        chain = self.resolve_role_chain("rerank")
        if not chain:
            return []
        target = chain[0]
        api_key = self._resolve_api_key(target)
        rerank_url = str(target.extra.get("rerank_url") or f"{target.base_url}/rerank")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        logits: list[float] = []
        with httpx.Client(timeout=httpx.Timeout(120.0), transport=self.transport) as client:
            for start in range(0, len(passages), 100):
                batch = passages[start : start + 100]
                self.limiter.acquire(conn, target.provider_id, target.rpm_limit)
                if "ai.api.nvidia.com" in rerank_url:
                    payload = {
                        "model": target.model_id,
                        "query": {"text": query_text},
                        "passages": [{"text": p} for p in batch],
                        "truncate": "NONE",
                    }
                else:
                    payload = {
                        "model": target.model_id,
                        "query": query_text,
                        "documents": list(batch),
                    }
                resp = client.post(rerank_url, headers=headers, json=payload)
                self.limiter.record_usage(conn, retrieval_calls=1)
                resp.raise_for_status()
                data = resp.json()
                rankings = data.get("rankings") or data.get("results") or []
                rankings = sorted(rankings, key=lambda r: int(r.get("index", 0)))
                for r in rankings:
                    val = r.get("logit") if "logit" in r else r.get("relevance_score", 0.0)
                    logits.append(float(val))
        return logits

    def call_google_decision(
        self,
        conn: sqlite3.Connection | None,
        input_text: str,
        questions: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        """Call Google gemini-decision-1 structured decision endpoint."""
        chain = self.resolve_role_chain("decision_gate")
        if not chain:
            raise UpstreamUnavailableError("No decision_gate model configured")
        target = chain[0]
        api_key = self._resolve_api_key(target)
        endpoint = str(
            target.extra.get("decisions_url")
            or "https://generativelanguage.googleapis.com/v1beta/decisions"
        )
        self.limiter.acquire(conn, target.provider_id, target.rpm_limit)
        with httpx.Client(timeout=httpx.Timeout(30.0), transport=self.transport) as client:
            resp = client.post(
                endpoint,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json={"model": target.model_id, "input": input_text, "questions": questions},
            )
        self.limiter.record_usage(conn, decision_calls=1)
        if resp.status_code in (401, 403):
            raise ProviderAuthError(f"Google Decisions HTTP {resp.status_code}")
        if resp.status_code == 402:
            raise ProviderQuotaError("Google Decisions HTTP 402")
        resp.raise_for_status()
        return dict(resp.json())

    def test_provider(self, provider_id: str, model_id: str | None = None) -> dict[str, Any]:
        """Verify live reachability & credentials for a user-configured provider."""
        p = (self.cfg.get("providers") or {}).get(provider_id)
        if not p:
            return {"ok": False, "error": f"Unknown provider {provider_id!r}"}
        models = p.get("models") or []
        chat_models = [
            m for m in models
            if isinstance(m, dict) and any(r in (m.get("roles") or []) for r in ("onboarding", "analyzer", "drafter", "critic"))
        ]
        default_m = (chat_models[0]["id"] if chat_models else (models[0]["id"] if models else ""))
        chosen = model_id or default_m
        if not chosen:
            return {"ok": False, "error": "No model specified for provider test"}
        target = self._resolve_target(provider_id, chosen)
        t0 = time.monotonic()
        try:
            res = self.complete_json(
                None,
                "analyzer",
                [{"role": "user", "content": 'Reply with JSON: {"status": "ok"}'}],
                schema=None,
                temperature=0.0,
                allow_fallback=False,
            ) if False else None
            # Direct targeted ping
            with httpx.Client(timeout=httpx.Timeout(20.0), transport=self.transport) as client:
                msgs = [{"role": "user", "content": 'Reply with JSON: {"ok": true}'}]
                if target.protocol == "google_gemini":
                    txt, _ = self._call_google_gemini_chat(client, target, msgs, expect_json=True, temperature=0.0)
                elif target.protocol == "anthropic":
                    txt, _ = self._call_anthropic_chat(client, target, msgs, temperature=0.0)
                else:
                    txt, _ = self._call_openai_chat(client, target, msgs, schema=None, schema_name="ping", temperature=0.0)
            return {
                "ok": True,
                "provider": provider_id,
                "model": chosen,
                "latency_ms": round((time.monotonic() - t0) * 1000.0, 1),
                "preview": txt[:120],
            }
        except Exception as exc:
            return {
                "ok": False,
                "provider": provider_id,
                "model": chosen,
                "latency_ms": round((time.monotonic() - t0) * 1000.0, 1),
                "error": f"{type(exc).__name__}: {exc}",
            }
