"""Data quality checks and note-vs-data conflict detection."""
from __future__ import annotations

import re

from .base import ToolContext, ToolResult, sid, tool
from .contract import get_contract_status
from .usage import get_usage_trend

SEVERITY = {"high": 3, "medium": 2, "low": 1}
UP_WORDS = r"(up|grow|growing|growth|increas|record|massive|surge|higher|more)"
DOWN_WORDS = r"(down|declin|drop|fall|fell|lower|less|reduc|cut)"


@tool("check_data_quality",
      "Duplicates, missing months, short history, blank fields, contract/usage inconsistencies for this client.")
def check_data_quality(ctx: ToolContext) -> ToolResult:
    issues = []
    src = []
    for i in ctx.ds.issues_for(ctx.client_id):
        issues.append({"kind": i.kind, "severity": "medium" if i.kind == "conflicting_duplicate" else "low",
                       "detail": i.detail, "row_ids": i.row_ids, "table": i.table})
        prefix = {"usage_monthly": "usage", "support_tickets": "ticket", "contracts": "contracts",
                  "crm_opportunities": "opp", "contract_lines": "line"}.get(i.table, i.table)
        src += [sid(prefix, r) for r in i.row_ids]

    usage = get_usage_trend(ctx).output
    short_months = int(ctx.config.get("quality", {}).get("short_history_months", 12))
    for p in usage["products"]:
        if p["missing_months"]:
            issues.append({"kind": "missing_months", "severity": "medium",
                           "detail": f"{p['product_id']}: no usage data received for {', '.join(p['missing_months'])} "
                                     "(unknown, not zero)", "product_id": p["product_id"]})
        if p["months_of_data"] < short_months:
            issues.append({"kind": "short_history", "severity": "medium",
                           "detail": f"{p['product_id']}: only {p['months_of_data']} months of usage "
                                     f"(since {p['first_month']}); trends are not reliable",
                           "product_id": p["product_id"]})
        if p["months_without_contract_volume"]:
            issues.append({"kind": "usage_without_contract", "severity": "high",
                           "detail": f"{p['product_id']}: usage recorded in {', '.join(p['months_without_contract_volume'])} "
                                     "with no included volume, i.e. no signed contract covered those months",
                           "product_id": p["product_id"]})
    if usage.get("no_usage_data"):
        issues.append({"kind": "no_usage", "severity": "high", "detail": "No usage data for this client."})

    held: set[str] = set()
    contract = get_contract_status(ctx).output
    for w in contract["warnings"]:
        issues.append({"kind": "contract", "severity": "high" if "No signed contract" in w else "medium",
                       "detail": w})
    cur = contract.get("current_contract")
    if cur:
        held = {p["product_id"] for p in cur["products"]}
        used = {p["product_id"] for p in usage["products"] if p["last_month"] >= usage["last_complete_month"]}
        for pid in sorted(held - used):
            issues.append({"kind": "held_without_recent_usage", "severity": "medium",
                           "detail": f"{pid} is on the contract in force but has no usage row for "
                                     f"{usage['last_complete_month']}", "product_id": pid})
        for pid in sorted(used - held):
            issues.append({"kind": "usage_not_on_contract", "severity": "medium",
                           "detail": f"{pid} has recent usage but is not on the contract in force",
                           "product_id": pid})

    t = ctx.ds["support_tickets"]
    t = t[t.client_id == ctx.client_id]
    if len(t):
        blank = int(t.csat_score.isna().sum())
        if blank / len(t) > 0.5:
            issues.append({"kind": "sparse_csat", "severity": "low",
                           "detail": f"CSAT missing on {blank} of {len(t)} tickets; satisfaction signal is weak"})
    idx = ctx.ds["meeting_notes_index"]
    if not (idx.client_id == ctx.client_id).any():
        issues.append({"kind": "no_notes", "severity": "low",
                       "detail": "No meeting notes for this client; relationship context is unknown"})
    o = ctx.ds["crm_opportunities"]
    o = o[(o.client_id == ctx.client_id) & (~o.stage.str.startswith("Closed"))
          & (o.expected_close_date < ctx.as_of.isoformat())]
    for _, r in o.iterrows():
        issues.append({"kind": "stale_crm", "severity": "medium",
                       "detail": f"Opportunity {r.opp_id} is still '{r.stage}' but its expected close date "
                                 f"{r.expected_close_date} has passed"})
        src.append(sid("opp", r.opp_id))

    worst = max((SEVERITY[i["severity"]] for i in issues), default=0)
    n_med = sum(1 for i in issues if SEVERITY[i["severity"]] >= 2)
    confidence = "low" if worst >= 3 or n_med >= 4 else "medium" if n_med >= 1 else "high"
    out = {"issues": issues, "issue_count": len(issues), "confidence": confidence,
           "confidence_rule": "low if any high-severity issue or 4+ medium; medium if any medium; else high"}
    return ToolResult("check_data_quality", {"client_id": ctx.client_id}, out, sorted(set(src)))


@tool("check_note_conflicts",
      "Compare directional claims in meeting notes (e.g. 'streaming is up') with measured usage trends; "
      "returns conflicts to raise as questions for the rep.")
def check_note_conflicts(ctx: ToolContext) -> ToolResult:
    keywords = ctx.config.get("product_keywords", {})
    usage = {p["product_id"]: p for p in get_usage_trend(ctx).output["products"]}
    idx = ctx.ds["meeting_notes_index"]
    idx = idx[idx.client_id == ctx.client_id]
    conflicts, consistent, src = [], [], []
    for _, n in idx.iterrows():
        text = ctx.ds.notes_text.get(n.note_id, "")
        for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
            s = sentence.lower()
            for pid, kws in keywords.items():
                if pid not in usage or not any(k.lower() in s for k in kws):
                    continue
                if "usage" not in s and "up" not in s.split() and not re.search(UP_WORDS + "|" + DOWN_WORDS, s):
                    continue
                says_up = bool(re.search(r"\b" + UP_WORDS, s))
                says_down = bool(re.search(r"\b" + DOWN_WORDS, s))
                if says_up == says_down:
                    continue
                p = usage[pid]
                claim = "up" if says_up else "down"
                item = {"note_id": n.note_id, "meeting_date": n.meeting_date, "product_id": pid,
                        "note_says": claim, "quote": sentence.strip(" -"),
                        "data_trend": p["trend"], "trend_basis": p["trend_basis"],
                        "change_vs_last_year_pct": p["change_vs_last_year_pct"],
                        "change_vs_previous_window_pct": p["change_vs_previous_window_pct"],
                        "recent_window": p["recent_window"]}
                if p["trend"] == "unknown":
                    continue
                if (claim == "up" and p["trend"] == "declining") or (claim == "down" and p["trend"] == "growing"):
                    item["question_for_rep"] = (f"Note {n.note_id} says {pid} usage is {claim}, but metered usage is "
                                                f"{p['trend']} ({p['trend_basis']}). Which is right?")
                    conflicts.append(item)
                else:
                    consistent.append(item)
                src.append(sid("note", n.note_id))
    return ToolResult("check_note_conflicts", {"client_id": ctx.client_id},
                      {"conflicts": conflicts, "consistent": consistent,
                       "method": "keyword match of product terms + direction words in note sentences, compared "
                                 "with the usage trend label"}, sorted(set(src)))
