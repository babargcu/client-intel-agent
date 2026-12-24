"""Tool result type and registry.

Every tool is a pure, deterministic function of (dataset, inputs). It returns a
ToolResult with structured output plus the IDs of every source row it read, so
the writer can cite and the verifier can check.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from ..data import AS_OF, Dataset


@dataclass
class ToolResult:
    tool: str
    inputs: dict[str, Any]
    output: dict[str, Any]
    source_ids: list[str] = field(default_factory=list)  # e.g. "contracts:K-0002"
    call_id: str = ""  # assigned by the evidence store, e.g. "usage_trend#3"

    def to_dict(self) -> dict[str, Any]:
        return {"call_id": self.call_id, "tool": self.tool, "inputs": self.inputs,
                "output": self.output, "source_ids": self.source_ids}


@dataclass
class ToolContext:
    ds: Dataset
    client_id: str
    as_of: date = AS_OF
    config: dict[str, Any] = field(default_factory=dict)


ToolFn = Callable[[ToolContext], ToolResult]
REGISTRY: dict[str, ToolFn] = {}
DESCRIPTIONS: dict[str, str] = {}


def tool(name: str, description: str):
    def deco(fn: ToolFn) -> ToolFn:
        REGISTRY[name] = fn
        DESCRIPTIONS[name] = description
        return fn
    return deco


def sid(table: str, key: str) -> str:
    return f"{table}:{key}"


def rnd(x: float, places: int = 1) -> float:
    """Round half away from zero, the way people round (6.25 -> 6.3). Python's round() rounds
    halves to even and works on binary floats, so round(6.25, 1) == 6.2."""
    q = Decimal(1).scaleb(-places)
    return float(Decimal(repr(float(x))).quantize(q, rounding=ROUND_HALF_UP))


def pct_change(new: float | None, old: float | None) -> float | None:
    if new is None or old is None or old == 0:
        return None
    return rnd((Decimal(repr(float(new))) - Decimal(repr(float(old)))) / Decimal(repr(float(old))) * 100)


def r1(x: float | None) -> float | None:
    return None if x is None else rnd(x)
