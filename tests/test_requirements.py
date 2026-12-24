"""The brief's three requirements, tested on behaviour rather than on examples.

1. General: rename every client and shuffle their IDs - every briefing must come out the same
   apart from the names. Any hidden client-specific logic (or a lookup by ID) would break this.
2. Gaps stated honestly: every data problem an independent scan of the raw files finds for a
   client is named in that client's "Data gaps and confidence" section, for every trigger.
3. Orchestrated, numbers safe whatever the model does: a deliberately sloppy model (wrong signs,
   wrong product, wrong trend word, invented figures) runs through the full pipeline for every
   client; none of its false claims survive, its true claims do, and the saved file passes the
   independent fact check.
"""
from __future__ import annotations

import csv
import json
import random
import re
import shutil
from pathlib import Path

import pandas as pd
import pytest

from cia.data import DEFAULT_DATA_DIR, load_dataset
from cia.factcheck import factcheck_files
from cia.llm import ScriptedLLM, Trace
from cia.orchestrator import _slug, run

CLIENTS = [f"C{i:03d}" for i in range(1, 26)]
TRIGGERS = ["renewal", "meeting_prep", "upsell", "at_risk"]


# ---- 1. generality: renamed, re-numbered clients -------------------------------------------------

@pytest.fixture(scope="module")
def renamed(tmp_path_factory):
    """Copy of the CSV data with every client renamed and given a shuffled new ID."""
    d = tmp_path_factory.mktemp("renamed")
    src = Path(DEFAULT_DATA_DIR)
    ids = CLIENTS[:]
    new_ids = [f"C{n}" for n in random.Random(7).sample(range(300, 900), len(ids))]
    id_map = dict(zip(ids, new_ids))
    clients = pd.read_csv(src / "clients.csv", dtype=str, keep_default_na=False)
    name_map = {n: f"Account {chr(65 + i // 26)}{chr(65 + i % 26)} Group"
                for i, n in enumerate(random.Random(3).sample(list(clients.client_name), len(clients)))}
    for f in src.glob("*.csv"):
        df = pd.read_csv(f, dtype=str, keep_default_na=False)
        if "client_id" in df:
            df["client_id"] = df["client_id"].map(lambda x: id_map.get(x, x))
        if "client_name" in df:
            df["client_name"] = df["client_name"].map(name_map)
        df.to_csv(d / f.name, index=False, quoting=csv.QUOTE_MINIMAL)
    shutil.copytree(src / "meeting_notes", d / "meeting_notes")
    for f in ("sample_requests.json",):
        if (src / f).exists():
            shutil.copy(src / f, d / f)
    names = dict(zip(clients.client_id, clients.client_name))
    return {"dir": str(d), "id": id_map, "name": {cid: name_map[names[cid]] for cid in ids}, "orig": names}


def _normalise(md: str, cid: str, new_id: str, new_name: str, old_name: str) -> str:
    md = md.replace(new_id, cid).replace(new_name, old_name).replace(_slug(new_name), _slug(old_name))
    return re.sub(r"evidence: `[^`]+`", "evidence: <file>", md)


@pytest.mark.parametrize("cid", CLIENTS)
def test_renaming_clients_changes_nothing_but_the_names(renamed, cid, tmp_path):
    load_dataset.cache_clear()
    new_id, new_name, old_name = renamed["id"][cid], renamed["name"][cid], renamed["orig"][cid]
    for trigger in ("renewal", "at_risk"):
        a = run(cid, trigger, out_dir=tmp_path / "a", data_dir=str(DEFAULT_DATA_DIR))
        b = run(new_name, trigger, out_dir=tmp_path / "b", data_dir=renamed["dir"])
        assert b.client_id == new_id, "the renamed client must resolve by its new name"
        assert _normalise(b.markdown, cid, new_id, new_name, old_name) == \
            _normalise(a.markdown, cid, cid, old_name, old_name), f"{cid} {trigger}"
    load_dataset.cache_clear()


# ---- 2. data gaps: independent scan of the raw files --------------------------------------------

@pytest.fixture(scope="module")
def raw_gaps(raw):
    """client -> list of (what, token that must appear in the Data gaps section)."""
    gaps: dict[str, list[tuple[str, str]]] = {c: [] for c in CLIENTS}
    u = raw["usage_monthly"]
    for (cid, pid), g in u.drop_duplicates(["client_id", "product_id", "month"]).groupby(["client_id", "product_id"]):
        months = set(g.month)
        span = [str(p) for p in pd.period_range(min(months), max(months), freq="M")]
        for m in span:
            if m not in months:
                gaps[cid].append((f"{pid} missing {m}", m))
        if len(months) < 12:
            gaps[cid].append((f"{pid} short history", f"only {len(months)} months"))
        blank = g[(g.included_units == "") & (g.month == g.month.max())]
        if len(blank):
            gaps[cid].append((f"{pid} usage with no contract volume", pid))
    for table, key in (("contracts", "contract_id"), ("support_tickets", "ticket_id")):
        df = raw[table]
        for rid in df[df.duplicated(key)][key]:
            gaps[df[df[key] == rid].client_id.iloc[0]].append((f"duplicate {rid}", rid))
    dup = u[u.duplicated(["client_id", "product_id", "month"], keep=False)]
    for cid, g in dup.groupby("client_id"):
        gaps[cid].append(("duplicate usage rows", g.usage_id.iloc[0]))
    k = raw["contracts"].drop_duplicates("contract_id")
    for cid in CLIENTS:
        kk = k[k.client_id == cid]
        signed = kk[(kk.signed_date != "") & (kk.start_date <= "2026-11-01") & (kk.end_date >= "2026-11-01")]
        if signed.empty:
            gaps[cid].append(("no signed contract in force", "No signed contract"))
        if ((kk.signed_date == "")).any():
            gaps[cid].append(("contract awaiting signature", "awaiting signature"))
    notes = raw["meeting_notes_index"]
    for cid in CLIENTS:
        if notes[notes.client_id == cid].empty:
            gaps[cid].append(("no meeting notes", "No meeting notes"))
    return gaps


@pytest.fixture(scope="module")
def offline_runs(tmp_path_factory):
    load_dataset.cache_clear()
    out = tmp_path_factory.mktemp("gaps")
    return {(c, t): run(c, t, out_dir=out) for c in CLIENTS for t in TRIGGERS}


def test_scan_finds_the_known_problems(raw_gaps):
    """Guard the guard: the scan itself must see the problems documented for this data."""
    found = {c: {w for w, _ in v} for c, v in raw_gaps.items()}
    assert any("missing 2026-03" in w for w in found["C005"])
    assert any("short history" in w for w in found["C004"])
    assert "no signed contract in force" in found["C007"]
    assert any(w.startswith("duplicate") for w in found["C006"])
    assert any(w.startswith("duplicate") for w in found["C010"])


@pytest.mark.parametrize("cid", CLIENTS)
def test_every_raw_data_problem_is_disclosed(raw_gaps, offline_runs, cid):
    for t in TRIGGERS:
        gaps = offline_runs[(cid, t)].markdown.split("## Data gaps and confidence", 1)[1].split("## Verification")[0]
        missing = [what for what, token in raw_gaps[cid] if token not in gaps]
        assert not missing, f"{cid} {t}: not disclosed: {missing}"


@pytest.mark.parametrize("cid", CLIENTS)
def test_confidence_follows_the_stated_rule(offline_runs, cid):
    """Confidence is derived from the issues by the rule printed next to it, for every client."""
    q = offline_runs[(cid, "renewal")].evidence.by_tool("check_data_quality").output
    sev = [i["severity"] for i in q["issues"]]
    expected = "low" if "high" in sev or sev.count("medium") >= 4 else "medium" if "medium" in sev else "high"
    assert q["confidence"] == expected


# ---- 3. a sloppy model through the whole pipeline ------------------------------------------------

def _evidence(user: str) -> dict:
    return {i["tool"]: i for i in json.loads(user.split("EVIDENCE:\n", 1)[1])}


def sloppy_model(record: dict, only_bad: bool = False) -> ScriptedLLM:
    """Writes true claims plus the mistakes real models make; `record` collects which is which.
    Its repair step fails to fix anything, so every false claim must end up removed."""
    def responder(step, system, user, schema):
        if step == "plan":
            return {"extra_tools": [], "focus": [], "emphasis_note": ""}
        if step == "repair":
            failed = json.loads(user.split("FAILED CLAIMS:\n", 1)[1].split("\n\nEVIDENCE:")[0])
            return {"fixes": [{"path": f["path"], "text": f["text"], "citations": f["citations"], "drop": False}
                              for f in failed]}
        ev = _evidence(user)
        u, k, s = ev["get_usage_trend"], ev["get_contract_status"], ev["get_support_summary"]
        cu, ck, cs = (f"calc:{x['call_id']}" for x in (u, k, s))
        good, bad = [], []
        ps = [p for p in u["output"]["products"] if p.get("change_vs_last_year_pct")]
        for p in ps[:2]:
            c, pid = p["change_vs_last_year_pct"], p["product_id"]
            good.append((f"{pid} is {'down' if c < 0 else 'up'} {abs(c)}% vs the same months last year.", cu))
            bad.append((f"{pid} {'grew' if c < 0 else 'fell'} {abs(c)}% vs the same months last year.", cu))
            wrong_trend = {"growing": "declining", "declining": "growing", "stable": "declining"}.get(p["trend"])
            if wrong_trend:
                bad.append((f"{pid} usage is {wrong_trend}.", cu))
        for p in u["output"]["products"]:
            if p.get("trend") in ("growing", "declining", "stable"):
                good.append((f"{p['product_id']} usage is {p['trend']}.", cu))
            if p.get("recent_utilisation_pct"):
                good.append((f"{p['product_id']} runs at {p['recent_utilisation_pct']}% of included volume.", cu))
        cur = k["output"].get("current_contract")
        if cur:
            good.append((f"Contract {cur['contract_id']} ends {cur['end_date']} at ARR EUR {cur['arr_eur']:,}.", ck))
            bad.append((f"ARR is EUR {round(cur['arr_eur'] * 1.37 / 1000)}k.", ck))
            bad.append((f"Contract ends {int(cur['end_date'][:4]) + 1}{cur['end_date'][4:]}.", ck))
        if cur:
            good.append((f"The notice deadline is {cur['notice_deadline']}.", ck))
            good.append((f"{cur['days_to_end']} days remain on contract {cur['contract_id']}.", ck))
        so = s["output"]
        good.append((f"{so['tickets_in_window']} tickets in the last {so['window_days']} days.", cs))
        good.append((f"{so['p1_p2_in_window']} of them were P1 or P2.", cs))
        good.append((f"{so['tickets_in_previous_window']} tickets in the previous {so['window_days']} days.", cs))
        bad.append(("Send a post-mortem within seventeen days.", cs))
        bad.append(("Usage tripled after the summer.", cu))
        if only_bad:
            good = good[:1]
        record["good"], record["bad"] = [t for t, _ in good], [t for t, _ in bad]
        claims = [{"text": t, "citations": [c]} for t, c in good + bad]
        return {"headline": claims[0], "sections": [{"title": "Findings", "claims": claims[1:]}],
                "questions_for_rep": [], "next_steps": []}
    return ScriptedLLM(responder, Trace())


@pytest.mark.parametrize("cid", CLIENTS)
def test_sloppy_model_cannot_get_a_false_claim_into_a_briefing(cid, tmp_path):
    load_dataset.cache_clear()
    rec: dict = {}
    trigger = TRIGGERS[CLIENTS.index(cid) % len(TRIGGERS)]
    r = run(cid, trigger, "x", llm=sloppy_model(rec), out_dir=tmp_path)
    body = r.markdown.split("## Data gaps")[0]
    survived = [t for t in rec["bad"] if t.rstrip(".") in body]
    assert not survived, f"{cid}: false claims reached the briefing: {survived}"
    lost = [t for t in rec["good"] if t.rstrip(".") not in body]
    assert not lost, f"{cid}: true claims were removed: {lost}"
    assert "llm" in r.markdown.split("\n")[2], "the model's (repaired) draft should be used, not the fallback"
    assert r.verification["removed"] == len(rec["bad"])
    assert factcheck_files(r.paths["briefing"], r.paths["evidence"])["ok"]


@pytest.mark.parametrize("cid", ["C001", "C005", "C007", "C013"])
def test_mostly_false_draft_is_replaced_by_the_offline_writer(cid, tmp_path):
    """When most of the model's claims fail, the rep gets the deterministic briefing and is told so."""
    load_dataset.cache_clear()
    rec: dict = {}
    r = run(cid, "renewal", "x", llm=sloppy_model(rec, only_bad=True), out_dir=tmp_path)
    assert "fallback" in r.markdown.split("\n")[2]
    assert not [t for t in rec["bad"] if t.rstrip(".") in r.markdown]
    assert r.verification["claims_checked"] > 10 and r.verification["removed"] == 0
    assert factcheck_files(r.paths["briefing"], r.paths["evidence"])["ok"]
