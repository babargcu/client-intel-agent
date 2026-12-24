"""Evidence store: every tool call made during a run, addressable by citation."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from .numbers import evidence_tokens, extract_directed_pcts, extract_pcts
from .tools.base import ToolResult


def short_name(tool: str) -> str:
    for p in ("get_", "check_", "assess_"):
        if tool.startswith(p):
            return tool[len(p):]
    return tool


@dataclass
class EvidenceStore:
    calls: list[ToolResult] = field(default_factory=list)
    _counter: int = 0

    def add(self, result: ToolResult) -> ToolResult:
        self._counter += 1
        result.call_id = f"{short_name(result.tool)}#{self._counter}"
        self.calls.append(result)
        return result

    def by_tool(self, tool: str) -> ToolResult | None:
        for c in self.calls:
            if c.tool == tool:
                return c
        return None

    def get(self, call_id: str) -> ToolResult | None:
        for c in self.calls:
            if c.call_id == call_id:
                return c
        return None

    # ---- citation resolution -------------------------------------------------
    def valid_citations(self) -> set[str]:
        ids = {f"calc:{c.call_id}" for c in self.calls}
        for c in self.calls:
            ids.update(c.source_ids)
        return ids

    def calls_for_citation(self, citation: str) -> list[ToolResult]:
        if citation.startswith("calc:"):
            c = self.get(citation[5:])
            return [c] if c else []
        return [c for c in self.calls if citation in c.source_ids]

    def scope_tokens(self, citations: list[str]) -> tuple[set[str], set[Decimal]]:
        dates: set[str] = set()
        nums: set[Decimal] = set()
        for cit in citations:
            for c in self.calls_for_citation(cit):
                d, n = evidence_tokens(c.output)
                dates |= d
                nums |= n
        return dates, nums

    def entity_scope(self, citations: list[str]) -> tuple[dict[str, dict], dict]:
        """Split the cited evidence by the entity each value belongs to (a product, ticket, opportunity,
        contract or note object), so a figure can be checked against the thing a sentence names.
        Returns ({entity_id: tokens}, tokens not inside any entity). tokens = {dates, nums, changes};
        `changes` are signed values of keys containing 'change' (for direction checks)."""
        ents: dict[str, dict] = {}
        free = _empty()
        for cit in citations:
            for c in self.calls_for_citation(cit):
                _split(c.output, None, ents, free)
        return ents, free

    def all_tokens(self) -> tuple[set[str], set[Decimal]]:
        return self.scope_tokens([f"calc:{c.call_id}" for c in self.calls])

    def to_json(self) -> list[dict[str, Any]]:
        return [c.to_dict() for c in self.calls]

    def dump(self, path) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_json(), f, indent=2, default=str)


ENTITY_KEYS = ("product_id", "ticket_id", "opp_id", "contract_id", "note_id")


def _empty() -> dict:
    return {"dates": set(), "nums": set(), "changes": set(), "pcts": set(), "trends": set(), "parents": set()}


PCT_KEYS = ("pct", "percent", "utilisation", "utilization")


def _split(obj: Any, owner: str | None, ents: dict, free: dict, key: str = "") -> None:
    """Values belong to the innermost entity object around them. A nested entity also gets its
    ancestors' values (a contract line for LIVE_DATA shares the contract's dates and ARR)."""
    if isinstance(obj, dict):
        eid = next((obj[k] for k in ENTITY_KEYS if isinstance(obj.get(k), str) and obj.get(k)), None)
        if eid:
            ents.setdefault(eid, _empty()).setdefault("parents", set())
            if owner:
                ents[eid]["parents"].add(owner)
        owner = eid or owner
        for k, v in obj.items():
            _split(v, owner, ents, free, k)
        return
    if isinstance(obj, (list, tuple)):
        for v in obj:
            _split(v, owner, ents, free, key)
        return
    acc = ents.setdefault(owner, _empty()) if owner else free
    d, n = evidence_tokens(obj)
    acc["dates"] |= d
    acc["nums"] |= n
    is_num = isinstance(obj, (int, float)) and not isinstance(obj, bool) and obj == obj
    if is_num and "change" in key:
        acc["changes"].add(Decimal(str(obj)))
    if is_num and any(k in key for k in PCT_KEYS):
        acc["pcts"].add(abs(Decimal(str(obj))))
    if isinstance(obj, str):
        # percentages written inside evidence text ("LIVE_DATA usage -36.3% vs last year")
        acc["pcts"] |= set(extract_pcts(obj))
        acc["changes"] |= {v if sign == "+" else -v for v, sign, _ in extract_directed_pcts(obj)}
        if key == "trend":
            acc["trends"].add(obj)
