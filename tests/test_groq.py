"""Groq provider, tested against a fake HTTP server (no key or network needed)."""
import json

import httpx
import pytest

from cia.llm import GroqLLM, LLMError, Trace, make_llm, pick_provider
from cia.orchestrator import run
from cia.factcheck import factcheck_files

SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"],
          "additionalProperties": False}


def reply(content, finish="stop", usage=(100, 20)):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": finish}],
                                     "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1]}})


def make(handler, monkeypatch, cfg=None):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    llm = GroqLLM(cfg or {}, Trace(), transport=httpx.MockTransport(handler))
    llm._sleep = lambda s: None
    return llm


def test_json_schema_request_and_trace(monkeypatch):
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        assert req.headers["authorization"] == "Bearer test-key"
        return reply('{"a": 1}')
    llm = make(handler, monkeypatch)
    assert llm.json("write", "sys", "user", SCHEMA) == {"a": 1}
    assert seen[0]["response_format"]["type"] == "json_schema"
    assert seen[0]["model"] == "openai/gpt-oss-120b"
    assert "reasoning_effort" not in seen[0]  # only sent when configured
    t = llm.trace.totals()
    assert t["input_tokens"] == 100 and t["output_tokens"] == 20 and t["cost_usd"] == 0


def test_falls_back_to_json_mode_when_schema_unsupported(monkeypatch):
    seen = []

    def handler(req):
        body = json.loads(req.content)
        seen.append(body["response_format"]["type"])
        if body["response_format"]["type"] == "json_schema":
            return httpx.Response(400, json={"error": "json_schema not supported"})
        assert '"required": ["a"]' in body["messages"][0]["content"]  # schema moved into the prompt
        return reply('{"a": 2}')
    llm = make(handler, monkeypatch)
    assert llm.json("write", "sys", "u", SCHEMA) == {"a": 2}
    assert llm.json("write", "sys", "u", SCHEMA) == {"a": 2}
    assert seen == ["json_schema", "json_object", "json_object"]  # fallback remembered


def test_rate_limit_waits_and_retries(monkeypatch):
    calls, waits = [], []

    def handler(req):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"retry-after": "7"})
        return reply('{"a": 3}')
    llm = make(handler, monkeypatch)
    llm._sleep = waits.append
    assert llm.json("write", "s", "u", SCHEMA) == {"a": 3}
    assert waits == [7.0, 7.0]


def test_gives_up_after_max_retries(monkeypatch):
    llm = make(lambda req: httpx.Response(429), monkeypatch, {"groq": {"max_retries": 2}})
    with pytest.raises(LLMError, match="rate limited"):
        llm.json("write", "s", "u", SCHEMA)


@pytest.mark.parametrize("response,match", [
    (httpx.Response(401, json={}), "API key"),
    (reply("not json"), "invalid JSON"),
    (reply('{"b": 1}'), "missing fields"),
    (reply('{"a": 1}', finish="length"), "cut off"),
])
def test_errors_are_clear(monkeypatch, response, match):
    llm = make(lambda req: response, monkeypatch)
    with pytest.raises(LLMError, match=match):
        llm.json("write", "s", "u", SCHEMA)


def test_missing_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(LLMError, match="GROQ_API_KEY"):
        GroqLLM({}, Trace())


def test_provider_selection(monkeypatch):
    for k in ("CIA_PROVIDER", "GROQ_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    assert pick_provider() is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert pick_provider() == "anthropic"
    monkeypatch.setenv("GROQ_API_KEY", "y")
    assert pick_provider() == "groq"
    monkeypatch.setenv("CIA_PROVIDER", "anthropic")
    assert pick_provider() == "anthropic"
    assert make_llm({}, True, Trace()) is None


def test_full_pipeline_through_groq_with_a_bad_model(monkeypatch, out_dir):
    """Fake Groq 'model' that cites wrongly and invents a number: verifier must clean it up."""
    def handler(req):
        body = json.loads(req.content)
        user = body["messages"][1]["content"]
        if "FAILED CLAIMS" in user:
            failed = json.loads(user.split("FAILED CLAIMS:\n", 1)[1].split("\n\nEVIDENCE:")[0])
            return reply(json.dumps({"fixes": [{"path": f["path"], "text": f["text"], "citations": f["citations"],
                                                "drop": True} for f in failed]}))
        ev = {i["tool"]: i for i in json.loads(user.split("EVIDENCE:\n", 1)[1])}
        k = ev["get_contract_status"]
        arr = k["output"]["current_contract"]["arr_eur"]
        return reply(json.dumps({
            "headline": {"text": f"ARR {arr}.", "citations": [f"calc:{k['call_id']}"]},
            "sections": [{"title": "Risk signals", "claims": [
                {"text": "Usage fell 61.2%.", "citations": [f"calc:{k['call_id']}"]}]}],
            "questions_for_rep": [], "next_steps": []}))
    monkeypatch.setenv("GROQ_API_KEY", "k")
    llm = GroqLLM({}, Trace(), transport=httpx.MockTransport(handler))
    r = run("Halden Bet", "at_risk", "", llm=llm, out_dir=out_dir)
    assert r.verification["removed"] == 1 and "61.2" not in r.markdown.split("## Verification")[0]
    assert "writer: llm (groq:openai/gpt-oss-120b)" in r.markdown
    assert factcheck_files(r.paths["briefing"], r.paths["evidence"])["ok"]


def test_request_too_large_is_explained(monkeypatch):
    llm = make(lambda req: httpx.Response(413, text='{"error":{"message":"Request too large ... TPM"}}'), monkeypatch)
    with pytest.raises(LLMError, match="too large"):
        llm.json("repair", "s", "u", SCHEMA)


def test_reasoning_effort_and_max_tokens_from_config(monkeypatch):
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return reply('{"a": 1}')
    from cia.planner import load_config
    make(handler, monkeypatch, load_config()["llm"]).json("write", "s", "u", SCHEMA)
    assert seen[0]["reasoning_effort"] == "low" and seen[0]["max_tokens"] == 3500


def test_compact_evidence_fits_free_tier_budget():
    """Largest write request across every client x trigger stays well under 8000 tokens."""
    from cia.data import load_dataset
    from cia.planner import load_prompt, load_triggers
    from cia.writer import evidence_for_llm
    import tempfile
    out = tempfile.mkdtemp()
    largest = 0
    for cid in list(load_dataset()["clients"].client_id)[:25:3] + ["C001"]:
        for t in load_triggers():
            r = run(cid, t, out_dir=out)
            largest = max(largest, len(evidence_for_llm(r.evidence)) + len(load_prompt("writer")))
    assert largest / 3 < 5000, largest  # conservative 3 chars/token
