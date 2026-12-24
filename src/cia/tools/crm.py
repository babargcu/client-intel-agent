"""CRM opportunities and meeting notes."""
from __future__ import annotations

from datetime import date, timedelta

from .base import ToolContext, ToolResult, sid, tool


@tool("get_opportunities", "Open CRM opportunities and those closed in the last 365 days.")
def get_opportunities(ctx: ToolContext) -> ToolResult:
    o = ctx.ds["crm_opportunities"]
    o = o[o.client_id == ctx.client_id]
    cutoff = (ctx.as_of - timedelta(days=365)).isoformat()
    is_closed = o.stage.str.startswith("Closed")
    openo = o[~is_closed]
    closed = o[is_closed & (o.expected_close_date >= cutoff)]
    older = o[is_closed & (o.expected_close_date < cutoff)]

    def d(r):
        return {"opp_id": r.opp_id, "opp_type": r.opp_type, "product_id": r.product_id or None,
                "stage": r.stage, "amount_eur": None if r.amount_eur is None else int(r.amount_eur),
                "created_date": r.created_date, "expected_close_date": r.expected_close_date,
                "owner": r.owner, "next_step": r.next_step,
                "overdue": (not r.stage.startswith("Closed")) and r.expected_close_date < ctx.as_of.isoformat()}
    out = {"open": [d(r) for _, r in openo.iterrows()],
           "closed_last_365_days": [d(r) for _, r in closed.iterrows()],
           "closed_earlier": [d(r) for _, r in older.iterrows()],
           "open_pipeline_eur": int(openo.amount_eur.dropna().sum())}
    out["open_non_renewal_pipeline_eur"] = int(sum(int(r.amount_eur) for _, r in openo.iterrows()
                                                   if r.opp_type != "renewal" and r.amount_eur is not None))
    return ToolResult("get_opportunities", {"client_id": ctx.client_id}, out,
                      sorted(sid("opp", i) for i in o.opp_id))


@tool("get_meeting_notes", "Meeting note text with note IDs, dates and age; flags stale notes.")
def get_meeting_notes(ctx: ToolContext) -> ToolResult:
    stale_days = int(ctx.config.get("notes", {}).get("stale_after_days", 180))
    idx = ctx.ds["meeting_notes_index"]
    idx = idx[idx.client_id == ctx.client_id].sort_values("meeting_date", ascending=False)
    notes = []
    for _, r in idx.iterrows():
        age = (ctx.as_of - date.fromisoformat(r.meeting_date)).days
        notes.append({"note_id": r.note_id, "meeting_date": r.meeting_date, "author": r.author,
                      "title": r.title, "days_ago": age, "stale": age > stale_days,
                      "text": ctx.ds.notes_text.get(r.note_id, "")})
    out = {"notes": notes, "note_count": len(notes), "stale_after_days": stale_days,
           "most_recent_note_days_ago": notes[0]["days_ago"] if notes else None}
    if not notes:
        out["no_notes"] = True
    return ToolResult("get_meeting_notes", {"client_id": ctx.client_id}, out,
                      [sid("note", n["note_id"]) for n in notes])
