"""Planner: picks analyses and emphasis for a trigger.

Base plan = configuration (config/triggers.yaml). If an LLM is available, it may
add tools and focus points based on the rep's free-text context; its output is
validated against the tool registry, so it can never call something unknown or
drop a base tool.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .data import ROOT
from .llm import BaseLLM, LLMError
from .tools import DESCRIPTIONS, REGISTRY

ALWAYS = ["get_client_profile", "check_data_quality"]


def load_config(path: Path | None = None) -> dict[str, Any]:
    return yaml.safe_load(open(path or ROOT / "config" / "agent.yaml", encoding="utf-8"))


def load_triggers(path: Path | None = None) -> dict[str, Any]:
    return yaml.safe_load(open(path or ROOT / "config" / "triggers.yaml", encoding="utf-8"))["triggers"]


def load_prompt(name: str) -> str:
    return (ROOT / "prompts" / f"{name}.md").read_text(encoding="utf-8")


@dataclass
class Plan:
    trigger: str
    question: str
    tools: list[str]
    sections: list[str]
    emphasis: str
    focus: list[str] = field(default_factory=list)
    planner: str = "config"
    rejected_tools: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "extra_tools": {"type": "array", "items": {"type": "string"}},
        "focus": {"type": "array", "items": {"type": "string"}},
        "emphasis_note": {"type": "string"},
    },
    "required": ["extra_tools", "focus", "emphasis_note"],
    "additionalProperties": False,
}


class UnknownTrigger(ValueError):
    pass


def make_plan(trigger: str, triggers: dict[str, Any], rep_context: str = "",
              profile: dict[str, Any] | None = None, llm: BaseLLM | None = None) -> Plan:
    if trigger not in triggers:
        raise UnknownTrigger(f"Unknown trigger '{trigger}'. Known: {', '.join(sorted(triggers))}")
    t = triggers[trigger]
    bad = [x for x in t["tools"] if x not in REGISTRY]
    if bad:
        raise ValueError(f"Trigger '{trigger}' config lists unknown tools: {bad}")
    tools = list(dict.fromkeys(ALWAYS[:1] + t["tools"] + ALWAYS[1:]))
    plan = Plan(trigger, t["question"], tools, list(t["sections"]), " ".join(t["emphasis"].split()))
    if llm is None or not rep_context.strip():
        return plan
    available = "\n".join(f"- {k}: {v}" for k, v in DESCRIPTIONS.items())
    user = (f"TRIGGER: {trigger}\nREP QUESTION: {t['question']}\nREP CONTEXT: {rep_context}\n"
            f"CLIENT PROFILE: {profile}\nBASE TOOLS: {tools}\nAVAILABLE TOOLS:\n{available}")
    try:
        out = llm.json("plan", load_prompt("planner"), user, PLAN_SCHEMA)
    except LLMError:
        return plan  # the config plan is always a safe fallback
    for x in out.get("extra_tools", []):
        if x in REGISTRY and x not in plan.tools:
            plan.tools.insert(-1, x)
        elif x not in REGISTRY:
            plan.rejected_tools.append(x)
    plan.focus = [f for f in out.get("focus", [])][:4]
    if out.get("emphasis_note"):
        plan.emphasis += " " + out["emphasis_note"].strip()
    plan.planner = "config+llm"
    return plan
