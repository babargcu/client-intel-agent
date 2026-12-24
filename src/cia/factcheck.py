"""Independent post-hoc fact check of a *persisted* briefing.

Unlike the in-pipeline verifier (which works on the structured draft), this
reads the Markdown and evidence JSON from disk, so it checks what the rep
actually receives. It reports:
  - numbers/dates in the briefing body that appear in no tool output;
  - citations that do not resolve to a tool call or source row in the evidence;
  - bullet lines that carry no citation at all;
  - numbers/dates that exist somewhere in the evidence but not in the evidence the line cites.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .numbers import date_supported, evidence_tokens, extract_tokens, number_supported

LIST_MARKER_RE = re.compile(r"^\s*(?:\d+\.|[-*])\s+")
CIT_RE = re.compile(r"\[([a-z_]+:[^\[\]\s]+)\]")


def _body_lines(md: str) -> list[str]:
    """Briefing content lines: drop title/meta/rep-quote and the Verification section."""
    out, skip = [], False
    for line in md.splitlines():
        if line.startswith("## "):
            skip = line.strip() == "## Verification"
        if skip or line.startswith("# ") or line.startswith("*As of") or line.startswith(">"):
            continue
        if line.strip():
            out.append(line)
    return out


def factcheck(md: str, evidence: list[dict[str, Any]]) -> dict[str, Any]:
    dates, nums = evidence_tokens([e["output"] for e in evidence])
    valid = {f"calc:{e['call_id']}" for e in evidence}
    for e in evidence:
        valid.update(e["source_ids"])
    by_call = {f"calc:{e['call_id']}": e for e in evidence}
    scope_cache: dict[str, tuple[set, set]] = {}

    def scope(cits: list[str]) -> tuple[set, set]:
        sd, sn = set(), set()
        for c in cits:
            if c not in scope_cache:
                calls = [by_call[c]] if c in by_call else [e for e in evidence if c in e["source_ids"]]
                scope_cache[c] = evidence_tokens([e["output"] for e in calls])
            sd |= scope_cache[c][0]
            sn |= scope_cache[c][1]
        return sd, sn

    unsupported_numbers, unsupported_dates, bad_citations, uncited = [], [], [], []
    out_of_scope = []
    for line in _body_lines(md):
        d, n = extract_tokens(LIST_MARKER_RE.sub("", line))
        unsupported_numbers += [(str(x), line) for x in n if not number_supported(x, nums)]
        unsupported_dates += [(x, line) for x in d if not date_supported(x, dates)]
        cits = CIT_RE.findall(line)
        sd, sn = scope(cits)
        out_of_scope += [(str(x), line) for x in n if number_supported(x, nums) and not number_supported(x, sn)]
        out_of_scope += [(x, line) for x in d if date_supported(x, dates) and not date_supported(x, sd)]
        bad_citations += [(c, line) for c in cits if c not in valid]
        is_claim = line.lstrip().startswith(("-", "**")) or re.match(r"\s*\d+\. ", line)
        if is_claim and not cits:
            uncited.append(line)
    return {"unsupported_numbers": unsupported_numbers, "unsupported_dates": unsupported_dates,
            "bad_citations": bad_citations, "uncited_lines": uncited,
            # numbers that exist in the evidence, but not in what the line cites
            "not_in_cited_evidence": out_of_scope,
            "ok": not (unsupported_numbers or unsupported_dates or bad_citations or uncited or out_of_scope)}


def factcheck_files(md_path: str | Path, evidence_path: str | Path) -> dict[str, Any]:
    md = Path(md_path).read_text(encoding="utf-8")
    ev = json.loads(Path(evidence_path).read_text(encoding="utf-8"))
    return factcheck(md, ev)
