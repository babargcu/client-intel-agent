"""White-space: products the client does not hold, with evidence for fit."""
from __future__ import annotations

import re

import pandas as pd

from .base import ToolContext, ToolResult, sid, tool, rnd
from .usage import _held_products


def _active_holdings(ctx: ToolContext) -> pd.DataFrame:
    k = ctx.ds["contracts"]
    asof = ctx.as_of.isoformat()
    live = k[(k.signed_date != "") & (k.start_date <= asof) & (k.end_date >= asof)]
    lines = ctx.ds["contract_lines"]
    return lines.merge(live[["contract_id", "client_id"]], on="contract_id")


def _prereqs(products: pd.DataFrame) -> dict[str, list[str]]:
    """Parse 'Requires the <product name>' from descriptions."""
    name_to_id = {r.product_name.lower(): r.product_id for _, r in products.iterrows()}
    out: dict[str, list[str]] = {}
    for _, r in products.iterrows():
        for m in re.finditer(r"[Rr]equires the ([^.]+)", r.description):
            pid = name_to_id.get(m.group(1).strip().lower())
            if pid:
                out.setdefault(r.product_id, []).append(pid)
    return out


@tool("get_whitespace",
      "Products the client does not hold, with fit signals: segment peers holding it, typical segment, "
      "related to held products, prerequisites met, CRM history, tickets and note mentions.")
def get_whitespace(ctx: ToolContext) -> ToolResult:
    ds = ctx.ds
    products = ds["products"]
    clients = ds["clients"]
    me = clients[clients.client_id == ctx.client_id].iloc[0]
    held = _held_products(ctx)
    hold = _active_holdings(ctx)
    peers = clients[(clients.segment == me.segment) & (clients.client_id != ctx.client_id)]
    peer_ids = set(peers.client_id)
    prereq = _prereqs(products)
    opps = ds["crm_opportunities"]
    opps = opps[opps.client_id == ctx.client_id]
    tickets = ds["support_tickets"]
    tickets = tickets[tickets.client_id == ctx.client_id]
    idx = ds["meeting_notes_index"]
    note_ids = list(idx[idx.client_id == ctx.client_id].note_id)
    keywords = ctx.config.get("product_keywords", {})
    weights = ctx.config.get("whitespace", {}).get("weights", {})
    src = [sid("client", ctx.client_id)]

    candidates = []
    for _, p in products.iterrows():
        pid = p.product_id
        if pid in held:
            continue
        holders = set(hold[hold.product_id == pid].client_id) & peer_ids
        typical = [s.strip() for s in p.typical_segments.split(";") if s.strip()]
        related_to_held = sorted({x for x in held if x in p.often_bought_with.split(";")} |
                                 {h for h in held if pid in products.set_index("product_id").loc[h, "often_bought_with"].split(";")})
        needs = prereq.get(pid, [])
        missing_prereq = [x for x in needs if x not in held]
        p_opps = opps[opps.product_id == pid]
        p_tix = tickets[tickets.product_id == pid]
        mentions = []
        for nid in note_ids:
            text = ds.notes_text.get(nid, "").lower()
            if any(k.lower() in text for k in keywords.get(pid, [])):
                mentions.append(nid)
        signals = {
            "peer_adoption": f"{len(holders)} of {len(peer_ids)} {me.segment} peers hold it",
            "peer_holders": len(holders), "peer_count": len(peer_ids),
            "peer_adoption_pct": rnd(len(holders) / len(peer_ids) * 100) if peer_ids else None,
            "typical_for_segment": me.segment in typical,
            "related_to_held_products": related_to_held,
            "prerequisites": needs, "missing_prerequisites": missing_prereq,
            "crm_opportunities": [{"opp_id": r.opp_id, "stage": r.stage, "opp_type": r.opp_type,
                                   "amount_eur": None if pd.isna(r.amount_eur) else int(r.amount_eur),
                                   "next_step": r.next_step} for _, r in p_opps.iterrows()],
            "tickets_about_product": [{"ticket_id": r.ticket_id, "category": r.category, "subject": r.subject}
                                      for _, r in p_tix.iterrows()],
            "note_mentions": mentions,
        }
        score = 0.0
        score += weights.get("typical_for_segment", 2) * signals["typical_for_segment"]
        score += weights.get("peer_adoption", 3) * ((signals["peer_adoption_pct"] or 0) / 100)
        score += weights.get("related", 1) * min(len(related_to_held), 2)
        score += weights.get("note_mention", 2) * bool(mentions)
        score += weights.get("ticket_interest", 1) * bool(len(p_tix))
        if any(o["stage"] not in ("Closed Won", "Closed Lost") for o in signals["crm_opportunities"]):
            score += weights.get("open_opp", 2)
        if any(o["stage"] == "Closed Lost" for o in signals["crm_opportunities"]):
            score += weights.get("lost_opp", -1)
        if missing_prereq:
            score += weights.get("missing_prereq", -2)
        if not signals["typical_for_segment"] and not holders:
            score += weights.get("no_fit", -3)
        fit = "strong" if score >= 5 else "possible" if score >= 2.5 else "weak"
        src.append(sid("product", pid))
        src += [sid("opp", o["opp_id"]) for o in signals["crm_opportunities"]]
        src += [sid("ticket", t["ticket_id"]) for t in signals["tickets_about_product"]]
        src += [sid("note", n) for n in mentions]
        candidates.append({"product_id": pid, "product_name": p.product_name, "list_price_from_eur":
                           int(p.list_price_from_eur), "fit": fit, "fit_score": rnd(score, 2), **signals})
    candidates.sort(key=lambda c: -c["fit_score"])
    out = {"segment": me.segment, "held_products": sorted(held), "candidates": candidates,
           "scoring_note": "Fit score is a transparent heuristic (weights in config); signals matter more than the score."}
    if not held:
        out["warning"] = "Client holds no products under a contract in force; white-space is indicative only."
    return ToolResult("get_whitespace", {"client_id": ctx.client_id}, out, sorted(set(src)))
