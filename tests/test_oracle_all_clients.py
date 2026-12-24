"""Independent oracle for every client: recompute the key figures straight from the raw CSV files
(plain pandas, none of the project's code) and compare them with what the tools report.

This is the "numbers are right" requirement tested across all 25 clients, not a few examples.
The oracle re-implements the rules from data/starter_pack/data_dictionary.md on its own:
contract in force = signed and dates cover the as-of date; last complete month = 2026-10;
3-month window vs the same months last year and vs the previous 3 months; a missing month makes
a comparison unknown; support window = 180 days before the as-of date.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd
import pytest

from cia.tools import REGISTRY

AS_OF = date(2026, 11, 1)
RECENT = ["2026-08", "2026-09", "2026-10"]
LAST_YEAR = ["2025-08", "2025-09", "2025-10"]
PREVIOUS = ["2026-05", "2026-06", "2026-07"]
LAST_12 = [str(p) for p in pd.period_range("2025-11", "2026-10", freq="M")]

CLIENTS = [f"C{i:03d}" for i in range(1, 26)]


def r1(x: float) -> float:
    return float(Decimal(str(x)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def close(a, b, tol=0.051):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


# ---- the oracle ------------------------------------------------------------------------------

def contract_in_force(raw, cid):
    k = raw["contracts"].drop_duplicates("contract_id")
    k = k[(k.client_id == cid) & (k.signed_date != "")]
    k = k[(k.start_date <= AS_OF.isoformat()) & (k.end_date >= AS_OF.isoformat())]
    return None if k.empty else k.sort_values("start_date").iloc[-1]


def usage_series(raw, cid, pid):
    u = raw["usage_monthly"].drop_duplicates(["client_id", "product_id", "month"])
    u = u[(u.client_id == cid) & (u.product_id == pid)]
    return {r.month: (float(r.units_used), float(r.included_units) if r.included_units else None)
            for r in u.itertuples()}


def pct(a, b):
    return None if not b else r1((a - b) / b * 100)


def window(series, months):
    if any(m not in series for m in months):
        return None
    return sum(series[m][0] for m in months)


# ---- contract ------------------------------------------------------------------------------

@pytest.mark.parametrize("cid", CLIENTS)
def test_contract_matches_oracle(ctx, raw, cid):
    o = REGISTRY["get_contract_status"](ctx(cid)).output
    k = contract_in_force(raw, cid)
    cur = o["current_contract"]
    if k is None:
        assert cur is None, f"{cid}: tool reports a contract in force but none is signed and dated"
        return
    end = date.fromisoformat(k.end_date)
    assert cur["contract_id"] == k.contract_id
    assert cur["arr_eur"] == int(k.arr_eur)
    assert cur["days_to_end"] == (end - AS_OF).days
    assert cur["notice_deadline"] == (end - timedelta(days=int(k.notice_period_days))).isoformat()
    lines = raw["contract_lines"]
    held = set(lines[lines.contract_id == k.contract_id].product_id)
    assert {p["product_id"] for p in cur["products"]} == held


# ---- usage ---------------------------------------------------------------------------------

@pytest.mark.parametrize("cid", CLIENTS)
def test_usage_matches_oracle_for_every_product(ctx, raw, cid):
    o = REGISTRY["get_usage_trend"](ctx(cid)).output
    u = raw["usage_monthly"]
    used = set(u[u.client_id == cid].product_id)
    assert {p["product_id"] for p in o["products"]} >= used, f"{cid}: a product with usage is missing"
    for p in o["products"]:
        s = usage_series(raw, cid, p["product_id"])
        rec, ly, prev = window(s, RECENT), window(s, LAST_YEAR), window(s, PREVIOUS)
        where = f"{cid} {p['product_id']}"
        assert p["months_of_data"] == len(s), where
        if rec is None:
            assert p["change_vs_last_year_pct"] is None and p["change_vs_previous_window_pct"] is None, where
            continue
        assert close(p["recent_total"], rec, 0.001), where
        if ly is None:
            assert p["change_vs_last_year_pct"] is None, f"{where}: YoY needs all of last year's months"
        else:
            assert close(p["change_vs_last_year_pct"], pct(rec, ly)), where
        if prev is not None:
            assert close(p["change_vs_previous_window_pct"], pct(rec, prev)), where
        inc = [s[m][1] for m in RECENT]
        if all(inc):
            assert close(p["recent_utilisation_pct"], r1(rec / sum(inc) * 100)), where


@pytest.mark.parametrize("cid", CLIENTS)
def test_overage_matches_oracle(ctx, raw, cid):
    k = contract_in_force(raw, cid)
    if k is None:
        pytest.skip("no contract in force: no overage rate applies")
    lines = raw["contract_lines"]
    lines = lines[lines.contract_id == k.contract_id]
    o = {p["product_id"]: p for p in REGISTRY["get_usage_trend"](ctx(cid)).output["products"]}
    for ln in lines.itertuples():
        s = usage_series(raw, cid, ln.product_id)
        over = [s[m][0] - s[m][1] for m in LAST_12 if m in s and s[m][1] and s[m][0] > s[m][1]]
        p = o[ln.product_id]
        assert p["months_over_included_last_12"] == len(over), f"{cid} {ln.product_id}"
        assert abs(p["estimated_overage_last_12_eur"] - sum(over) * float(ln.overage_rate_eur_per_unit)) <= 1


@pytest.mark.parametrize("cid", CLIENTS)
def test_missing_months_reported_exactly(ctx, raw, cid):
    """Every gap inside a product's history is listed, and nothing else is."""
    for p in REGISTRY["get_usage_trend"](ctx(cid)).output["products"]:
        s = usage_series(raw, cid, p["product_id"])
        if not s:
            continue
        span = [str(x) for x in pd.period_range(min(s), max(s), freq="M")]
        assert sorted(p["missing_months"]) == [m for m in span if m not in s], f"{cid} {p['product_id']}"


# ---- support -------------------------------------------------------------------------------

@pytest.mark.parametrize("cid", CLIENTS)
def test_support_matches_oracle(ctx, raw, cid):
    o = REGISTRY["get_support_summary"](ctx(cid)).output
    t = raw["support_tickets"].drop_duplicates("ticket_id")
    t = t[t.client_id == cid]
    start = AS_OF - timedelta(days=180)
    prev_start = start - timedelta(days=180)
    rec = t[(t.opened_date >= start.isoformat()) & (t.opened_date < AS_OF.isoformat())]
    prev = t[(t.opened_date >= prev_start.isoformat()) & (t.opened_date < start.isoformat())]
    assert o["tickets_in_window"] == len(rec)
    assert o["tickets_in_previous_window"] == len(prev)
    assert o["p1_p2_in_window"] == int(rec.priority.isin(["P1", "P2"]).sum())
    cs = pd.to_numeric(rec.csat_score.replace("", None)).dropna()
    if len(cs):
        assert close(o["avg_csat_in_window"], r1(cs.mean()))
        assert o["csat_responses_in_window"] == len(cs)
    else:
        assert o["avg_csat_in_window"] is None
    assert {x["ticket_id"] for x in o["open_tickets"]} == set(t[t.status == "open"].ticket_id)


# ---- CRM -----------------------------------------------------------------------------------

@pytest.mark.parametrize("cid", CLIENTS)
def test_opportunities_match_oracle(ctx, raw, cid):
    o = REGISTRY["get_opportunities"](ctx(cid)).output
    opp = raw["crm_opportunities"].drop_duplicates("opp_id")
    opp = opp[(opp.client_id == cid) & ~opp.stage.str.startswith("Closed")]
    assert {x["opp_id"] for x in o["open"]} == set(opp.opp_id)
    assert o["open_pipeline_eur"] == sum(int(a) for a in opp.amount_eur if a)


@pytest.mark.parametrize("cid", CLIENTS)
def test_meeting_notes_match_oracle(ctx, raw, cid):
    o = REGISTRY["get_meeting_notes"](ctx(cid)).output
    n = raw["meeting_notes_index"]
    assert {x["note_id"] for x in o["notes"]} == set(n[n.client_id == cid].note_id)
