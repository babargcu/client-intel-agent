"""Client profile and contract / renewal position."""
from __future__ import annotations

from datetime import timedelta

from ..data import parse_date
from .base import ToolContext, ToolResult, pct_change, sid, tool, rnd


@tool("get_client_profile", "Segment, country, owner, tier, customer since.")
def get_client_profile(ctx: ToolContext) -> ToolResult:
    c = ctx.ds["clients"]
    row = c[c.client_id == ctx.client_id].iloc[0]
    since = parse_date(row.customer_since)
    years = rnd((ctx.as_of - since).days / 365.25) if since else None
    out = {
        "client_id": row.client_id, "client_name": row.client_name, "segment": row.segment,
        "country": row.country, "account_owner": row.account_owner, "tier": row.tier,
        "customer_since": row.customer_since, "years_as_customer": years,
    }
    return ToolResult("get_client_profile", {"client_id": ctx.client_id}, out,
                      [sid("client", ctx.client_id)])


def _signed(k) -> bool:
    return bool(k.signed_date) and k.status != "pending_signature"


@tool("get_contract_status",
      "Contract in force (by dates and signature, not the status label), products, ARR, end date, "
      "days to end, notice deadline, auto-renew, pending contracts, ARR change at last renewal, "
      "open renewal opportunity vs current ARR.")
def get_contract_status(ctx: ToolContext) -> ToolResult:
    ds, cid, as_of = ctx.ds, ctx.client_id, ctx.as_of
    k = ds["contracts"]
    k = k[k.client_id == cid].sort_values("start_date")
    lines = ds["contract_lines"]
    src: list[str] = []
    warnings: list[str] = []

    signed = [r for _, r in k.iterrows() if _signed(r)]
    pending = [r for _, r in k.iterrows() if r.status == "pending_signature"]
    in_force = None
    for r in signed:
        s, e = parse_date(r.start_date), parse_date(r.end_date)
        if s and e and s <= as_of <= e:
            in_force = r
    for r in signed:
        s, e = parse_date(r.start_date), parse_date(r.end_date)
        computed = "active" if (s and e and s <= as_of <= e) else ("expired" if e and e < as_of else "future")
        if r.status != computed:
            warnings.append(f"Contract {r.contract_id} status label '{r.status}' disagrees with its dates "
                            f"(computed '{computed}' as of {as_of.isoformat()}).")
            src.append(sid("contracts", r.contract_id))

    def contract_dict(r):
        ls = lines[lines.contract_id == r.contract_id]
        src.append(sid("contracts", r.contract_id))
        src.extend(sid("line", x) for x in ls.line_id)
        prods = [{"product_id": x.product_id, "line_id": x.line_id,
                  "annual_fee_eur": int(x.annual_fee_eur) if x.annual_fee_eur is not None else None,
                  "included_units_monthly": int(x.included_units_monthly) if x.included_units_monthly is not None else None,
                  "overage_rate_eur_per_unit": float(x.overage_rate_eur_per_unit)}
                 for _, x in ls.iterrows()]
        line_sum = sum(p["annual_fee_eur"] or 0 for p in prods)
        arr = int(r.arr_eur) if r.arr_eur is not None else None
        if arr is not None and prods and line_sum != arr:
            warnings.append(f"Contract {r.contract_id} ARR {arr} differs from sum of line fees {line_sum}.")
        return {"contract_id": r.contract_id, "contract_type": r.contract_type, "status_label": r.status,
                "start_date": r.start_date, "end_date": r.end_date, "term_months": int(r.term_months),
                "auto_renew": r.auto_renew == "Y", "notice_period_days": int(r.notice_period_days),
                "arr_eur": arr, "signed_date": r.signed_date or None, "products": prods}

    out: dict = {"as_of": as_of.isoformat()}
    current = None
    if in_force is not None:
        current = contract_dict(in_force)
        end = parse_date(in_force.end_date)
        notice = end - timedelta(days=int(in_force.notice_period_days))
        current.update({
            "days_to_end": (end - as_of).days,
            "notice_deadline": notice.isoformat(),
            "days_to_notice_deadline": (notice - as_of).days,
            "notice_deadline_passed": notice < as_of,
        })
        if in_force.auto_renew == "Y":
            current["renewal_mechanics"] = ("Auto-renews for the same term unless notice is given by the notice "
                                            "deadline." + (" Notice deadline has passed, so it will auto-renew "
                                                           "unless renegotiated by agreement." if notice < as_of else ""))
        else:
            current["renewal_mechanics"] = ("Does not auto-renew: ends on the end date unless a renewal is signed."
                                            + (" Notice deadline has passed." if notice < as_of else ""))
        # previous contract
        prev = [r for r in signed if r.end_date < in_force.start_date]
        if prev:
            p = prev[-1]
            src.append(sid("contracts", p.contract_id))
            current["previous_contract"] = {"contract_id": p.contract_id, "arr_eur": int(p.arr_eur),
                                            "end_date": p.end_date}
            current["arr_change_at_last_renewal_eur"] = int(in_force.arr_eur) - int(p.arr_eur)
            current["arr_change_at_last_renewal_pct"] = pct_change(int(in_force.arr_eur), int(p.arr_eur))
    else:
        last = signed[-1] if signed else None
        out["no_contract_in_force"] = True
        if last is not None:
            out["last_signed_contract"] = contract_dict(last)
            e = parse_date(last.end_date)
            out["days_since_last_contract_ended"] = (as_of - e).days if e and e < as_of else None
        warnings.append("No signed contract is in force on the as-of date.")
    out["current_contract"] = current
    out["pending_contracts"] = [contract_dict(r) for r in pending]
    if pending:
        warnings.append("There is a contract awaiting signature; it is not in force until signed.")

    # open renewal opportunity vs current ARR
    o = ds["crm_opportunities"]
    ren = o[(o.client_id == cid) & (o.opp_type == "renewal") & (~o.stage.str.startswith("Closed"))]
    base_arr = (current or out.get("last_signed_contract") or {}).get("arr_eur")
    out["renewal_comparison_base"] = "current contract ARR" if current else "last signed contract ARR"
    out["open_renewal_opportunities"] = []
    for _, r in ren.iterrows():
        src.append(sid("opp", r.opp_id))
        amt = int(r.amount_eur) if r.amount_eur is not None else None
        out["open_renewal_opportunities"].append({
            "opp_id": r.opp_id, "stage": r.stage, "proposed_arr_eur": amt,
            "expected_close_date": r.expected_close_date, "next_step": r.next_step,
            "change_vs_current_arr_eur": (amt - base_arr) if (amt is not None and base_arr) else None,
            "change_vs_current_arr_pct": pct_change(amt, base_arr),
        })
    out["warnings"] = warnings
    return ToolResult("get_contract_status", {"client_id": cid, "as_of": as_of.isoformat()}, out,
                      sorted(set(src)))
