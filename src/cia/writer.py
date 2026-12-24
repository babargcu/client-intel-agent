"""LLM writer and repair step."""
from __future__ import annotations

import copy
import json
from typing import Any

from .evidence import EvidenceStore
from .llm import BaseLLM
from .planner import Plan, load_prompt
from .verifier import ClaimCheck

CLAIM = {
    "type": "object",
    "properties": {"text": {"type": "string"}, "citations": {"type": "array", "items": {"type": "string"}}},
    "required": ["text", "citations"],
    "additionalProperties": False,
}
DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": CLAIM,
        "sections": {"type": "array", "items": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "claims": {"type": "array", "items": CLAIM}},
            "required": ["title", "claims"], "additionalProperties": False}},
        "questions_for_rep": {"type": "array", "items": CLAIM},
        "next_steps": {"type": "array", "items": CLAIM},
    },
    "required": ["headline", "sections", "questions_for_rep", "next_steps"],
    "additionalProperties": False,
}
REPAIR_SCHEMA = {
    "type": "object",
    "properties": {"fixes": {"type": "array", "items": {
        "type": "object",
        "properties": {"path": {"type": "string"}, "text": {"type": "string"},
                       "citations": {"type": "array", "items": {"type": "string"}},
                       "drop": {"type": "boolean"}},
        "required": ["path", "text", "citations", "drop"], "additionalProperties": False}}},
    "required": ["fixes"],
    "additionalProperties": False,
}

MAX_MONTHS_FOR_LLM = 13
USAGE_KEEP = ["product_id", "usage_unit", "held_on_current_contract", "months_of_data", "recent_window", "trend",
              "trend_basis", "change_vs_last_year_pct", "change_vs_previous_window_pct", "recent_monthly_avg",
              "recent_utilisation_pct", "months_over_included_last_12", "estimated_overage_last_12_eur",
              "missing_months", "comparison_note", "months_without_contract_volume"]


def _compact_output(tool: str, out: dict[str, Any]) -> dict[str, Any]:
    """Keep the computed summary fields a writer needs; drop bulky raw detail."""
    if tool == "get_usage_trend":
        out["products"] = [{k: p.get(k) for k in USAGE_KEEP if p.get(k) not in (None, [], "")}
                           for p in out.get("products", [])]
    elif tool == "get_support_summary":
        out.pop("by_category_previous_window", None)
        nt = sorted(out.get("notable_tickets", []),
                    key=lambda t: (t["status"] != "open", t["priority"], -(len(t["opened_date"]))))
        out["notable_tickets"] = [{k: t[k] for k in ("ticket_id", "priority", "category", "subject",
                                                     "opened_date", "status")} for t in nt[:5]]
    elif tool == "get_whitespace":
        keep = [c for c in out.get("candidates", []) if c["fit"] != "weak"][:4]
        for c in keep:
            c.pop("peer_holders", None), c.pop("peer_count", None)
            c["tickets_about_product"] = [t["ticket_id"] for t in c.get("tickets_about_product", [])]
        out["candidates"] = keep
        out["omitted"] = "weak-fit candidates omitted"
    return out


def evidence_for_llm(ev: EvidenceStore, only: set[str] | None = None, compact: bool = True) -> str:
    """JSON view of the evidence for the model. Always a strict subset of what the verifier sees.

    compact (default): drops raw monthly series and per-month row IDs (the computed summaries -
    YoY, utilisation, overage, missing months - stay), so a request fits small free-tier limits.
    `only` restricts the view to some call ids (used by repair)."""
    items = []
    for c in ev.calls:
        if only is not None and c.call_id not in only:
            continue
        out = copy.deepcopy(c.output)
        sids = c.source_ids
        if compact:
            out = _compact_output(c.tool, out)
            sids = [x for x in sids if not x.startswith(("usage:", "line:"))][:15]
        elif c.tool == "get_usage_trend":
            for p in out.get("products", []):
                p["monthly"] = [{k: v for k, v in m.items() if k != "usage_id"}
                                for m in p["monthly"][-MAX_MONTHS_FOR_LLM:]]
        items.append({"call_id": c.call_id, "tool": c.tool, "output": out, "source_ids": sids[:60]})
    return json.dumps(items, default=str, separators=(",", ":"))


def write_llm(llm: BaseLLM, plan: Plan, ev: EvidenceStore, client_name: str, rep_context: str,
              compact: bool = True) -> dict[str, Any]:
    user = (f"CLIENT: {client_name}\nTRIGGER: {plan.trigger}\nREP QUESTION: {plan.question}\n"
            f"REP CONTEXT: {rep_context or '(none)'}\nEMPHASIS: {plan.emphasis}\n"
            f"FOCUS POINTS: {plan.focus or '(none)'}\nSECTIONS (in order): {plan.sections}\n\n"
            f"EVIDENCE:\n{evidence_for_llm(ev, compact=compact)}")
    return llm.json("write", load_prompt("writer"), user, DRAFT_SCHEMA)


def _get(draft: dict, path: str):
    """Resolve 'sections[1].claims[2]' / 'next_steps[0]' / 'headline'."""
    import re
    obj: Any = draft
    for part in path.split("."):
        m = re.fullmatch(r"(\w+)(?:\[(\d+)\])?", part)
        if not m:
            return None
        obj = obj.get(m.group(1)) if isinstance(obj, dict) else None
        if obj is None:
            return None
        if m.group(2) is not None:
            i = int(m.group(2))
            obj = obj[i] if isinstance(obj, list) and i < len(obj) else None
    return obj


def relevant_calls(failed: list[ClaimCheck], ev: EvidenceStore) -> set[str] | None:
    """Tool calls a repair needs: those the failed claims cite, plus those that contain the
    claims' numbers/dates (a miscited figure lives in a call the claim did not cite).
    Keeps repair requests small enough for rate-limited free tiers. None = send everything."""
    from .numbers import date_supported, evidence_tokens, extract_tokens, number_supported
    ids: set[str] = set()
    tokens = {c.call_id: evidence_tokens(c.output) for c in ev.calls}
    for f in failed:
        for cit in f.citations:
            cit = cit if ":" in cit else f"calc:{cit}"
            ids |= {r.call_id for r in ev.calls_for_citation(cit)}
        dates, nums = extract_tokens(f.text)
        for cid, (d, n) in tokens.items():
            if any(number_supported(x, n) for x in nums) or any(date_supported(x, d) for x in dates):
                ids.add(cid)
    return ids if ids and len(ids) < len(ev.calls) else None


def repair_llm(llm: BaseLLM, draft: dict[str, Any], failed: list[ClaimCheck], ev: EvidenceStore) -> dict[str, Any]:
    payload = [{"path": c.path, "text": c.text, "citations": c.citations, "problems": c.problems} for c in failed]
    relevant = relevant_calls(failed, ev)
    user = f"FAILED CLAIMS:\n{json.dumps(payload)}\n\nEVIDENCE:\n{evidence_for_llm(ev, relevant)}"
    out = llm.json("repair", load_prompt("repair"), user, REPAIR_SCHEMA)
    fixed = copy.deepcopy(draft)
    allowed = {c.path for c in failed}
    for f in out.get("fixes", []):
        if f["path"] not in allowed:
            continue  # the model may only touch claims that failed
        target = _get(fixed, f["path"])
        if target is None:
            continue
        if f.get("drop"):
            target["_drop"] = True  # kept in place so paths stay stable; the verifier fails it
        else:
            target["text"], target["citations"] = f["text"], f["citations"]
    return fixed
