"""Portfolio view: rank all clients by renewal risk and growth potential (deterministic)."""
from __future__ import annotations

from datetime import date
from typing import Any

from .data import load_dataset
from .tools import REGISTRY, ToolContext


def portfolio_rows(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    ds = load_dataset()
    as_of = date.fromisoformat(str(cfg.get("as_of", "2026-11-01")))
    rows = []
    for _, c in ds["clients"].iterrows():
        ctx = ToolContext(ds, c.client_id, as_of, cfg)
        risk = REGISTRY["assess_risk"](ctx).output
        growth = REGISTRY["assess_growth"](ctx).output
        k = REGISTRY["get_contract_status"](ctx).output
        cur = k.get("current_contract") or {}
        q = REGISTRY["check_data_quality"](ctx).output
        rows.append({"client_id": c.client_id, "client_name": c.client_name, "tier": c.tier,
                     "arr_eur": cur.get("arr_eur"), "end_date": cur.get("end_date"),
                     "risk_score": risk["risk_score"], "risk_level": risk["risk_level"],
                     "top_risk": max(risk["signals"], key=lambda s: s["points"])["evidence"] if risk["signals"] else "",
                     "growth_score": growth["growth_score"], "growth_level": growth["growth_level"],
                     "top_growth": max(growth["signals"], key=lambda s: s["points"])["evidence"]
                     if growth["signals"] else "",
                     "confidence": q["confidence"]})
    return rows


def portfolio_markdown(cfg: dict[str, Any]) -> str:
    rows = portfolio_rows(cfg)
    L = ["# Portfolio view", "", f"As of {cfg.get('as_of')}. Rule-based scores from `assess_risk` / "
         "`assess_growth` (see config and tool code). ARR is the contract in force.", "",
         "## Ranked by renewal risk", "",
         "| Client | Tier | ARR (EUR) | Ends | Risk | Top signal | Data confidence |", "|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: (-r["risk_score"], -(r["arr_eur"] or 0))):
        L.append(f"| {r['client_id']} {r['client_name']} | {r['tier']} | "
                 f"{'none in force' if r['arr_eur'] is None else f'{r['arr_eur']:,}'} | {r['end_date'] or '-'} | "
                 f"{r['risk_level']} ({r['risk_score']}) | {r['top_risk']} | {r['confidence']} |")
    L += ["", "## Ranked by growth potential", "", "| Client | Growth | Top signal |", "|---|---|---|"]
    for r in sorted(rows, key=lambda r: -r["growth_score"]):
        L.append(f"| {r['client_id']} {r['client_name']} | {r['growth_level']} ({r['growth_score']}) | "
                 f"{r['top_growth']} |")
    return "\n".join(L) + "\n"
