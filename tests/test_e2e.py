"""End-to-end tests of the whole agent: request -> files on disk.

The LLM is replaced by ScriptedLLM, which reads the evidence exactly as the real
model receives it and returns drafts with known good and known bad claims, so
the planner -> writer -> verifier -> repair -> render loop is exercised without
network access. A separate `live` test runs the real model when a key is set.
"""
import json
import re
from pathlib import Path

import pytest

from cia import cli
from cia.factcheck import factcheck_files
from cia.llm import LLMError, ScriptedLLM, Trace, make_llm, pick_provider
from cia.orchestrator import ResolutionError, run
from cia.planner import UnknownTrigger, load_config

ROOT = Path(__file__).resolve().parents[1]
CORE_TRIGGERS = ["renewal", "meeting_prep", "upsell", "at_risk"]


def evidence_from_prompt(user: str) -> dict:
    items = json.loads(user.split("EVIDENCE:\n", 1)[1])
    return {i["tool"]: i for i in items}


# ---- offline mode: every client x every trigger ---------------------------------

@pytest.fixture(scope="module")
def all_runs(tmp_path_factory):
    from cia.data import load_dataset
    from cia.planner import load_triggers
    out = tmp_path_factory.mktemp("all")
    load_dataset.cache_clear()
    ds = load_dataset()
    runs = {}
    for cid in ds["clients"].client_id:
        for t in load_triggers():
            runs[(cid, t)] = run(cid, t, out_dir=out)
    return runs


def test_offline_every_client_every_trigger_verifies(all_runs):
    assert len(all_runs) == 25 * 5
    for key, r in all_runs.items():
        v = r.verification
        assert v["claims_checked"] >= 5, key
        assert v["passed_first_pass"] == v["claims_checked"], (key, v["removed_claims"])


def test_offline_outputs_pass_independent_factcheck(all_runs):
    for key, r in all_runs.items():
        fc = factcheck_files(r.paths["briefing"], r.paths["evidence"])
        assert fc["ok"], (key, fc)


def test_factcheck_catches_injected_fabrications_in_every_briefing(all_runs):
    from cia.factcheck import factcheck
    for key, r in all_runs.items():
        ev = json.loads(Path(r.paths["evidence"]).read_text())
        body, rest = r.markdown.split("## Verification")
        cite = re.search(r"\[calc:[^\]]+\]", body).group(0)
        for fake in [f"- Usage rose 987,654 units. {cite}\n",       # number not in any output
                     f"- Contract ends 2031-02-30. {cite}\n",        # date not in any output
                     "- ARR is EUR 752,000.\n",                        # uncited claim
                     "- Usage is fine. [calc:made_up#99]\n"]:          # unresolvable citation
            assert not factcheck(body + fake + "## Verification" + rest, ev)["ok"], (key, fake)


def test_every_briefing_has_required_structure(all_runs):
    for key, r in all_runs.items():
        md = r.markdown
        assert md.startswith(f"# ")
        assert "## Data gaps and confidence" in md and "**Confidence:" in md, key
        assert "## Recommended next steps" in md, key
        assert "## Verification" in md, key
        assert len(md.split()) < 1400, (key, "briefing should be about a page")


def test_evidence_file_contains_every_planned_tool(all_runs):
    for (cid, t), r in list(all_runs.items())[:20]:
        ev = json.loads(Path(r.paths["evidence"]).read_text())
        assert [e["tool"] for e in ev] == r.plan["tools"]
        trace = json.loads(Path(r.paths["trace"]).read_text())
        assert trace["totals"]["tool_calls"] == len(r.plan["tools"]) - 1  # profile runs before planning


def test_trigger_changes_the_briefing(all_runs):
    a, u = all_runs[("C001", "at_risk")].markdown, all_runs[("C001", "upsell")].markdown
    assert "## Risk signals" in a and "## Risk signals" not in u
    assert "## Growth options" in u
    assert a.index("## Risk signals") < a.index("## Usage trends")


def test_key_facts_surface(all_runs):
    assert "high risk" in all_runs[("C001", "at_risk")].markdown
    assert "-28.0%" in all_runs[("C001", "at_risk")].markdown
    assert "N-006 says STREAM usage is up" in all_runs[("C003", "meeting_prep")].markdown
    assert "No signed contract is in force" in all_runs[("C007", "renewal")].markdown
    md = all_runs[("C002", "upsell")].markdown
    assert "More volume on STREAM" in md and "WIDGETS" in md
    assert "only 2 months of usage" in all_runs[("C004", "upsell")].markdown
    assert "no usage data received for 2026-03" in all_runs[("C005", "renewal")].markdown


def test_config_only_trigger_works(all_runs):
    r = all_runs[("C009", "qbr")]
    assert r.verification["passed_first_pass"] == r.verification["claims_checked"]
    assert "## Usage trends" in r.markdown


def test_runs_are_deterministic(tmp_path):
    a = run("Halden Bet", "renewal", out_dir=tmp_path / "a").markdown
    b = run("Halden Bet", "renewal", out_dir=tmp_path / "b").markdown
    assert a == b


def test_no_client_specific_logic_in_source():
    """Generalisation guard: no client IDs or names hard-coded in agent code/config/prompts."""
    from cia.data import load_dataset
    names = list(load_dataset()["clients"].client_name)
    text = ""
    for folder in ["src", "config", "prompts"]:
        for p in (ROOT / folder).rglob("*"):
            if p.suffix in (".py", ".yaml", ".md"):
                text += p.read_text(encoding="utf-8")
    assert not re.search(r"\bC0\d\d\b", text)
    for n in names:
        assert n.split()[0] not in text, n


# ---- error handling --------------------------------------------------------------

def test_ambiguous_client_stops_instead_of_guessing(out_dir):
    with pytest.raises(ResolutionError) as e:
        run("Sport", "renewal", out_dir=out_dir)
    assert e.value.result["status"] == "ambiguous"
    assert not list(out_dir.iterdir())


def test_unknown_trigger(out_dir):
    with pytest.raises(UnknownTrigger):
        run("C001", "party", out_dir=out_dir)


# ---- scripted LLM: write -> verify -> repair -> remove ------------------------------

def scripted(plan=None, repair="fix", write=None):
    """Writer emits 2 good claims, 1 miscited, 1 fabricated, 1 uncited."""
    def responder(step, system, user, schema):
        if step == "plan":
            return plan or {"extra_tools": [], "focus": ["Is the account at risk?"], "emphasis_note": ""}
        if step == "write":
            if write:
                return write(user)
            ev = evidence_from_prompt(user)
            k, u = ev["get_contract_status"], ev["get_usage_trend"]
            cur = k["output"]["current_contract"]
            ld = next(p for p in u["output"]["products"] if p["product_id"] == "LIVE_DATA")
            return {
                "headline": {"text": f"ARR {cur['arr_eur']:,} ends {cur['end_date']}.",
                             "citations": [f"calc:{k['call_id']}"]},
                "sections": [{"title": "Usage trends", "claims": [
                    {"text": f"LIVE_DATA {ld['change_vs_last_year_pct']}% vs last year.",
                     "citations": [f"calc:{u['call_id']}"]},
                    {"text": f"Contract ARR is {cur['arr_eur']:,}.",               # miscited
                     "citations": [f"calc:{u['call_id']}"]},
                    {"text": "Usage dropped 47.3% in September.",                 # fabricated
                     "citations": [f"calc:{u['call_id']}"]},
                ]}],
                "questions_for_rep": [{"text": "Is the trial still running?", "citations": []}],  # uncited
                "next_steps": [{"text": f"Agree position before {cur['notice_deadline']}.",
                                "citations": [f"calc:{k['call_id']}"]}],
            }
        if step == "repair":
            failed = json.loads(user.split("FAILED CLAIMS:\n", 1)[1].split("\n\nEVIDENCE:")[0])
            ev = evidence_from_prompt(user)
            fixes = []
            for f in failed:
                if repair == "noop":
                    fixes.append({**f, "drop": False, "path": f["path"], "text": f["text"],
                                  "citations": f["citations"]})
                elif "miscited" in " ".join(f["problems"]):
                    fixes.append({"path": f["path"], "text": f["text"], "drop": False,
                                  "citations": [f"calc:{ev['get_contract_status']['call_id']}"]})
                elif "no citation" in f["problems"]:
                    fixes.append({"path": f["path"], "text": f["text"], "drop": False,
                                  "citations": ["note:N-003"]})
                else:
                    fixes.append({"path": f["path"], "text": f["text"], "citations": f["citations"],
                                  "drop": True})
            return {"fixes": [{k: v for k, v in x.items() if k in ("path", "text", "citations", "drop")}
                              for x in fixes]}
        raise AssertionError(step)
    return ScriptedLLM(responder, Trace())


def test_llm_pipeline_repairs_and_removes(out_dir):
    llm = scripted()
    r = run("Halden Bet", "at_risk", "Usage feels down", llm=llm, out_dir=out_dir)
    v = r.verification
    assert v["claims_checked"] == 6
    assert v["passed_first_pass"] == 3
    assert v["repaired"] == 2            # miscited ARR + uncited question
    assert v["removed"] == 1             # fabricated 47.3% dropped
    assert "47.3" not in r.markdown.split("## Verification")[0]
    assert 'Removed: "Usage dropped 47.3% in September."' in r.markdown
    assert [c["step"] for c in llm.calls] == ["plan", "write", "repair"]
    assert all(c["ok"] for c in v["final_checks"])
    assert factcheck_files(r.paths["briefing"], r.paths["evidence"])["ok"]
    assert "writer: llm (scripted)" in r.markdown


def test_llm_receives_rep_context_plan_and_evidence(out_dir):
    llm = scripted()
    run("C001", "at_risk", "they mentioned a competitor", llm=llm, out_dir=out_dir)
    write = next(c for c in llm.calls if c["step"] == "write")
    assert "they mentioned a competitor" in write["user"]
    assert "Is the account at risk?" in write["user"]          # planner focus flows to writer
    assert "Copy every number" in write["system"]
    tools = set(evidence_from_prompt(write["user"]))
    assert {"get_contract_status", "assess_risk", "check_data_quality"} <= tools


def test_unrepairable_claims_removed_after_one_round(out_dir):
    llm = scripted(repair="noop")
    r = run("C001", "at_risk", "x", llm=llm, out_dir=out_dir)
    assert r.verification["removed"] == 3 and r.verification["repaired"] == 0
    assert [c["step"] for c in llm.calls].count("repair") == 1
    assert factcheck_files(r.paths["briefing"], r.paths["evidence"])["ok"]


def test_flag_policy_keeps_claims_but_marks_them(out_dir):
    cfg = load_config()
    cfg["verifier"] = {**cfg["verifier"], "on_failure": "flag"}
    r = run("C001", "at_risk", "x", llm=scripted(repair="noop"), out_dir=out_dir, config=cfg)
    assert r.verification["flagged"] == 3 and r.verification["removed"] == 0
    assert "**(unverified:" in r.markdown


def test_llm_write_failure_falls_back_to_template(out_dir):
    def boom(user):
        raise LLMError("timeout")
    r = run("C002", "upsell", "x", llm=scripted(write=boom), out_dir=out_dir)
    assert "template (LLM failed" in r.markdown
    assert r.verification["passed_first_pass"] == r.verification["claims_checked"]
    trace = json.loads(Path(r.paths["trace"]).read_text())
    assert any(s["step"] == "write_llm_failed" for s in trace["steps"])


def test_llm_planner_extra_tool_reaches_evidence(out_dir):
    llm = scripted(plan={"extra_tools": ["get_whitespace"], "focus": [], "emphasis_note": ""})
    r = run("C001", "at_risk", "could we save it with a cheaper bundle?", llm=llm, out_dir=out_dir)
    assert "get_whitespace" in [c.tool for c in r.evidence.calls]


def test_trace_records_tokens_time_cost(out_dir):
    r = run("C001", "at_risk", "x", llm=scripted(), out_dir=out_dir)
    t = json.loads(Path(r.paths["trace"]).read_text())
    assert t["totals"]["llm_calls"] == 3 and t["totals"]["input_tokens"] > 0
    assert {"plan", "write", "verify", "total"} <= {s["step"] for s in t["steps"]}
    assert all("seconds" in s for s in t["steps"])


# ---- CLI ----------------------------------------------------------------------------

def test_cli_brief_offline(out_dir, capsys):
    rc = cli.main(["brief", "Oakhurst Cricket Board", "renewal", "--offline", "--out", str(out_dir), "--quiet"])
    assert rc == 0
    files = sorted(p.name for p in out_dir.iterdir())
    assert files == ["C011_oakhurst_cricket_board_renewal.evidence.json",
                     "C011_oakhurst_cricket_board_renewal.md",
                     "C011_oakhurst_cricket_board_renewal.trace.json"]


def test_cli_errors_return_code_2(out_dir, capsys):
    assert cli.main(["brief", "Sport", "renewal", "--offline", "--out", str(out_dir)]) == 2
    assert "ambiguous" in capsys.readouterr().err
    assert cli.main(["brief", "C001", "nope", "--offline", "--out", str(out_dir)]) == 2


def test_cli_batch_sample_requests(out_dir, capsys):
    rc = cli.main(["batch", str(ROOT / "data/starter_pack/sample_requests.json"), "--offline", "--out", str(out_dir)])
    assert rc == 0
    assert len(list(out_dir.glob("*.md"))) == 5


def test_cli_portfolio(out_dir, capsys):
    assert cli.main(["portfolio", "--out", str(out_dir)]) == 0
    md = (out_dir / "portfolio.md").read_text()
    risk_table = md.split("## Ranked by growth")[0]
    rows = [ln for ln in risk_table.splitlines() if re.match(r"\| C\d{3} ", ln)]
    assert len(rows) == 25
    assert rows[0].startswith("| C001")  # Halden ranks as the top risk


# ---- live (real API) ------------------------------------------------------------------

live = pytest.mark.skipif(pick_provider() is None, reason="needs GROQ_API_KEY or ANTHROPIC_API_KEY")


@pytest.mark.live
@live
@pytest.mark.parametrize("client,trigger", [("Halden Bet", "at_risk"), ("Corvane Media", "upsell")])
def test_live_llm_end_to_end(out_dir, client, trigger):
    llm = make_llm(load_config()["llm"], False, Trace())
    r = run(client, trigger, "", llm=llm, out_dir=out_dir)
    assert r.verification["claims_checked"] > 5
    fc = factcheck_files(r.paths["briefing"], r.paths["evidence"])
    assert fc["ok"], fc
    assert "## Data gaps and confidence" in r.markdown


def test_dotenv_loading(tmp_path, monkeypatch):
    from cia.cli import load_dotenv
    monkeypatch.delenv("CIA_TEST_A", raising=False)
    monkeypatch.setenv("CIA_TEST_B", "from-shell")
    monkeypatch.delenv("CIA_TEST_C", raising=False)
    f = tmp_path / ".env"
    f.write_text('# comment\nCIA_TEST_A="abc"\nCIA_TEST_B=from-file\nCIA_TEST_C=your-key-here\n')
    load_dotenv(f)
    import os
    assert os.environ["CIA_TEST_A"] == "abc"
    assert os.environ["CIA_TEST_B"] == "from-shell"   # shell wins
    assert "CIA_TEST_C" not in os.environ              # placeholder ignored
    monkeypatch.delenv("CIA_TEST_A")


def test_quality_guard_falls_back_when_model_draft_is_unusable(out_dir):
    def junk(user):
        return {"headline": {"text": "ARR is 999,999.", "citations": ["nonsense"]},
                "sections": [{"title": "S", "claims": [{"text": f"Fact {i}0,001.", "citations": ["x"]}
                                                     for i in range(5)]}],
                "questions_for_rep": [], "next_steps": []}
    r = run("C001", "renewal", "x", llm=scripted(write=junk, repair="noop"), out_dir=out_dir)
    assert "fallback" in r.markdown.split("\n")[2]
    assert r.verification["removed"] == 0 and r.verification["claims_checked"] > 10
    trace = json.loads(Path(r.paths["trace"]).read_text())
    assert any(s["step"] == "quality_guard" for s in trace["steps"])
    assert factcheck_files(r.paths["briefing"], r.paths["evidence"])["ok"]


def test_repair_gets_only_relevant_evidence_including_miscited_source(out_dir):
    llm = scripted()
    run("Halden Bet", "at_risk", "x", llm=llm, out_dir=out_dir)
    write = next(c for c in llm.calls if c["step"] == "write")
    repair = next(c for c in llm.calls if c["step"] == "repair")
    tools = set(evidence_from_prompt(repair["user"]))
    # the miscited ARR claim cited usage_trend; its number lives in get_contract_status
    assert {"get_usage_trend", "get_contract_status"} <= tools
    assert len(repair["user"]) < len(write["user"])


@pytest.mark.parametrize("client", ["C001", "C004", "C005", "C007", "C013"])
def test_redteam_mode_catches_every_injected_fault(client, out_dir):
    r = run(client, "renewal", "x", out_dir=out_dir, inject_faults=True)
    rt = r.verification["redteam"]
    assert rt["injected"] == 5 and rt["detected"] == 5 and rt["removed"] == 5
    assert "Red-team" not in r.markdown.split("## Data gaps")[0]  # none survive into the briefing
    assert factcheck_files(r.paths["briefing"], r.paths["evidence"])["ok"]
