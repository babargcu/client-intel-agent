"""Render a verified draft as Markdown."""
from __future__ import annotations

from typing import Any

from .evidence import EvidenceStore


def _claim(c: dict[str, Any]) -> str:
    cits = " ".join(f"[{x}]" for x in c.get("citations", []))
    flag = f" **(unverified: {'; '.join(c['flagged'])})**" if c.get("flagged") else ""
    return f"{c['text']} {cits}{flag}".strip()


def data_gaps_section(ev: EvidenceStore) -> list[str]:
    r = ev.by_tool("check_data_quality")
    if not r:
        return []
    q = r.output
    lines = ["## Data gaps and confidence", "",
             f"**Confidence: {q['confidence']}** ({q['confidence_rule']}) [calc:{r.call_id}]", ""]
    if not q["issues"]:
        lines.append(f"- No data quality issues detected for this client. [calc:{r.call_id}]")
    for i in q["issues"]:
        ids = " ".join(f"[{x}]" for x in i.get("row_ids", [])[:4])
        lines.append(f"- *{i['severity']}* - {i['detail']} [calc:{r.call_id}] {ids}".rstrip())
    return lines + [""]


def render_markdown(meta: dict[str, Any], draft: dict[str, Any], ev: EvidenceStore,
                    verification: dict[str, Any]) -> str:
    L = [f"# {meta['client_name']} ({meta['client_id']}): {meta['trigger'].replace('_', ' ')} briefing", "",
         f"*As of {meta['as_of']} | owner {meta.get('account_owner', 'unknown')} | writer: {meta['writer']} | "
         f"evidence: `{meta['evidence_file']}`*", ""]
    if meta.get("rep_context"):
        L += [f"> Rep asked: {meta['rep_context']}", ""]
    if draft.get("headline"):
        L += [f"**{_claim(draft['headline'])}**", ""]
    for s in draft.get("sections", []):
        if not s["claims"]:
            continue
        L += [f"## {s['title']}", ""] + [f"- {_claim(c)}" for c in s["claims"]] + [""]
    if draft.get("questions_for_rep"):
        L += ["## Questions to clarify", ""] + [f"- {_claim(c)}" for c in draft["questions_for_rep"]] + [""]
    if draft.get("next_steps"):
        L += ["## Recommended next steps", ""] + [f"{i}. {_claim(c)}" for i, c in
                                                   enumerate(draft["next_steps"], 1)] + [""]
    L += data_gaps_section(ev)
    v = verification
    L += ["## Verification", "",
          f"{v['claims_checked']} claims checked against the evidence; {v['passed_first_pass']} passed first time, "
          f"{v['repaired']} fixed by repair, {v['removed']} removed, {v['flagged']} flagged.", ""]
    if v.get("redteam"):
        rt = v["redteam"]
        L += [f"Red-team mode: {rt['injected']} known-bad claims were injected; {rt['detected']} detected, "
              f"{rt['repaired']} repaired, {rt['removed']} removed.", ""]
    for d in v.get("removed_claims", []):
        L.append(f"- Removed: \"{d['text']}\" ({'; '.join(d['problems'])})")
    return "\n".join(L).rstrip() + "\n"
