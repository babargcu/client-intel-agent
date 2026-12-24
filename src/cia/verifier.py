"""Verifier: checks every claim in a draft briefing against the evidence.

Checks per claim:
  1. it has at least one citation;
  2. every citation resolves to a tool call or a source row used in this run;
  3. every number and date in the text appears in the outputs of the cited
     evidence (rounding to the precision written is allowed).
A number that exists elsewhere in the evidence but not in what the claim cites
is reported as `miscited`; one that exists nowhere is `unsupported`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .evidence import EvidenceStore
import re

from .numbers import (amount_supported, date_supported, extract_amounts, extract_directed_pcts,
                      extract_multipliers, extract_pcts, extract_tokens, extract_trend_words, normalize_text,
                      number_supported)
from .numbers import MULTIPLIERS

BARE_CALL = re.compile(r"^[a-z_]+#\d+$")


@dataclass
class ClaimCheck:
    path: str
    text: str
    citations: list[str]
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "text": self.text, "citations": self.citations,
                "ok": self.ok, "problems": self.problems}


def normalize_citations(cits: list[str]) -> list[str]:
    """Accept unambiguous variants models produce: '[calc:x#1]', 'x#1' (no prefix),
    'a#1, b#2' in one string, typographic hyphens. Anything else is left as is (and will fail)."""
    out: list[str] = []
    for c in cits or []:
        for part in re.split(r"[,;]\s*|\s+", normalize_text(str(c))):
            part = part.strip().strip("[]()").strip()
            if not part:
                continue
            if BARE_CALL.match(part):
                part = "calc:" + part
            if part not in out:
                out.append(part)
    return out


def normalize_draft(draft: dict[str, Any]) -> dict[str, Any]:
    """Normalise citations and text dashes in place (so the rendered briefing shows clean chips)."""
    for _, c in iter_claims(draft):
        if isinstance(c, dict):
            c["citations"] = normalize_citations(c.get("citations", []))
            c["text"] = normalize_text(c.get("text", ""))
    return draft


def iter_claims(draft: dict[str, Any]):
    """Yield (path, claim dict) for every claim in the draft structure."""
    if draft.get("headline"):
        yield "headline", draft["headline"]
    for si, s in enumerate(draft.get("sections", [])):
        for ci, c in enumerate(s.get("claims", [])):
            yield f"sections[{si}].claims[{ci}]", c
    for key in ("questions_for_rep", "next_steps"):
        for ci, c in enumerate(draft.get(key, [])):
            yield f"{key}[{ci}]", c


def check_claim(path: str, claim: dict[str, Any], ev: EvidenceStore,
                valid: set[str], all_dates: set[str], all_nums) -> ClaimCheck:
    text = claim.get("text", "")
    cits = [c.strip().strip("[]") for c in claim.get("citations", []) if c and c.strip()]
    chk = ClaimCheck(path, text, cits)
    if claim.get("_drop"):
        chk.problems.append("dropped by repair step (could not be supported)")
    if not cits:
        chk.problems.append("no citation")
    bad = [c for c in cits if c not in valid]
    if bad:
        chk.problems.append(f"unknown citation(s): {', '.join(bad)}")
    dates, nums = extract_tokens(text)
    s_dates, s_nums = ev.scope_tokens([c for c in cits if c in valid])
    for d in sorted(dates):
        if not date_supported(d, s_dates):
            where = "miscited" if date_supported(d, all_dates) else "unsupported"
            chk.problems.append(f"{where} date {d}")
    for n in nums:
        if not number_supported(n, s_nums):
            where = "miscited" if number_supported(n, all_nums) else "unsupported"
            chk.problems.append(f"{where} number {n}")
    for value, tol, raw, money in extract_amounts(text):
        if not amount_supported(value, tol, s_nums, raw, money):
            where = "miscited" if amount_supported(value, tol, all_nums, raw, money) else "unsupported"
            chk.problems.append(f"{where} amount {raw}")
    _semantic_checks(chk, text, [c for c in cits if c in valid], ev, dates, nums)
    return chk


def _mentioned(text: str, ids) -> list[str]:
    t = normalize_text(text)
    return sorted(i for i in ids if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(i)}(?![A-Za-z0-9_])", t))


def _semantic_checks(chk: ClaimCheck, text: str, cits: list[str], ev: EvidenceStore, dates, nums) -> None:
    """Right number, wrong meaning: subject, direction and multiplier checks."""
    if not cits:
        return
    ents, free = ev.entity_scope(cits)
    named = _mentioned(text, ents)
    keys = ("dates", "nums", "changes", "pcts", "trends")
    scope = {k: set(free[k]) for k in keys}
    todo, seen = list(named or ents), set()
    while todo:  # named items plus the objects that contain them (a contract around its lines)
        e = todo.pop()
        if e in seen:
            continue
        seen.add(e)
        for k in scope:
            scope[k] |= ents[e][k]
        todo += ents[e].get("parents", ())
    # 1. subject: a figure in a sentence that names an item must belong to that item (or be general)
    if named:
        who = ", ".join(named)
        all_d = set().union(free["dates"], *(x["dates"] for x in ents.values()))
        all_n = set().union(free["nums"], *(x["nums"] for x in ents.values()))
        for n in nums:
            if n == len(named):  # "all four products: A, B, C, D" counts the items it names
                continue
            if number_supported(n, all_n) and not number_supported(n, scope["nums"]):
                chk.problems.append(f"misattributed number {n} (not a figure for {who})")
        for d in sorted(dates):
            if date_supported(d, all_d) and not date_supported(d, scope["dates"]):
                chk.problems.append(f"misattributed date {d} (not a date for {who})")
    # 2. direction: "grew 36.3%" when the evidence says -36.3%
    for val, sign, raw in extract_directed_pcts(text):
        matches = [c for c in scope["changes"] if c != 0 and number_supported(val, {abs(c)})]
        if matches and not any((c > 0) == (sign == "+") for c in matches):
            chk.problems.append(f"wrong direction: '{raw}' is stated as {'an increase' if sign == '+' else 'a decrease'}"
                                f" but the evidence says {matches[0]:+}")
    # 3. a percentage must be a percentage in the evidence (not a count or a window length)
    all_p = set().union(free["pcts"], *(x["pcts"] for x in ents.values()))
    for v in extract_pcts(text):
        if number_supported(v, all_p) and not number_supported(v, scope["pcts"]):
            chk.problems.append(f"misattributed percentage {v}% (not a percentage for {', '.join(named)})")
        elif not number_supported(v, all_p) and not any(f"number {v}" in p for p in chk.problems):
            chk.problems.append(f"{v}% is not a percentage in the cited evidence")
    # 4. trend labels: "STREAM is declining" when its trend is "growing"
    if named and scope["trends"]:
        for word in extract_trend_words(text) - scope["trends"]:
            chk.problems.append(f"trend '{word}' does not match {', '.join(named)} "
                                f"({'/'.join(sorted(scope['trends']))} in the evidence)")
    # 5. multipliers: "doubled" needs a change of about +100%
    for word in extract_multipliers(text):
        lo, hi = MULTIPLIERS[word]
        if not any(lo <= c <= hi for c in scope["changes"]):
            chk.problems.append(f"unsupported '{word}' (no change of {lo}..{hi}% in the cited evidence)")


def verify(draft: dict[str, Any], ev: EvidenceStore) -> list[ClaimCheck]:
    valid = ev.valid_citations()
    all_dates, all_nums = ev.all_tokens()
    return [check_claim(p, c, ev, valid, all_dates, all_nums) for p, c in iter_claims(draft)]


def remove_failed(draft: dict[str, Any], checks: list[ClaimCheck], mode: str = "remove") -> tuple[dict, list[dict]]:
    """Apply the failure policy. Returns (clean draft, list of removed/flagged claims)."""
    failed = {c.path: c for c in checks if not c.ok}
    out = {k: v for k, v in draft.items()}
    dropped: list[dict] = []

    def keep(path, claim):
        if path not in failed:
            return claim
        dropped.append(failed[path].to_dict())
        if mode == "flag":
            return {**claim, "flagged": failed[path].problems}
        return None

    if draft.get("headline"):
        out["headline"] = keep("headline", draft["headline"])
    out["sections"] = []
    for si, s in enumerate(draft.get("sections", [])):
        claims = [keep(f"sections[{si}].claims[{ci}]", c) for ci, c in enumerate(s.get("claims", []))]
        out["sections"].append({**s, "claims": [c for c in claims if c]})
    for key in ("questions_for_rep", "next_steps"):
        items = [keep(f"{key}[{ci}]", c) for ci, c in enumerate(draft.get(key, []))]
        out[key] = [c for c in items if c]
    return out, dropped
