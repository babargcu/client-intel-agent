"""Red-team mode: add known-bad claims to a draft so you can watch the verifier catch them.

The faults are built from this run's own evidence (so they look plausible) and cover each
failure type the verifier knows: invented number, wrong date, number cited to the wrong
source, citation that does not exist, and a claim with no citation.
"""
from __future__ import annotations

from typing import Any

from .evidence import EvidenceStore

TITLE = "Red-team test claims (should all be removed)"


def make_faults(ev: EvidenceStore) -> list[dict[str, Any]]:
    calls = ev.calls
    first = calls[1] if len(calls) > 1 else calls[0]
    other = calls[-1]
    k = ev.by_tool("get_contract_status")
    faults = [
        {"text": "Usage grew to 987,654 units last quarter.", "citations": [f"calc:{first.call_id}"],
         "_fault": "invented number"},
        {"text": "Satisfaction improved this quarter.", "citations": ["calc:made_up_tool#99"],
         "_fault": "citation that does not exist"},
        {"text": "The client plans to double its spend next year.", "citations": [],
         "_fault": "no citation"},
    ]
    cur = (k.output.get("current_contract") or k.output.get("last_signed_contract")) if k else None
    if cur and cur.get("arr_eur") is not None:
        faults.append({"text": f"Annual contract value is EUR {cur['arr_eur']:,}.",
                       "citations": [f"calc:{other.call_id}" if other is not k else f"calc:{first.call_id}"],
                       "_fault": "real number cited to the wrong source"})
        y, rest = cur["end_date"][:4], cur["end_date"][4:]
        faults.append({"text": f"The contract ends on {int(y) + 1}{rest}.", "citations": [f"calc:{k.call_id}"],
                       "_fault": "wrong date"})
    else:
        faults.append({"text": "ARR is EUR 1,234,567.", "citations": [f"calc:{first.call_id}"],
                       "_fault": "invented number"})
    for f in faults:
        f["_injected"] = True
    return faults


def inject(draft: dict[str, Any], ev: EvidenceStore) -> list[dict[str, Any]]:
    faults = make_faults(ev)
    draft.setdefault("sections", []).append({"title": TITLE, "claims": faults})
    return faults
