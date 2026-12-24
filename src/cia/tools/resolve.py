"""resolve_client: free text name or ID -> client_id with confidence."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from ..data import Dataset

STOPWORDS = {"plc", "ltd", "the", "fc", "inc", "gmbh", "sa", "ag", "&", "and"}


def _norm(s: str) -> str:
    s = re.sub(r"[^a-z0-9 &]", " ", s.lower())
    return " ".join(w for w in s.split() if w not in STOPWORDS)


def resolve_client(ds: Dataset, query: str) -> dict:
    """Return {"status": "resolved"|"ambiguous"|"not_found", "matches": [...]}.

    Exact ID or exact name -> confidence 1.0. Otherwise token-overlap / fuzzy
    scoring; ambiguous if the top two candidates are close.
    """
    q = query.strip()
    clients = ds["clients"]
    if re.fullmatch(r"[Cc]\d{1,3}", q):
        cid = f"C{int(q[1:]):03d}"
        row = clients[clients.client_id == cid]
        if len(row):
            return {"status": "resolved", "query": query, "matches": [
                {"client_id": cid, "client_name": row.iloc[0].client_name, "confidence": 1.0}]}
        return {"status": "not_found", "query": query, "matches": []}

    nq = _norm(q)
    qtok = set(nq.split())
    scored = []
    for _, r in clients.iterrows():
        nn = _norm(r.client_name)
        if nn == nq:
            score = 1.0
        else:
            ntok = set(nn.split())
            overlap = len(qtok & ntok) / max(len(qtok), 1)
            prefix = 1.0 if nn.startswith(nq) and nq else 0.0
            fuzzy = SequenceMatcher(None, nq, nn).ratio()
            score = round(max(overlap * 0.9 + 0.05 * prefix, fuzzy * 0.85, prefix * 0.95), 3)
        scored.append({"client_id": r.client_id, "client_name": r.client_name, "confidence": score})
    scored.sort(key=lambda m: -m["confidence"])
    top = scored[0]
    if top["confidence"] < 0.6:
        return {"status": "not_found", "query": query, "matches": scored[:3]}
    second = scored[1]
    if top["confidence"] < 1.0 and second["confidence"] >= top["confidence"] - 0.05:
        return {"status": "ambiguous", "query": query,
                "matches": [m for m in scored if m["confidence"] >= top["confidence"] - 0.05][:5]}
    return {"status": "resolved", "query": query, "matches": [top]}
