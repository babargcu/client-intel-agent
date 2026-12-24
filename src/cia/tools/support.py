"""Support summary over a recent window vs the previous window."""
from __future__ import annotations

from datetime import date, timedelta

from .base import ToolContext, ToolResult, pct_change, r1, sid, tool


@tool("get_support_summary",
      "Ticket counts by priority and category in the recent window, change vs previous window, "
      "open tickets, average CSAT, notable tickets (P1/P2, open, or CSAT <= 2).")
def get_support_summary(ctx: ToolContext) -> ToolResult:
    window = int(ctx.config.get("support", {}).get("window_days", 180))
    t = ctx.ds["support_tickets"]
    t = t[t.client_id == ctx.client_id]
    asof = ctx.as_of
    start = (asof - timedelta(days=window)).isoformat()
    pstart = (asof - timedelta(days=2 * window)).isoformat()
    rec = t[(t.opened_date >= start) & (t.opened_date < asof.isoformat())]
    prv = t[(t.opened_date >= pstart) & (t.opened_date < start)]
    open_t = t[t.status == "open"]

    def csat(df):
        s = df.csat_score.dropna()
        return (r1(s.mean()) if len(s) else None), int(len(s))

    rc, rn = csat(rec)
    pc, pn = csat(prv)
    notable = t[(t.opened_date >= start) & (t.priority.isin(["P1", "P2"]) | (t.status == "open")
                                            | (t.csat_score.fillna(5) <= 2))]
    out = {
        "window_days": window, "window_start": start, "window_end": asof.isoformat(),
        "tickets_in_window": int(len(rec)), "tickets_in_previous_window": int(len(prv)),
        "change_in_ticket_count_pct": pct_change(len(rec), len(prv)),
        "by_priority": {k: int(v) for k, v in rec.priority.value_counts().sort_index().items()},
        "by_category": {k: int(v) for k, v in rec.category.value_counts().items()},
        "by_category_previous_window": {k: int(v) for k, v in prv.category.value_counts().items()},
        "p1_p2_in_window": int(rec.priority.isin(["P1", "P2"]).sum()),
        "p1_p2_in_previous_window": int(prv.priority.isin(["P1", "P2"]).sum()),
        "avg_csat_in_window": rc, "csat_responses_in_window": rn,
        "avg_csat_previous_window": pc, "csat_responses_previous_window": pn,
        "open_tickets": [{"ticket_id": r.ticket_id, "priority": r.priority, "category": r.category,
                          "subject": r.subject, "opened_date": r.opened_date,
                          "days_open": (asof - date.fromisoformat(r.opened_date)).days}
                         for _, r in open_t.iterrows()],
        "notable_tickets": [{"ticket_id": r.ticket_id, "product_id": r.product_id, "priority": r.priority,
                             "category": r.category, "subject": r.subject, "opened_date": r.opened_date,
                             "status": r.status,
                             "csat_score": None if r.csat_score != r.csat_score else int(r.csat_score)}
                            for _, r in notable.sort_values("opened_date").iterrows()],
        "total_tickets_all_time": int(len(t)),
    }
    if len(rec) and rn == 0:
        out["csat_note"] = "No CSAT responses in the window."
    ids = set(rec.ticket_id) | set(prv.ticket_id) | set(open_t.ticket_id)
    return ToolResult("get_support_summary", {"client_id": ctx.client_id, "window_days": window,
                                              "as_of": asof.isoformat()}, out,
                      sorted(sid("ticket", i) for i in ids))
