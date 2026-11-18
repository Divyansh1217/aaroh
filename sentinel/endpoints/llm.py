"""LLM layer: an OpenAI-compatible client for the OmniRoute model router.

OmniRoute serves a single ``/v1`` endpoint and routes each request to the
upstream model it scores as best for the task, failing over across providers.
This client is deliberately thin: it maps a Sentinel *task* to an OmniRoute
aggregate model id (``auto/best-reasoning``, ``auto/best-fast``, ...), sends
the request, and parses the reply.

If the router has no working upstream it raises :class:`LLMUnavailable`
with the router's own diagnostics, so the caller can fall back to the
rule-based reasoning backend instead of silently producing nothing.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

import requests

from ..core.config import RouterConfig
from ..schemas.contract import validate


class LLMUnavailable(RuntimeError):
    """The router answered but no upstream could serve the request."""

    def __init__(self, message: str, detail: dict | None = None):
        super().__init__(message)
        self.detail = detail or {}


@dataclass
class Completion:
    text: str
    model: str
    provider: str | None
    latency_ms: int
    raw: dict = field(default_factory=dict)


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)
_OBJ_RE = re.compile(r"\{.*\}", re.S)


def extract_json(text: str):
    """Pull the first JSON object/array out of an LLM reply.

    Handles bare JSON, fenced blocks, and JSON embedded in prose. Returns
    ``None`` when nothing parseable is found.
    """
    if not text:
        return None
    candidates = [m.group(1) for m in _FENCE_RE.finditer(text)]
    candidates += [m.group(0) for m in _OBJ_RE.finditer(text)]
    candidates.append(text)
    for cand in candidates:
        try:
            return json.loads(cand.strip())
        except Exception:
            continue
    return None


class OmniRouteClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: int = 120,
        tasks: dict | None = None,
        default_model: str = "auto",
        otpm_budget: int = 900,
        session=None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.tasks = tasks or {}
        self.default_model = default_model
        self.otpm_budget = otpm_budget
        self.session = session or requests.Session()
        self.models_used: list[str] = []
        # (timestamp, output tokens) for the rolling one-minute window.
        self._usage: list[tuple[float, int]] = []

    def _pace(self, max_tokens: int) -> None:
        """Block until this request fits inside the per-minute output budget.

        Free tiers meter output tokens per minute (Groq: 1000). A
        multi-agent loop can blow through that in a few calls, after which
        the provider cools the account and every later call fails. Spreading
        the calls is slower but actually completes.
        """
        if self.otpm_budget <= 0:
            return
        while True:
            now = time.time()
            self._usage = [(t, n) for t, n in self._usage if now - t < 60.0]
            used = sum(n for _, n in self._usage)
            if used + max_tokens <= self.otpm_budget:
                return
            oldest = min(t for t, _ in self._usage)
            time.sleep(min(oldest + 60.0 - now + 0.5, 60.0))

    @classmethod
    def from_config(cls, cfg: RouterConfig, session=None) -> "OmniRouteClient":
        return cls(
            base_url=cfg.base_url,
            api_key=cfg.api_key,
            timeout=cfg.timeout,
            tasks=cfg.tasks,
            default_model=cfg.default_model,
            otpm_budget=cfg.otpm_budget,
            session=session,
        )

    def model_for(self, task: str) -> str:
        return self.tasks.get(task, self.default_model)

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def complete(
        self,
        messages: list[dict],
        *,
        task: str = "reasoning",
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2000,
        json_mode: bool = False,
    ) -> Completion:
        model = model or self.model_for(task)
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            # OmniRoute defaults to SSE when `stream` is absent, which breaks
            # the JSON parse below. Ask for a single JSON completion.
            "stream": False,
        }
        if json_mode:
            # Providers that support it will guarantee a JSON object back.
            payload["response_format"] = {"type": "json_object"}
        self._pace(max_tokens)
        t0 = time.time()
        data = None
        # Groq's free tier caps output tokens per minute (1000 OTPM) and other
        # providers throttle too; honour Retry-After and try again rather than
        # failing the whole research run.
        for attempt in range(4):
            try:
                r = self.session.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                    timeout=self.timeout,
                )
            except requests.RequestException as e:
                raise LLMUnavailable(f"router unreachable at {self.base_url}: {e}") from e
            try:
                data = r.json()
            except Exception:
                raise LLMUnavailable(f"router returned non-JSON (HTTP {r.status_code})")
            if r.status_code == 400 and "response_format" in payload:
                # Some providers reject strict JSON mode outright, or fail to
                # produce an object under it. Either way: drop it and let the
                # schema validator plus corrective retry do the work.
                low = r.text.lower()
                if "json" in low or "response_format" in low:
                    payload.pop("response_format", None)
                    continue
            if r.status_code in (429, 500, 502, 503) and attempt < 3:
                retry_after = r.headers.get("retry-after")
                try:
                    delay = float(retry_after) if retry_after else 2.0
                except ValueError:
                    delay = 2.0
                time.sleep(min(delay + 0.5, 30.0))
                continue
            break
        latency = int((time.time() - t0) * 1000)

        if r.status_code != 200 or "error" in data:
            err = data.get("error", {}) if isinstance(data, dict) else {}
            msg = err.get("message") if isinstance(err, dict) else str(data)
            diag = data.get("diagnostics") if isinstance(data, dict) else None
            detail = {"status": r.status_code, "message": msg}
            if diag:
                detail["diagnostics"] = {
                    k: diag.get(k) for k in ("poolSize", "attempted", "excluded", "attemptOrder")
                }
            raise LLMUnavailable(
                f"router could not serve model '{model}': {msg}", detail
            )

        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise LLMUnavailable("router response had no message content", {"raw": data})

        if model not in self.models_used:
            self.models_used.append(model)

        usage = data.get("usage") or {}
        self._usage.append((time.time(), int(usage.get("completion_tokens") or 0)))
        return Completion(
            text=text,
            model=model,
            provider=(data.get("model") or model),
            latency_ms=latency,
            raw={"usage": usage, "id": data.get("id")},
        )

    def complete_json(
        self,
        messages: list[dict],
        *,
        schema: dict | None = None,
        attempts: int = 3,
        **kw,
    ):
        """Complete and return an object conforming to ``schema``.

        Three things go wrong with a small open model: it wraps the JSON in
        prose, it emits malformed JSON, or it omits a required field. The first
        is handled by ``extract_json``; the other two get a corrective
        follow-up that shows the bad reply and asks for the object again.
        """
        kw.setdefault("temperature", 0.1)
        kw["json_mode"] = True
        last_text = ""
        for attempt in range(attempts):
            c = self.complete(messages, **kw)
            cleaned = validate(extract_json(c.text), schema)
            if cleaned is not None:
                return cleaned
            last_text = c.text
            if attempt < attempts - 1:
                messages = messages + [
                    {"role": "assistant", "content": c.text[:1500]},
                    {
                        "role": "user",
                        "content": "That reply was not valid JSON matching the required "
                        "schema. Reply again with ONLY the JSON object — no prose, no "
                        "markdown fences, every required field present.",
                    },
                ]
                time.sleep(0.4)
        raise LLMUnavailable(
            "model did not return JSON matching the required schema",
            {"text": last_text[:500], "schema": schema},
        )

    def list_models(self) -> list[str]:
        try:
            r = self.session.get(
                f"{self.base_url}/models", headers=self._headers(), timeout=20
            )
        except requests.RequestException:
            return []
        if r.status_code != 200:
            return []
        try:
            return [m.get("id") for m in r.json().get("data", []) if m.get("id")]
        except Exception:
            return []

    def probe(self, *, max_tokens: int = 16) -> dict:
        """One real completion through the router, with diagnostics.

        ``/v1/models`` listing candidates is not health: a router with no
        funded upstream still lists every free candidate and then fails.
        """
        out = {"base_url": self.base_url, "ok": False, "models": 0, "detail": None}
        out["models"] = len(self.list_models())
        try:
            c = self.complete(
                [{"role": "user", "content": "Reply with exactly: ROUTER_OK"}],
                task="reasoning",
                max_tokens=max_tokens,
            )
            out["ok"] = True
            out["reply"] = c.text.strip()[:100]
            out["latency_ms"] = c.latency_ms
            out["provider_model"] = c.provider
        except LLMUnavailable as e:
            out["detail"] = e.detail
            out["error"] = str(e)
        return out
