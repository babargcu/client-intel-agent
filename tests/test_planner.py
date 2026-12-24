"""Planner: configuration-driven, LLM-adaptable, validated."""
import pytest

from cia.llm import LLMError, ScriptedLLM
from cia.planner import UnknownTrigger, make_plan
from cia.tools import REGISTRY

REQUIRED = {"renewal": {"get_contract_status", "get_usage_trend"},
            "meeting_prep": {"get_meeting_notes", "check_note_conflicts"},
            "upsell": {"get_whitespace", "get_usage_trend"},
            "at_risk": {"assess_risk", "get_support_summary", "get_usage_trend"}}


@pytest.mark.parametrize("trigger", ["renewal", "meeting_prep", "upsell", "at_risk"])
def test_each_trigger_gets_its_analyses(triggers, trigger):
    p = make_plan(trigger, triggers)
    assert REQUIRED[trigger] <= set(p.tools)
    assert p.tools[0] == "get_client_profile" and p.tools[-1] == "check_data_quality"
    assert p.sections and p.emphasis and p.planner == "config"


def test_triggers_differ(triggers):
    plans = {t: make_plan(t, triggers) for t in REQUIRED}
    assert plans["upsell"].sections[0] == "Growth options"
    assert plans["at_risk"].sections[0] == "Risk signals"
    assert "get_whitespace" not in plans["at_risk"].tools


def test_all_configured_tools_exist(triggers):
    for t in triggers.values():
        assert set(t["tools"]) <= set(REGISTRY)


def test_unknown_trigger(triggers):
    with pytest.raises(UnknownTrigger):
        make_plan("churn_party", triggers)


def test_misconfigured_tool_is_rejected(triggers):
    bad = {**triggers, "x": {**triggers["renewal"], "tools": ["get_nonexistent"]}}
    with pytest.raises(ValueError):
        make_plan("x", bad)


def test_llm_planner_can_add_but_not_invent_or_remove(triggers):
    llm = ScriptedLLM(lambda *a: {"extra_tools": ["get_whitespace", "drop_tables"],
                                  "focus": ["competitor trial", "a", "b", "c", "d"],
                                  "emphasis_note": "Mention the competitor trial."})
    p = make_plan("at_risk", triggers, "they are trialling a competitor", {}, llm)
    base = make_plan("at_risk", triggers)
    assert set(base.tools) < set(p.tools)
    assert "get_whitespace" in p.tools and "drop_tables" not in p.tools
    assert p.rejected_tools == ["drop_tables"]
    assert len(p.focus) == 4
    assert p.tools[-1] == "check_data_quality"
    assert p.planner == "config+llm"


def test_llm_planner_failure_falls_back_to_config(triggers):
    def boom(*a):
        raise LLMError("down")
    p = make_plan("upsell", triggers, "growing fast", {}, ScriptedLLM(boom))
    assert p.planner == "config"


def test_llm_not_called_without_rep_context(triggers):
    llm = ScriptedLLM(lambda *a: pytest.fail("should not be called"))
    assert make_plan("renewal", triggers, "", {}, llm).planner == "config"
