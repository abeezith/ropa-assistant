"""AI provider layer: Claude, OpenAI, Gemini, Sarvam, Ollama (local) and any OpenAI-compatible endpoint.

Reliability: timeout on every call, retries only on retryable errors (408/409/425/429/5xx/529 and
network errors) with exponential backoff + jitter honouring Retry-After, then falls back to the next
configured provider. Fallback never moves data to a provider outside India unless the user allowed it.
Keys are passed in by the caller (read from Windows Credential Manager) and never logged.
"""
from __future__ import annotations

import email.utils
import json
import logging
import random
import re
import time
from dataclasses import dataclass, field

log = logging.getLogger("ropa.llm")

PROVIDERS = {
    "anthropic": {"label": "Claude (Anthropic)", "base_url": "https://api.anthropic.com/v1", "model": "claude-sonnet-5-5",
                  "residency": "outside_india", "needs_key": True, "json_mode": False},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "model": "gpt-5.6-terra",
               "residency": "outside_india", "needs_key": True, "json_mode": True},
    "gemini": {"label": "Google Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "model": "gemini-3.8-flash", "residency": "outside_india", "needs_key": True, "json_mode": True},
    "sarvam": {"label": "Sarvam AI (India)", "base_url": "https://api.sarvam.ai/v1", "model": "sarvam-105b",
               "residency": "india", "needs_key": True, "json_mode": False},
    "ollama": {"label": "Ollama (local, offline)", "base_url": "http://localhost:11434", "model": "",
               "residency": "local", "needs_key": False, "json_mode": True},
    "custom": {"label": "Custom OpenAI-compatible", "base_url": "", "model": "",
               "residency": "declared", "needs_key": True, "json_mode": False},
    "none": {"label": "No AI (rules only)", "base_url": "", "model": "", "residency": "local", "needs_key": False},
}

RETRYABLE = {408, 409, 425, 429, 500, 502, 503, 504, 529}


class LLMError(Exception):
    def __init__(self, msg, status=None, retryable=False, provider=""):
        super().__init__(msg)
        self.status, self.retryable, self.provider = status, retryable, provider


@dataclass
class ProviderConfig:
    provider: str
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    timeout: float = 180.0
    residency: str = ""          # for custom: "india" | "outside_india" | "local"
    json_mode: bool | None = None
    num_ctx: int = 16384         # ollama context window

    def resolved(self):
        p = PROVIDERS.get(self.provider, PROVIDERS["custom"])
        base = (self.base_url or p.get("base_url", "")).rstrip("/")
        model = self.model or p.get("model", "")
        res = self.residency or p.get("residency", "outside_india")
        if res == "declared":
            res = "outside_india"
        jm = p.get("json_mode", False) if self.json_mode is None else self.json_mode
        return base, model, res, jm

    @property
    def label(self):
        base, model, res, _ = self.resolved()
        return f"{PROVIDERS.get(self.provider, {}).get('label', self.provider)} · {model or 'default'}"


def _sleep(s):
    time.sleep(s)


class Transport:
    """Thin wrapper so tests can inject failures."""

    def post(self, url, headers, payload, timeout):
        import requests
        r = requests.post(url, headers=headers, json=payload, timeout=timeout)
        return r.status_code, dict(r.headers), r.text

    def get(self, url, headers, timeout):
        import requests
        r = requests.get(url, headers=headers, timeout=timeout)
        return r.status_code, dict(r.headers), r.text


def _retry_after(headers):
    v = None
    for k, val in headers.items():
        if k.lower() == "retry-after":
            v = val
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        try:
            dt = email.utils.parsedate_to_datetime(v)
            return max(0.0, dt.timestamp() - time.time())
        except Exception:
            return None


def strip_reasoning(text: str) -> str:
    return re.sub(r"(?is)<think>.*?</think>", "", text or "").strip()


def parse_json(text: str):
    t = strip_reasoning(text)
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t.strip(), flags=re.I | re.M)
    try:
        return json.loads(t)
    except Exception:
        pass
    a, b = t.find("{"), t.rfind("}")
    if a >= 0 and b > a:
        frag = t[a:b + 1]
        for attempt in (frag, re.sub(r",\s*([}\]])", r"\1", frag)):
            try:
                return json.loads(attempt)
            except Exception:
                continue
    raise ValueError("Model did not return valid JSON")


class Client:
    def __init__(self, cfg: ProviderConfig, transport: Transport | None = None, max_attempts: int = 3,
                 base_delay: float = 2.0, max_delay: float = 30.0):
        self.cfg = cfg
        self.t = transport or Transport()
        self.max_attempts, self.base_delay, self.max_delay = max_attempts, base_delay, max_delay

    # ---- request builders
    def _request(self, system, user, max_tokens):
        base, model, _, json_mode = self.cfg.resolved()
        p = self.cfg.provider
        if p == "anthropic":
            url = base + "/messages"
            headers = {"x-api-key": self.cfg.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
            payload = {"model": model, "max_tokens": max_tokens, "system": system,
                       "messages": [{"role": "user", "content": user}], "temperature": 0}
        elif p == "ollama":
            url = base + "/api/chat"
            headers = {"content-type": "application/json"}
            payload = {"model": model, "stream": False, "format": "json",
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                       "options": {"temperature": 0.1, "num_ctx": self.cfg.num_ctx}}
        else:  # openai-compatible: openai, gemini, sarvam, custom
            url = base + "/chat/completions"
            headers = {"content-type": "application/json", "authorization": f"Bearer {self.cfg.api_key}"}
            if p == "sarvam":
                headers["api-subscription-key"] = self.cfg.api_key
            payload = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
            if p == "openai":
                payload["max_completion_tokens"] = max_tokens  # reasoning models reject max_tokens/temperature
            else:
                payload["max_tokens"] = max_tokens
                payload["temperature"] = 0.1
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
        return url, headers, payload

    def _text(self, body):
        data = json.loads(body)
        p = self.cfg.provider
        if p == "anthropic":
            return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        if p == "ollama":
            return data.get("message", {}).get("content", "")
        ch = data.get("choices") or [{}]
        return (ch[0].get("message") or {}).get("content") or ""

    def complete(self, system, user, max_tokens=8000):
        url, headers, payload = self._request(system, user, max_tokens)
        last = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                status, rh, body = self.t.post(url, headers, payload, self.cfg.timeout)
            except Exception as e:  # network error / timeout -> retryable
                last = LLMError(f"{type(e).__name__}: {e}", None, True, self.cfg.provider)
                rh = {}
            else:
                if 200 <= status < 300:
                    try:
                        return self._text(body)
                    except Exception as e:
                        raise LLMError(f"Unreadable response: {e}", status, False, self.cfg.provider)
                msg = _error_message(body)
                last = LLMError(f"HTTP {status}: {msg}", status, status in RETRYABLE, self.cfg.provider)
                if not last.retryable:
                    raise last
            if attempt < self.max_attempts:
                ra = _retry_after(rh)
                delay = min(self.max_delay, self.base_delay * (2 ** (attempt - 1)))
                delay = delay * (0.7 + random.random() * 0.6)
                if ra is not None:
                    delay = min(60.0, max(delay, ra))
                log.info("%s attempt %d failed (%s); retrying in %.1fs", self.cfg.provider, attempt, last, delay)
                _sleep(delay)
        raise last

    def complete_json(self, system, user, max_tokens=8000):
        text = self.complete(system, user, max_tokens)
        try:
            return parse_json(text)
        except ValueError:
            fix = user + "\n\nYour previous reply was not valid JSON. Reply again with ONLY the JSON object, no prose, no code fences."
            return parse_json(self.complete(system, fix, max_tokens))

    def list_models(self):
        base, _, _, _ = self.cfg.resolved()
        p = self.cfg.provider
        if p == "ollama":
            st, _, body = self.t.get(base + "/api/tags", {}, 15)
            return [m["name"] for m in json.loads(body).get("models", [])] if st == 200 else []
        if p == "anthropic":
            st, _, body = self.t.get(base + "/models", {"x-api-key": self.cfg.api_key, "anthropic-version": "2023-06-01"}, 20)
        else:
            h = {"authorization": f"Bearer {self.cfg.api_key}"}
            if p == "sarvam":
                h["api-subscription-key"] = self.cfg.api_key
            st, _, body = self.t.get(base + "/models", h, 20)
        if st != 200:
            raise LLMError(f"HTTP {st}: {_error_message(body)}", st, False, p)
        data = json.loads(body).get("data", [])
        return sorted({(m.get("id") or "").replace("models/", "") for m in data if m.get("id")})


def _error_message(body):
    try:
        d = json.loads(body)
        e = d.get("error", d)
        if isinstance(e, dict):
            return str(e.get("message") or e)[:300]
        return str(e)[:300]
    except Exception:
        return (body or "")[:300]


@dataclass
class Router:
    """Primary provider plus ordered fallbacks."""
    chain: list = field(default_factory=list)   # [ProviderConfig]
    allow_cross_border_fallback: bool = False
    transport: Transport | None = None
    on_event: object = None                     # callable(str) for UI log
    last_used: str = ""

    def _allowed(self, cfg):
        if not self.chain:
            return False
        primary_res = self.chain[0].resolved()[2]
        res = cfg.resolved()[2]
        if primary_res in ("india", "local") and res == "outside_india" and not self.allow_cross_border_fallback:
            return False
        return True

    def complete_json(self, system, user, max_tokens=8000):
        errors = []
        for i, cfg in enumerate(self.chain):
            if i > 0 and not self._allowed(cfg):
                errors.append(f"{cfg.label}: skipped (would send data outside India)")
                continue
            try:
                res = Client(cfg, self.transport).complete_json(system, user, max_tokens)
                if i > 0 and self.on_event:
                    self.on_event(f"Answered by fallback {cfg.label}")
                self.last_used = cfg.label
                return res
            except LLMError as e:
                errors.append(f"{cfg.label}: {e}")
                if not e.retryable and e.status not in (404,):
                    # auth/validation problems: surface immediately, do not silently switch provider
                    raise LLMError("; ".join(errors), e.status, False, cfg.provider)
                if self.on_event:
                    self.on_event(f"{cfg.label} failed after retries ({e}); trying next provider")
            except ValueError as e:
                errors.append(f"{cfg.label}: {e}")
        raise LLMError("All AI providers failed: " + " | ".join(errors))
