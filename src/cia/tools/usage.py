"""Usage trends per product.

Comparisons use the last N complete months vs the same months a year earlier
(seasonality-safe) and vs the preceding N months. A month with no row is
*unknown*, not zero: windows with missing months are reported as incomplete and
their change is not computed.
"""
from __future__ import annotations

from ..data import month_range, shift_month
from .base import ToolContext, ToolResult, pct_change, r1, sid, tool, rnd


def _held_products(ctx: ToolContext) -> set[str]:
    k = ctx.ds["contracts"]
    k = k[(k.client_id == ctx.client_id) & (k.signed_date != "")]
    asof = ctx.as_of.isoformat()
    live = k[(k.start_date <= asof) & (k.end_date >= asof)]
    lines = ctx.ds["contract_lines"]
    return set(lines[lines.contract_id.isin(live.contract_id)].product_id)


def _window(series: dict[str, dict], months: list[str]):
    present = [m for m in months if m in series]
    missing = [m for m in months if m not in series]
    total = sum(series[m]["units"] for m in present) if present else None
    return total, missing, [series[m]["usage_id"] for m in present]


@tool("get_usage_trend",
      "Monthly usage per product: recent window vs same months last year and vs previous window, "
      "utilisation vs included volume, months over included volume, estimated overage, data gaps.")
def get_usage_trend(ctx: ToolContext) -> ToolResult:
    cfg = ctx.config.get("usage", {})
    win = int(cfg.get("window_months", 3))
    grow, decl = float(cfg.get("growth_threshold_pct", 10)), float(cfg.get("decline_threshold_pct", -10))
    hi_util = float(cfg.get("high_utilisation_pct", 90))

    u = ctx.ds["usage_monthly"]
    u = u[u.client_id == ctx.client_id]
    lines = ctx.ds["contract_lines"]
    products = ctx.ds["products"].set_index("product_id")
    held = _held_products(ctx)
    last_month = shift_month(ctx.as_of.strftime("%Y-%m"), -1)  # last complete month
    recent = month_range(shift_month(last_month, -(win - 1)), last_month)
    prev = [shift_month(m, -win) for m in recent]
    yoy = [shift_month(m, -12) for m in recent]
    last12 = month_range(shift_month(last_month, -11), last_month)

    src: list[str] = []
    per_product = []
    for pid, g in u.groupby("product_id"):
        g = g.sort_values("month")
        series = {r.month: {"units": float(r.units_used), "included": None if r.included_units != r.included_units
                            else float(r.included_units), "usage_id": r.usage_id} for _, r in g.iterrows()}
        first, last = g.month.min(), g.month.max()
        expected = month_range(first, min(last_month, max(last, last_month)))
        missing_all = [m for m in expected if m not in series]
        rec_t, rec_miss, rec_ids = _window(series, recent)
        prv_t, prv_miss, prv_ids = _window(series, prev)
        yoy_t, yoy_miss, yoy_ids = _window(series, yoy)
        ids = rec_ids + prv_ids + yoy_ids
        p = {"product_id": pid, "usage_unit": products.loc[pid, "usage_unit"] if pid in products.index else None,
             "held_on_current_contract": pid in held,
             "first_month": first, "last_month": last, "months_of_data": len(series),
             "recent_window": f"{recent[0]} to {recent[-1]}",
             "recent_total": r1(rec_t) if not rec_miss else None,
             "recent_monthly_avg": r1(rec_t / len(recent)) if rec_t is not None and not rec_miss else None,
             "same_window_last_year_total": r1(yoy_t) if not yoy_miss else None,
             "previous_window_total": r1(prv_t) if not prv_miss else None,
             "change_vs_last_year_pct": pct_change(rec_t, yoy_t) if not (rec_miss or yoy_miss) else None,
             "change_vs_previous_window_pct": pct_change(rec_t, prv_t) if not (rec_miss or prv_miss) else None,
             "missing_months": missing_all,
             "monthly": [{"month": m, "units_used": series[m]["units"], "included_units": series[m]["included"],
                          "usage_id": series[m]["usage_id"]} for m in sorted(series)][-24:]}
        if rec_miss or yoy_miss:
            p["comparison_note"] = ("Not enough history for a year-on-year comparison"
                                    if len(series) < 15 else "Window has missing months; change not computed")
        # trend label (prefer YoY: seasonality-safe)
        chg = p["change_vs_last_year_pct"]
        basis = "vs same months last year"
        if chg is None:
            chg, basis = p["change_vs_previous_window_pct"], "vs previous window"
        p["trend"] = ("unknown" if chg is None else "growing" if chg >= grow else "declining" if chg <= decl else "stable")
        p["trend_basis"] = basis if chg is not None else None

        # utilisation & overage (last 12 months with known included volume)
        over_months, overage_eur, util = [], 0.0, []
        unc = []
        for m in last12:
            if m not in series:
                continue
            inc = series[m]["included"]
            if inc is None:
                unc.append(m)
                continue
            if inc > 0:
                util.append(series[m]["units"] / inc * 100)
            if series[m]["units"] > inc:
                over_months.append(m)
                ids.append(series[m]["usage_id"])
        rate = None
        if pid in held:
            ln = lines[(lines.product_id == pid)]
            k = ctx.ds["contracts"]
            ln = ln[ln.contract_id.isin(k[(k.client_id == ctx.client_id)].contract_id)]
            asof = ctx.as_of.isoformat()
            live = k[(k.client_id == ctx.client_id) & (k.start_date <= asof) & (k.end_date >= asof) & (k.signed_date != "")]
            ln = ln[ln.contract_id.isin(live.contract_id)]
            if len(ln):
                rate = float(ln.iloc[0].overage_rate_eur_per_unit)
                src.append(sid("line", ln.iloc[0].line_id))
        if rate is not None:
            for m in over_months:
                overage_eur += (series[m]["units"] - series[m]["included"]) * rate
        rec_util = [series[m]["units"] / series[m]["included"] * 100 for m in recent
                    if m in series and series[m]["included"]]
        p.update({
            "recent_utilisation_pct": r1(sum(rec_util) / len(rec_util)) if len(rec_util) == len(recent) else None,
            "months_over_included_last_12": len(over_months),
            "months_over_included_list": over_months,
            "estimated_overage_last_12_eur": int(rnd(overage_eur, 0)) if rate is not None else None,
            "months_without_contract_volume": unc,
        })
        p["high_utilisation"] = bool(p["recent_utilisation_pct"] and p["recent_utilisation_pct"] >= hi_util)
        src.extend(sid("usage", i) for i in ids)
        per_product.append(p)

    out = {"as_of": ctx.as_of.isoformat(), "last_complete_month": last_month, "window_months": win,
           "overage_lookback_months": 12,
           "products": per_product,
           "note": "Units differ by product; never add usage across products."}
    if not per_product:
        out["no_usage_data"] = True
    return ToolResult("get_usage_trend", {"client_id": ctx.client_id, "as_of": ctx.as_of.isoformat()}, out,
                      sorted(set(src)))
