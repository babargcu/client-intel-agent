"""Deterministic writer used in offline mode (no API key) and as a baseline.

Produces the same draft structure as the LLM writer, built from rules over the
evidence. Every number it writes is copied from the tool output it cites, so it
should always pass the verifier; the tests assert that across all clients and
triggers.
"""
from __future__ import annotations

from typing import Any, Callable

from .evidence import EvidenceStore
from .planner import Plan


def eur(x) -> str:
    return "unknown" if x is None else f"EUR {int(x):,}"


def pct(x) -> str:
    return "unknown" if x is None else f"{x:+}%"


def volume_upsell_candidate(p: dict) -> bool:
    """More volume only makes sense if usage is high *now* and not shrinking."""
    return (p["held_on_current_contract"] and p["trend"] != "declining"
            and (p["high_utilisation"] or (p["months_over_included_last_12"] >= 3
                                           and (p["recent_utilisation_pct"] or 0) >= 80)))


SIGNAL_LABELS = {"usage_decline_major": "Major usage decline", "usage_decline": "Usage decline",
                 "support_escalation": "Support escalation", "low_csat": "Low CSAT", "open_tickets": "Open tickets",
                 "no_contract_in_force": "No contract in force", "renewal_due": "Renewal due",
                 "arr_reduction_proposed": "ARR reduction proposed", "risk_language_in_notes": "Risk language in notes"}


def C(text: str, *cits: str) -> dict[str, Any]:
    return {"text": text, "citations": [c for c in cits if c]}


class _Ctx:
    def __init__(self, ev: EvidenceStore):
        self.ev = ev

    def out(self, tool: str) -> dict[str, Any] | None:
        r = self.ev.by_tool(tool)
        return r.output if r else None

    def cite(self, tool: str) -> str | None:
        r = self.ev.by_tool(tool)
        return f"calc:{r.call_id}" if r else None


# ---- section builders -------------------------------------------------------

def contract_section(x: _Ctx) -> list[dict]:
    k, c = x.out("get_contract_status"), x.cite("get_contract_status")
    if not k:
        return []
    claims = []
    cur = k.get("current_contract")
    if cur:
        claims.append(C(f"Contract {cur['contract_id']} runs {cur['start_date']} to {cur['end_date']} "
                        f"({cur['days_to_end']} days left) at ARR {eur(cur['arr_eur'])}.",
                        c, f"contracts:{cur['contract_id']}"))
        claims.append(C(f"Notice deadline is {cur['notice_deadline']} "
                        f"({cur['notice_period_days']} days' notice). {cur['renewal_mechanics']}", c))
        if cur.get("arr_change_at_last_renewal_pct") is not None:
            claims.append(C(f"At the last renewal ARR moved from {eur(cur['previous_contract']['arr_eur'])} "
                            f"to {eur(cur['arr_eur'])} ({pct(cur['arr_change_at_last_renewal_pct'])}).", c))
        prods = ", ".join(p["product_id"] for p in cur["products"])
        claims.append(C(f"Products on the contract: {prods}.", c))
    else:
        last = k.get("last_signed_contract")
        if last:
            claims.append(C(f"No signed contract is in force: {last['contract_id']} ended {last['end_date']} "
                            f"(ARR {eur(last['arr_eur'])}).", c, f"contracts:{last['contract_id']}"))
        else:
            claims.append(C("No signed contract is in force and none is on record.", c))
    for p in k.get("pending_contracts", []):
        claims.append(C(f"{p['contract_id']} ({p['start_date']} to {p['end_date']}, ARR {eur(p['arr_eur'])}) "
                        "is awaiting signature and is not in force.", c, f"contracts:{p['contract_id']}"))
    for o in k.get("open_renewal_opportunities", []):
        chg = o["change_vs_current_arr_pct"]
        claims.append(C(f"Renewal opportunity {o['opp_id']} ({o['stage']}) proposes ARR {eur(o['proposed_arr_eur'])}"
                        + (f", {pct(chg)} vs {k['renewal_comparison_base']}" if chg is not None else "")
                        + f". Next step: {o['next_step']}.", c, f"opp:{o['opp_id']}"))
    return claims


def usage_section(x: _Ctx) -> list[dict]:
    u, c = x.out("get_usage_trend"), x.cite("get_usage_trend")
    if not u:
        return []
    if u.get("no_usage_data"):
        return [C("No usage data is available for this client.", c)]
    claims = []
    prods = sorted(u["products"], key=lambda p: (not p["held_on_current_contract"],
                                                 -(abs(p["change_vs_last_year_pct"] or 0))))
    for p in prods[:5]:
        parts = [f"{p['product_id']}: {p['trend']}"]
        if p["change_vs_last_year_pct"] is not None:
            parts.append(f"{pct(p['change_vs_last_year_pct'])} vs same months last year ({p['recent_window']})")
        elif p.get("comparison_note"):
            parts.append(p["comparison_note"].lower())
        if p["change_vs_previous_window_pct"] is not None:
            parts.append(f"{pct(p['change_vs_previous_window_pct'])} vs the previous 3 months")
        if p["recent_utilisation_pct"] is not None:
            parts.append(f"running at {p['recent_utilisation_pct']}% of included volume")
        if not p["held_on_current_contract"]:
            parts.append("not on the contract in force")
        claims.append(C("; ".join(parts) + ".", c))
    for p in u["products"]:
        if p["months_over_included_last_12"]:
            claims.append(C(f"{p['product_id']} exceeded included volume in {p['months_over_included_last_12']} "
                            f"of the last 12 months"
                            + (f" (estimated overage {eur(p['estimated_overage_last_12_eur'])})"
                               if p["estimated_overage_last_12_eur"] else "") + ".", c))
    return claims[:6]


def support_section(x: _Ctx) -> list[dict]:
    s, c = x.out("get_support_summary"), x.cite("get_support_summary")
    if not s:
        return []
    claims = [C(f"{s['tickets_in_window']} tickets in the last {s['window_days']} days vs "
                f"{s['tickets_in_previous_window']} in the previous {s['window_days']}; "
                f"{s['p1_p2_in_window']} were P1/P2 (previously {s['p1_p2_in_previous_window']}).", c)]
    if s["by_category"]:
        top = sorted(s["by_category"].items(), key=lambda kv: -kv[1])[:3]
        claims.append(C("Main categories: " + ", ".join(f"{k} ({v})" for k, v in top) + ".", c))
    if s["avg_csat_in_window"] is not None:
        claims.append(C(f"Average CSAT {s['avg_csat_in_window']} from {s['csat_responses_in_window']} responses"
                        + (f" (previous window {s['avg_csat_previous_window']})"
                           if s["avg_csat_previous_window"] is not None else "") + ".", c))
    else:
        claims.append(C("No CSAT responses in the window, so satisfaction is unknown.", c))
    for t in s["open_tickets"][:2]:
        claims.append(C(f"Open {t['priority']} ticket {t['ticket_id']}: {t['subject']} "
                        f"(open {t['days_open']} days).", c, f"ticket:{t['ticket_id']}"))
    for t in [t for t in s["notable_tickets"] if t["priority"] == "P1"][:2]:
        claims.append(C(f"P1 {t['category']} ticket {t['ticket_id']} on {t['opened_date']}: {t['subject']}.",
                        c, f"ticket:{t['ticket_id']}"))
    return claims[:6]


def notes_section(x: _Ctx) -> list[dict]:
    n, c = x.out("get_meeting_notes"), x.cite("get_meeting_notes")
    if not n:
        return []
    if n.get("no_notes"):
        return [C("There are no meeting notes for this client, so relationship context is unknown.", c)]
    claims = []
    for note in n["notes"][:3]:
        body = [ln.strip("- ").strip() for ln in note["text"].splitlines() if ln.strip().startswith("-")]
        summary = " ".join(body[:2]) if body else note["title"]
        claims.append(C(f"{note['title']} on {note['meeting_date']} ({note['author']}"
                        + (f", over {n['stale_after_days']} days ago" if note["stale"] else "") + f"): {summary}",
                        c, f"note:{note['note_id']}"))
    return claims


def conflicts_claims(x: _Ctx) -> list[dict]:
    n, c = x.out("check_note_conflicts"), x.cite("check_note_conflicts")
    if not n:
        return []
    return [C(f"Note {k['note_id']} says {k['product_id']} usage is {k['note_says']}, but metered usage is "
              f"{k['data_trend']} ({pct(k['change_vs_last_year_pct'])} vs same months last year). "
              "Which is right?", c, f"note:{k['note_id']}") for k in n["conflicts"]]


def whitespace_section(x: _Ctx) -> list[dict]:
    w, c = x.out("get_whitespace"), x.cite("get_whitespace")
    u, cu = x.out("get_usage_trend"), x.cite("get_usage_trend")
    claims = []
    if u:
        for p in u["products"]:
            if volume_upsell_candidate(p):
                claims.append(C(f"More volume on {p['product_id']}: recent utilisation "
                                f"{p['recent_utilisation_pct'] if p['recent_utilisation_pct'] is not None else 'unknown'}% "
                                f"of included volume, over the allowance in {p['months_over_included_last_12']} "
                                "of the last 12 months.", cu))
    if w:
        for cand in [k for k in w["candidates"] if k["fit"] != "weak"][:3]:
            why = [cand["peer_adoption"]]
            if cand["related_to_held_products"]:
                why.append("often bought with " + ", ".join(cand["related_to_held_products"]))
            if cand["note_mentions"]:
                why.append("mentioned in " + ", ".join(cand["note_mentions"]))
            if cand["missing_prerequisites"]:
                why.append("requires " + ", ".join(cand["missing_prerequisites"]) + " first")
            for o in cand["crm_opportunities"]:
                why.append(f"{o['opp_id']} {o['stage']}")
            claims.append(C(f"{cand['product_name']} ({cand['product_id']}, {cand['fit']} fit, list price from "
                            f"{eur(cand['list_price_from_eur'])}): " + "; ".join(why) + ".",
                            c, f"product:{cand['product_id']}"))
        if not [k for k in w["candidates"] if k["fit"] != "weak"]:
            claims.append(C("No new product shows a strong or possible fit on current evidence.", c))
    return claims


def opps_section(x: _Ctx) -> list[dict]:
    o, c = x.out("get_opportunities"), x.cite("get_opportunities")
    if not o:
        return []
    claims = [C(f"{d['opp_id']}: {d['opp_type']} {d['product_id'] or ''} at {d['stage']}, {eur(d['amount_eur'])}, "
                f"expected close {d['expected_close_date']}" + (" (overdue)" if d["overdue"] else "")
                + f". Next step: {d['next_step']}.", c, f"opp:{d['opp_id']}") for d in o["open"]]
    claims += [C(f"{d['opp_id']}: {d['opp_type']} {d['product_id'] or ''} {d['stage']} "
                 f"({d['expected_close_date']}): {d['next_step']}.", c, f"opp:{d['opp_id']}")
               for d in o["closed_last_365_days"]]
    return claims or [C("No open or recently closed CRM opportunities.", c)]


def risk_section(x: _Ctx) -> list[dict]:
    r, c = x.out("assess_risk"), x.cite("assess_risk")
    if not r:
        return []
    claims = [C(f"Risk level {r['risk_level']} (score {r['risk_score']}; {r['rule']}).", c)]
    for s in sorted(r["signals"], key=lambda s: -s["points"]):
        claims.append(C(f"{SIGNAL_LABELS.get(s['signal'], s['signal'])}: {s['evidence']}.", c))
    if not r["signals"]:
        claims.append(C("No rule-based risk signals fired.", c))
    return claims[:7]


SECTIONS: dict[str, Callable[[_Ctx], list[dict]]] = {
    "Contract and renewal position": contract_section,
    "Usage trends": usage_section,
    "Support health": support_section,
    "Relationship context": notes_section,
    "Growth options": whitespace_section,
    "Open opportunities": opps_section,
    "Risk signals": risk_section,
}


def headline(x: _Ctx, plan: Plan) -> dict | None:
    p = x.out("get_client_profile")
    k, ck = x.out("get_contract_status"), x.cite("get_contract_status")
    if plan.trigger == "at_risk" and x.out("assess_risk"):
        r = x.out("assess_risk")
        top = sorted(r["signals"], key=lambda s: -s["points"])[:2]
        return C(f"{p['client_name']}: {r['risk_level']} risk (score {r['risk_score']})"
                 + (". Strongest signals: " + "; ".join(s["evidence"] for s in top) if top else "") + ".",
                 x.cite("assess_risk"))
    if plan.trigger == "upsell" and x.out("assess_growth"):
        g = x.out("assess_growth")
        top = sorted(g["signals"], key=lambda s: -s["points"])[:2]
        return C(f"{p['client_name']}: {g['growth_level']} growth potential (score {g['growth_score']})"
                 + (". Best leads: " + "; ".join(s["evidence"] for s in top) if top else "") + ".",
                 x.cite("assess_growth"))
    if k and k.get("current_contract"):
        cur = k["current_contract"]
        return C(f"{p['client_name']} ({p['segment']}, {p['tier']}): contract {cur['contract_id']} ends "
                 f"{cur['end_date']} ({cur['days_to_end']} days), notice deadline {cur['notice_deadline']}, "
                 f"ARR {eur(cur['arr_eur'])}.", ck, x.cite("get_client_profile"))
    if k and k.get("no_contract_in_force"):
        return C(f"{p['client_name']}: no signed contract is in force on {k['as_of']}.", ck)
    return C(f"{p['client_name']} ({p['segment']}, {p['tier']}), customer since {p['customer_since']}.",
             x.cite("get_client_profile"))


def next_steps(x: _Ctx) -> list[dict]:
    steps = []
    k, ck = x.out("get_contract_status"), x.cite("get_contract_status")
    if k and k.get("current_contract"):
        cur = k["current_contract"]
        if not cur["notice_deadline_passed"] and cur["days_to_notice_deadline"] <= 120:
            steps.append(C(f"Agree the renewal position before the notice deadline {cur['notice_deadline']}.", ck))
        elif cur["days_to_end"] <= 120:
            steps.append(C(f"Close the renewal before the contract ends on {cur['end_date']}.", ck))
    if k and k.get("pending_contracts"):
        steps.append(C(f"Get {k['pending_contracts'][0]['contract_id']} signed; service is running without a signed "
                       "contract.", ck))
    s, cs = x.out("get_support_summary"), x.cite("get_support_summary")
    if s and s["open_tickets"]:
        steps.append(C("Check status of open tickets " + ", ".join(t["ticket_id"] for t in s["open_tickets"])
                       + " before the next conversation.", cs))
    w = x.out("get_whitespace")
    if w:
        strong = [c for c in w["candidates"] if c["fit"] == "strong"][:1]
        for cand in strong:
            steps.append(C(f"Prepare a {cand['product_name']} proposal ({cand['peer_adoption']}).",
                           x.cite("get_whitespace")))
    u, cu = x.out("get_usage_trend"), x.cite("get_usage_trend")
    if u:
        for p in u["products"]:
            if volume_upsell_candidate(p):
                steps.append(C(f"Offer a larger {p['product_id']} allowance: running at "
                               f"{p['recent_utilisation_pct']}% of included volume.", cu))
                break
        for p in u["products"]:
            if p["held_on_current_contract"] and p["trend"] == "declining":
                steps.append(C(f"Ask what is driving the {p['product_id']} decline "
                               f"({pct(p['change_vs_last_year_pct'])} vs last year).", cu))
                break
    o, co = x.out("get_opportunities"), x.cite("get_opportunities")
    if o:
        for d in [d for d in o["open"] if d["overdue"]][:1]:
            steps.append(C(f"Update {d['opp_id']} in the CRM: expected close {d['expected_close_date']} has passed.",
                           co, f"opp:{d['opp_id']}"))
    return steps[:5] or [C("No urgent actions surfaced by the data; confirm priorities with the client.",
                           x.cite("get_client_profile"))]


def questions(x: _Ctx) -> list[dict]:
    qs = conflicts_claims(x)
    q, cq = x.out("check_data_quality"), x.cite("check_data_quality")
    if q:
        for i in q["issues"]:
            if i["kind"] in ("missing_months", "usage_without_contract", "usage_not_on_contract"):
                qs.append(C(f"Data check: {i['detail']}. Can you confirm with the client or billing?", cq))
                break
    n = x.out("get_meeting_notes")
    if n and n.get("notes") and n["notes"][0]["stale"]:
        qs.append(C(f"The latest meeting note is {n['most_recent_note_days_ago']} days old. Has anything changed "
                    "since?", x.cite("get_meeting_notes")))
    return qs[:4]


def write_template(plan: Plan, ev: EvidenceStore) -> dict[str, Any]:
    x = _Ctx(ev)
    sections = []
    for title in plan.sections:
        fn = SECTIONS.get(title)
        claims = fn(x) if fn else []
        if claims:
            sections.append({"title": title, "claims": claims})
    return {"headline": headline(x, plan), "sections": sections,
            "questions_for_rep": questions(x), "next_steps": next_steps(x)}
