"""Deterministic tools. Expected values are recomputed from the raw CSVs where possible
(an independent oracle), so a bug in the tool cannot also be baked into the expectation."""
from datetime import date

import pandas as pd
import pytest

from cia.data import load_dataset
from cia.tools import REGISTRY, ToolContext

AS_OF = date(2026, 11, 1)


def run(name, ctx, cid):
    return REGISTRY[name](ctx(cid))


# ---- contract ---------------------------------------------------------------

def test_contract_halden(ctx):
    o = run("get_contract_status", ctx, "C001").output
    cur = o["current_contract"]
    assert cur["contract_id"] == "K-0002"
    assert cur["arr_eur"] == 752000
    assert cur["days_to_end"] == (date(2027, 1, 31) - AS_OF).days == 91
    assert cur["notice_deadline"] == "2026-12-02"
    assert cur["notice_deadline_passed"] is False
    assert cur["auto_renew"] is True
    assert cur["arr_change_at_last_renewal_eur"] == 752000 - 692000
    assert cur["arr_change_at_last_renewal_pct"] == round(60000 / 692000 * 100, 1)
    (opp,) = o["open_renewal_opportunities"]
    assert opp["opp_id"] == "O-0001" and opp["change_vs_current_arr_pct"] == -28.0


def test_contract_products_match_lines(ctx, raw):
    cur = run("get_contract_status", ctx, "C002").output["current_contract"]
    lines = raw["contract_lines"]
    expected = set(lines[lines.contract_id == cur["contract_id"]].product_id)
    assert {p["product_id"] for p in cur["products"]} == expected
    assert sum(p["annual_fee_eur"] for p in cur["products"]) == cur["arr_eur"]


def test_no_contract_in_force_and_pending_not_counted(ctx):
    r = run("get_contract_status", ctx, "C007")
    o = r.output
    assert o["current_contract"] is None and o["no_contract_in_force"]
    assert o["last_signed_contract"]["contract_id"] == "K-0011"
    assert [p["contract_id"] for p in o["pending_contracts"]] == ["K-0045"]
    assert o["renewal_comparison_base"] == "last signed contract ARR"
    assert any("No signed contract" in w for w in o["warnings"])


def test_notice_deadline_passed(ctx):
    # Brenmoor K-0005 ends 2026-12-31 with 90 days notice -> deadline 2026-10-02, already passed
    cur = run("get_contract_status", ctx, "C003").output["current_contract"]
    assert cur["notice_deadline"] == "2026-10-02" and cur["notice_deadline_passed"]
    assert "Notice deadline has passed" in cur["renewal_mechanics"]


def test_status_label_disagreeing_with_dates_is_flagged(mini_data, cfg):
    def mutate(rows):
        rows["contracts"][0]["status"] = "active"  # ended 2025-12-31 but labelled active
    ds = load_dataset(mini_data(mutate))
    o = REGISTRY["get_contract_status"](ToolContext(ds, "C900", AS_OF, cfg)).output
    assert o["current_contract"]["contract_id"] == "K-9001"
    assert any("K-9000" in w and "disagrees" in w for w in o["warnings"])


def test_arr_not_matching_line_fees_is_flagged(mini_data, cfg):
    def mutate(rows):
        rows["contracts"][1]["arr_eur"] = "999999"
    ds = load_dataset(mini_data(mutate))
    o = REGISTRY["get_contract_status"](ToolContext(ds, "C900", AS_OF, cfg)).output
    assert any("differs from sum of line fees" in w for w in o["warnings"])


# ---- usage --------------------------------------------------------------------

def _oracle_yoy(raw, cid, pid):
    u = raw["usage_monthly"].drop_duplicates(["client_id", "product_id", "month"])
    u = u[(u.client_id == cid) & (u.product_id == pid)].set_index("month").units_used.astype(float)
    rec = u[["2026-08", "2026-09", "2026-10"]].sum()
    ly = u[["2025-08", "2025-09", "2025-10"]].sum()
    prev = u[["2026-05", "2026-06", "2026-07"]].sum()
    return round((rec - ly) / ly * 100, 1), round((rec - prev) / prev * 100, 1)


@pytest.mark.parametrize("cid,pid", [("C001", "LIVE_DATA"), ("C001", "ODDS_LIVE"), ("C002", "STREAM"),
                                     ("C003", "STREAM"), ("C009", "ODDS_PRE"), ("C011", "STREAM")])
def test_usage_changes_match_oracle(ctx, raw, cid, pid):
    p = {x["product_id"]: x for x in run("get_usage_trend", ctx, cid).output["products"]}[pid]
    yoy, qoq = _oracle_yoy(raw, cid, pid)
    assert p["change_vs_last_year_pct"] == yoy
    assert p["change_vs_previous_window_pct"] == qoq


def test_usage_trend_labels(ctx):
    p = {x["product_id"]: x for x in run("get_usage_trend", ctx, "C001").output["products"]}
    assert p["LIVE_DATA"]["trend"] == "declining"
    assert p["LIVE_DATA"]["trend_basis"] == "vs same months last year"
    q = {x["product_id"]: x for x in run("get_usage_trend", ctx, "C002").output["products"]}
    assert q["STREAM"]["trend"] == "growing"


def test_overage_matches_oracle(ctx, raw):
    p = {x["product_id"]: x for x in run("get_usage_trend", ctx, "C002").output["products"]}["STREAM"]
    u = raw["usage_monthly"]
    u = u[(u.client_id == "C002") & (u.product_id == "STREAM") & (u.month >= "2025-11")]
    lines = raw["contract_lines"]
    rate = float(lines[(lines.contract_id == "K-0004") & (lines.product_id == "STREAM")]
                 .overage_rate_eur_per_unit.iloc[0])
    over = [(float(a) - float(b)) for a, b in zip(u.units_used, u.included_units) if float(a) > float(b)]
    assert p["months_over_included_last_12"] == len(over)
    assert p["estimated_overage_last_12_eur"] == round(sum(over) * rate)


def test_missing_month_is_unknown_not_zero(ctx):
    o = run("get_usage_trend", ctx, "C005").output
    for p in o["products"]:
        assert p["missing_months"] == ["2026-03"]
        assert all(m["month"] != "2026-03" for m in p["monthly"])


def test_missing_month_inside_window_blocks_comparison(mini_data, cfg):
    def mutate(rows):
        rows["usage_monthly"] = [r for r in rows["usage_monthly"] if r["month"] != "2026-09"]
    ds = load_dataset(mini_data(mutate))
    (p,) = REGISTRY["get_usage_trend"](ToolContext(ds, "C900", AS_OF, cfg)).output["products"]
    assert p["missing_months"] == ["2026-09"]
    assert p["recent_total"] is None and p["change_vs_last_year_pct"] is None
    assert p["trend"] == "unknown"


def test_short_history_has_no_yoy(ctx):
    (p,) = run("get_usage_trend", ctx, "C004").output["products"]
    assert p["months_of_data"] == 2
    assert p["change_vs_last_year_pct"] is None
    assert "Not enough history" in p["comparison_note"]


def test_usage_never_sums_across_products(ctx):
    o = run("get_usage_trend", ctx, "C001").output
    assert "total" not in " ".join(k for k in o if k != "products")
    assert "never add usage across products" in o["note"]


def test_usage_cites_usage_rows(ctx):
    r = run("get_usage_trend", ctx, "C001")
    assert any(s.startswith("usage:U-") for s in r.source_ids)


# ---- support -----------------------------------------------------------------

def test_support_counts_match_oracle(ctx, raw):
    t = raw["support_tickets"].drop_duplicates("ticket_id")
    t = t[t.client_id == "C001"]
    rec = t[(t.opened_date >= "2026-05-05") & (t.opened_date < "2026-11-01")]
    o = run("get_support_summary", ctx, "C001").output
    assert o["window_start"] == "2026-05-05"
    assert o["tickets_in_window"] == len(rec)
    assert o["p1_p2_in_window"] == rec.priority.isin(["P1", "P2"]).sum()
    cs = pd.to_numeric(rec.csat_score.replace("", None)).dropna()
    assert o["avg_csat_in_window"] == round(cs.mean(), 1)
    assert {x["ticket_id"] for x in o["open_tickets"]} == set(t[t.status == "open"].ticket_id)


def test_duplicate_ticket_counted_once(ctx, raw):
    o = run("get_support_summary", ctx, "C010").output
    t = raw["support_tickets"]
    t = t[(t.client_id == "C010") & (t.opened_date >= "2026-05-05")]
    assert o["tickets_in_window"] == len(t) - 1  # T-0281 appears twice in the raw file


# ---- whitespace --------------------------------------------------------------

def test_whitespace_excludes_held_and_counts_peers(ctx, raw, ds):
    o = run("get_whitespace", ctx, "C002").output
    held = set(o["held_products"])
    assert held and not held & {c["product_id"] for c in o["candidates"]}
    clients = raw["clients"]
    peers = set(clients[(clients.segment == "Broadcaster") & (clients.client_id != "C002")].client_id)
    k = ds["contracts"]
    live = k[(k.signed_date != "") & (k.start_date <= "2026-11-01") & (k.end_date >= "2026-11-01")]
    lines = ds["contract_lines"].merge(live[["contract_id", "client_id"]], on="contract_id")
    for c in o["candidates"]:
        expected = len(set(lines[lines.product_id == c["product_id"]].client_id) & peers)
        assert c["peer_holders"] == expected and c["peer_count"] == len(peers)


def test_whitespace_uses_notes_and_lost_opps(ctx):
    c = {x["product_id"]: x for x in run("get_whitespace", ctx, "C002").output["candidates"]}
    assert "N-005" in c["WIDGETS"]["note_mentions"]
    assert any(o["stage"] == "Closed Lost" for o in c["FAN_INSIGHTS"]["crm_opportunities"])


def test_whitespace_prerequisite(mini_data, cfg):
    ds = load_dataset(mini_data(lambda rows: rows["contract_lines"].__setitem__(1, {
        **rows["contract_lines"][1], "product_id": "STREAM"})))
    c = {x["product_id"]: x for x in
         REGISTRY["get_whitespace"](ToolContext(ds, "C900", AS_OF, cfg)).output["candidates"]}
    assert c["ODDS_LIVE"]["prerequisites"] == ["LIVE_DATA"]
    assert c["ODDS_LIVE"]["missing_prerequisites"] == ["LIVE_DATA"]


# ---- notes / opps ------------------------------------------------------------

def test_notes_sorted_newest_first_with_age(ctx):
    o = run("get_meeting_notes", ctx, "C001").output
    assert [n["note_id"] for n in o["notes"]] == ["N-003", "N-002", "N-001"]
    assert o["notes"][0]["days_ago"] == (AS_OF - date(2026, 10, 7)).days
    assert o["notes"][2]["stale"] is True


def test_client_without_notes(ctx):
    o = run("get_meeting_notes", ctx, "C004").output
    assert o["no_notes"] and o["note_count"] == 0


def test_opportunities_split_and_overdue(ctx):
    o = run("get_opportunities", ctx, "C007").output
    (d,) = o["open"]
    assert d["opp_id"] == "O-0005" and d["overdue"] is True


# ---- quality / conflicts / risk ----------------------------------------------

def kinds(o):
    return {i["kind"] for i in o["issues"]}


@pytest.mark.parametrize("cid,expected_kinds,confidence", [
    ("C005", {"missing_months"}, "low"),
    ("C006", {"duplicate_row"}, None),
    ("C007", {"usage_without_contract", "contract", "stale_crm"}, "low"),
    ("C004", {"short_history", "no_notes"}, "medium"),
])
def test_data_quality_detects_known_issues(ctx, cid, expected_kinds, confidence):
    o = run("check_data_quality", ctx, cid).output
    assert expected_kinds <= kinds(o)
    if confidence:
        assert o["confidence"] == confidence


def test_clean_client_has_high_confidence(ctx):
    assert run("check_data_quality", ctx, "C002").output["confidence"] == "high"


def test_note_conflict_detected_for_brenmoor(ctx):
    o = run("check_note_conflicts", ctx, "C003").output
    (c,) = o["conflicts"]
    assert c["note_id"] == "N-006" and c["product_id"] == "STREAM"
    assert c["note_says"] == "up" and c["data_trend"] == "declining"


def test_no_false_conflicts_where_data_agrees(ctx):
    for cid in ["C002", "C011", "C009"]:
        assert run("check_note_conflicts", ctx, cid).output["conflicts"] == [], cid


def test_note_conflict_synthetic(mini_data, cfg):
    def mutate(rows):  # usage falls 50% in the last 3 months; note says it's up
        for r in rows["usage_monthly"]:
            if r["month"] >= "2026-08":
                r["units_used"] = "500"
    ds = load_dataset(mini_data(mutate))
    o = REGISTRY["check_note_conflicts"](ToolContext(ds, "C900", AS_OF, cfg)).output
    assert [c["product_id"] for c in o["conflicts"]] == ["LIVE_DATA"]


def test_risk_ranks_halden_high_and_explains(ctx):
    o = run("assess_risk", ctx, "C001").output
    assert o["risk_level"] == "high"
    assert o["risk_score"] == sum(s["points"] for s in o["signals"])
    assert {"usage_decline_major", "arr_reduction_proposed", "risk_language_in_notes"} <= \
        {s["signal"] for s in o["signals"]}


def test_growing_client_is_not_high_risk(ctx):
    assert run("assess_risk", ctx, "C002").output["risk_level"] != "high"


def test_growth_does_not_recommend_volume_on_declining_product(ctx):
    sig = run("assess_growth", ctx, "C001").output["signals"]
    assert not [s for s in sig if s["signal"] in ("high_utilisation", "repeated_overage")
                and "ODDS_LIVE" in s["evidence"]]


# ---- all tools, all clients ----------------------------------------------------

def test_every_tool_runs_for_every_client_and_is_json_safe(ds, ctx):
    import json
    for cid in ds["clients"].client_id:
        for name, fn in REGISTRY.items():
            r = fn(ctx(cid))
            json.dumps(r.output)
            assert r.tool == name
            assert all(":" in s for s in r.source_ids)


def test_tools_are_deterministic(ctx):
    for name, fn in REGISTRY.items():
        assert fn(ctx("C001")).output == fn(ctx("C001")).output, name
