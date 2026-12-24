"""LLM access. The model plans, interprets and writes; it never computes figures.

`AnthropicLLM` calls Claude with JSON-schema structured output. `ScriptedLLM`
returns canned responses (used by tests so the full pipeline runs offline and
deterministically). Every call is recorded in the run trace.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable


class LLMError(RuntimeError):
    pass


@dataclass
class Trace:
    steps: list[dict[str, Any]] = field(default_factory=list)

    def add(self, **kw) -> None:
        self.steps.append(kw)

    def totals(self) -> dict[str, Any]:
        llm = [s for s in self.steps if s.get("kind") == "llm"]
        return {
            "llm_calls": len(llm),
            "input_tokens": sum(s.get("input_tokens", 0) for s in llm),
            "output_tokens": sum(s.get("output_tokens", 0) for s in llm),
            "cost_usd": round(sum(s.get("cost_usd", 0.0) for s in llm), 4),
            "tool_calls": sum(1 for s in self.steps if s.get("kind") == "tool"),
            "seconds": round(sum(s.get("seconds", 0.0) for s in self.steps if s.get("kind") != "tool"), 2),
        }


class BaseLLM:
    name = "base"

    def __init__(self, trace: Trace | None = None):
        self.trace = trace or Trace()

    def json(self, step: str, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class AnthropicLLM(BaseLLM):
    name = "anthropic"

    def __init__(self, cfg: dict[str, Any], trace: Trace | None = None):
        super().__init__(trace)
        import anthropic  # imported lazily so offline mode needs no SDK

        self._anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = os.environ.get("CIA_MODEL", cfg.get("model", "claude-opus-5-5"))
        self.effort = os.environ.get("CIA_EFFORT", cfg.get("effort", "medium"))
        self.max_tokens = int(cfg.get("max_tokens", 16000))
        self.pricing = cfg.get("pricing", {"input": 4.0, "output": 20.0})
        self.name = self.model

    def json(self, step: str, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        t0 = time.time()
        a = self._anthropic
        try:
            resp = self.client.beta.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": self.effort,
                               "format": {"type": "json_schema", "schema": schema}},
                # Server-side fallback if the request is declined by a safety classifier.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except a.AuthenticationError as e:
            raise LLMError("Authentication failed: set ANTHROPIC_API_KEY (or run `ant auth login`).") from e
        except a.RateLimitError as e:
            raise LLMError("Rate limited by the API after retries; try again later.") from e
        except a.APIStatusError as e:
            raise LLMError(f"API error {e.status_code}: {e.message}") from e
        except a.APIConnectionError as e:
            raise LLMError("Could not reach the Anthropic API.") from e
        dt = time.time() - t0
        u = resp.usage
        cost = (u.input_tokens * self.pricing["input"] + u.output_tokens * self.pricing["output"]) / 1e6
        self.trace.add(kind="llm", step=step, model=self.model, seconds=round(dt, 2),
                       input_tokens=u.input_tokens, output_tokens=u.output_tokens,
                       cost_usd=round(cost, 5), stop_reason=resp.stop_reason,
                       request_id=getattr(resp, "_request_id", None))
        if resp.stop_reason == "refusal":
            raise LLMError(f"Model declined the {step} request.")
        if resp.stop_reason == "max_tokens":
            raise LLMError(f"{step} output hit max_tokens; increase llm.max_tokens.")
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), None)
        if text is None:
            raise LLMError(f"No text block in {step} response.")
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError(f"{step} returned invalid JSON") from e


class ScriptedLLM(BaseLLM):
    """Deterministic stand-in: `responder(step, system, user, schema) -> dict`."""

    name = "scripted"

    def __init__(self, responder: Callable[[str, str, str, dict], dict], trace: Trace | None = None):
        super().__init__(trace)
        self.responder = responder
        self.calls: list[dict[str, Any]] = []

    def json(self, step, system, user, schema):
        self.calls.append({"step": step, "system": system, "user": user})
        out = self.responder(step, system, user, schema)
        self.trace.add(kind="llm", step=step, model="scripted", seconds=0.0, input_tokens=len(user) // 4,
                       output_tokens=len(json.dumps(out)) // 4, cost_usd=0.0)
        return out


class GroqLLM(BaseLLM):
    """Groq's free OpenAI-compatible endpoint (https://console.groq.com).

    Asks for JSON-schema structured output; if the model rejects that, falls back to
    plain JSON mode with the schema in the prompt. Waits and retries when rate limited
    (free tier has per-minute token limits). The verifier checks the output either way.
    """

    URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, cfg: dict[str, Any], trace: Trace | None = None, transport=None):
        super().__init__(trace)
        import httpx

        self._httpx = httpx
        key = os.environ.get("GROQ_API_KEY")
        if not key:
            raise LLMError("Set GROQ_API_KEY to use the Groq provider.")
        g = cfg.get("groq", {})
        self.model = os.environ.get("CIA_MODEL", g.get("model", "openai/gpt-oss-120b"))
        self.max_tokens = int(g.get("max_tokens", 3500))
        self.max_retries = int(g.get("max_retries", 5))
        self.max_wait = float(g.get("max_wait_seconds", 60))
        self.reasoning_effort = g.get("reasoning_effort")  # gpt-oss models: low | medium | high
        self.name = f"groq:{self.model}"
        self.client = httpx.Client(timeout=120, transport=transport,
                                   headers={"Authorization": f"Bearer {key}"})
        self._json_schema_ok = True
        self._sleep = time.sleep

    def _post(self, body: dict) -> dict:
        for attempt in range(self.max_retries + 1):
            try:
                r = self.client.post(self.URL, json=body)
            except self._httpx.HTTPError as e:
                if attempt == self.max_retries:
                    raise LLMError(f"Could not reach Groq: {e}") from e
                self._sleep(2 ** attempt)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == self.max_retries:
                    raise LLMError(f"Groq still busy/rate limited after {attempt} retries ({r.status_code}).")
                wait = r.headers.get("retry-after")
                self._sleep(min(float(wait) if wait else 2 ** attempt, self.max_wait))
                continue
            if r.status_code == 413:
                raise LLMError("Request too large for this Groq tier's tokens-per-minute limit "
                               f"({r.text[:160]}).")
            if r.status_code in (401, 403):
                raise LLMError("Groq rejected the API key (check GROQ_API_KEY).")
            if r.status_code == 400 and body.get("response_format", {}).get("type") == "json_schema":
                raise _SchemaUnsupported(r.text)
            if r.status_code >= 400:
                raise LLMError(f"Groq error {r.status_code}: {r.text[:300]}")
            return r.json()
        raise LLMError("unreachable")

    def json(self, step, system, user, schema):
        t0 = time.time()
        base = {"model": self.model, "max_tokens": self.max_tokens,
                **({"reasoning_effort": self.reasoning_effort} if self.reasoning_effort else {}),
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        data = None
        if self._json_schema_ok:
            try:
                data = self._post({**base, "response_format": {
                    "type": "json_schema", "json_schema": {"name": step, "schema": schema}}})
            except _SchemaUnsupported:
                self._json_schema_ok = False  # remember for the rest of the run
        if data is None:
            sys_msg = (system + "\n\nReply with a single JSON object that matches this JSON schema exactly:\n"
                       + json.dumps(schema))
            data = self._post({**base, "messages": [{"role": "system", "content": sys_msg},
                                                     {"role": "user", "content": user}],
                               "response_format": {"type": "json_object"}})
        u = data.get("usage", {})
        choice = data["choices"][0]
        self.trace.add(kind="llm", step=step, model=self.name, seconds=round(time.time() - t0, 2),
                       input_tokens=u.get("prompt_tokens", 0), output_tokens=u.get("completion_tokens", 0),
                       cost_usd=0.0, stop_reason=choice.get("finish_reason"))
        if choice.get("finish_reason") == "length":
            raise LLMError(f"{step} output was cut off; raise llm.groq.max_tokens.")
        try:
            out = json.loads(choice["message"]["content"])
        except (json.JSONDecodeError, TypeError, KeyError) as e:
            raise LLMError(f"{step} returned invalid JSON") from e
        missing = [k for k in schema.get("required", []) if k not in out]
        if missing:
            raise LLMError(f"{step} JSON is missing fields: {missing}")
        return out


class _SchemaUnsupported(Exception):
    pass


def pick_provider() -> str | None:
    """Which provider to use: CIA_PROVIDER, else whichever key is set (Groq first: it is free)."""
    p = os.environ.get("CIA_PROVIDER", "").lower()
    if p in ("groq", "anthropic"):
        return p
    if os.environ.get("GROQ_API_KEY"):
        return "groq"
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return "anthropic"
    return None


def make_llm(cfg: dict[str, Any], offline: bool, trace: Trace, provider: str | None = None) -> BaseLLM | None:
    """Return an LLM client, or None for offline (template) mode."""
    if offline:
        return None
    provider = provider or pick_provider() or "anthropic"
    if provider == "groq":
        return GroqLLM(cfg, trace)
    return AnthropicLLM(cfg, trace)
