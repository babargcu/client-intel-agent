"""Transparent rule-based risk and growth signals (used by at_risk and the portfolio view)."""
from __future__ import annotations

import re

from .base import ToolContext, ToolResult, sid, tool
from .contract import get_contract_status
from .support import get_support_summary
from .usage import get_usage_trend
from .whitespace import get_whitespace


@tool("assess_risk",
      "Rule-based churn/contraction risk: usage decline on held products, support escalation, CSAT drop, "
      "proposed ARR reduction, renewal timing, no contract in force, risk language in notes. "
      "Returns each signal with its points so the score is explainable.")
def assess_risk(ctx: ToolContext) -> ToolResult:
    rcfg = ctx.config.get("risk", {})
    words = rcfg.get("note_risk_terms", ["competitor", "another supplier", "trialling", "trialing", "budget",
                                         "reduced", "reduce", "cancel", "complain", "cooler", "service credits"])
    signals, src = [], []

    def add(name, points, evidence, ids=()):
        signals.append({"signal": name, "points": points, "evidence": evidence})
        src.extend(ids)

    usage = get_usage_trend(ctx).output
    for p in usage["products"]:
        if not p["held_on_current_contract"]:
            continue
        c = p["change_vs_last_year_pct"]
        if c is not None and c <= -20:
            add("usage_decline_major", 3, f"{p['product_id']} {c}% vs same months last year")
        elif c is not None and c <= -10:
            add("usage_decline", 1, f"{p['product_id']} {c}% vs same months last year")

    sup = get_support_summary(ctx).output
    if sup["p1_p2_in_window"] >= 2 and sup["p1_p2_in_window"] > sup["p1_p2_in_previous_window"]:
        add("support_escalation", 2, f"{sup['p1_p2_in_window']} P1/P2 tickets in last {sup['window_days']} days "
                                     f"vs {sup['p1_p2_in_previous_window']} in the previous window")
    if sup["avg_csat_in_window"] is not None and sup["avg_csat_in_window"] <= 3.0:
        add("low_csat", 1, f"average CSAT {sup['avg_csat_in_window']} in window")
    if sup["open_tickets"]:
        add("open_tickets", 1, f"{len(sup['open_tickets'])} open tickets")

    k = get_contract_status(ctx).output
    cur = k.get("current_contract")
    if k.get("no_contract_in_force"):
        add("no_contract_in_force", 3, "no signed contract in force")
    elif cur and cur["days_to_end"] <= 180:
        add("renewal_due", 1, f"contract ends in {cur['days_to_end']} days")
    for o in k["open_renewal_opportunities"]:
        if o["change_vs_current_arr_pct"] is not None and o["change_vs_current_arr_pct"] < 0:
            add("arr_reduction_proposed", 3,
                f"renewal {o['opp_id']} proposes {o['change_vs_current_arr_pct']}% vs current ARR",
                [sid("opp", o["opp_id"])])

    idx = ctx.ds["meeting_notes_index"]
    recent_notes = idx[(idx.client_id == ctx.client_id)].sort_values("meeting_date").tail(3)
    hits = []
    for _, n in recent_notes.iterrows():
        text = ctx.ds.notes_text.get(n.note_id, "").lower()
        found = [w for w in words if re.search(r"\b" + re.escape(w.lower()), text)]
        if found:
            hits.append((n.note_id, found))
            src.append(sid("note", n.note_id))
    if hits:
        add("risk_language_in_notes", 2, "; ".join(f"{nid}: {', '.join(f)}" for nid, f in hits))

    score = sum(s["points"] for s in signals)
    level = "high" if score >= 6 else "medium" if score >= 3 else "low"
    out = {"risk_score": score, "risk_level": level, "signals": signals,
           "rule": "high if score >= 6, medium if >= 3, else low; points per signal shown"}
    return ToolResult("assess_risk", {"client_id": ctx.client_id}, out, sorted(set(src)))


@tool("assess_growth", "Rule-based growth potential: high utilisation, overage, growing usage, strong white-space, "
                       "open non-renewal pipeline.")
def assess_growth(ctx: ToolContext) -> ToolResult:
    signals = []
    usage = get_usage_trend(ctx).output
    for p in usage["products"]:
        if p["high_utilisation"] and p["trend"] != "declining":
            signals.append({"signal": "high_utilisation", "points": 2,
                            "evidence": f"{p['product_id']} at {p['recent_utilisation_pct']}% of included volume"})
        if p["months_over_included_last_12"] >= 3 and p["trend"] != "declining":
            signals.append({"signal": "repeated_overage", "points": 2,
                            "evidence": f"{p['product_id']} over included volume in "
                                        f"{p['months_over_included_last_12']} of last 12 months"})
        if p["held_on_current_contract"] and p["trend"] == "growing":
            signals.append({"signal": "growing_usage", "points": 1,
                            "evidence": f"{p['product_id']} {p['change_vs_last_year_pct']}% vs last year"})
    ws = get_whitespace(ctx).output
    for c in ws["candidates"]:
        if c["fit"] == "strong":
            signals.append({"signal": "strong_whitespace", "points": 2,
                            "evidence": f"{c['product_id']} ({c['peer_adoption']})"})
    o = ctx.ds["crm_opportunities"]
    o = o[(o.client_id == ctx.client_id) & (o.opp_type != "renewal") & (~o.stage.str.startswith("Closed"))]
    if len(o):
        signals.append({"signal": "open_pipeline", "points": 1,
                        "evidence": f"{len(o)} open upsell/cross-sell opportunities"})
    score = sum(s["points"] for s in signals)
    return ToolResult("assess_growth", {"client_id": ctx.client_id},
                      {"growth_score": score,
                       "growth_level": "high" if score >= 6 else "medium" if score >= 3 else "low",
                       "signals": signals}, [sid("client", ctx.client_id)])
