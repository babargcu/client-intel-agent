"""Orchestrator: resolve -> plan -> specialists (parallel) -> write -> verify -> repair -> render.

    request ──► resolve_client ──► planner (config [+ LLM]) ──► tools in parallel ──► EvidenceStore
                                                                                        │
          briefing.md + evidence.json + trace.json ◄── render ◄── verifier ◄── writer (LLM | template)
                                                                     │  ▲
                                                                     └──┘ repair once, then remove/flag
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from .data import ROOT, load_dataset
from .evidence import EvidenceStore
from .llm import BaseLLM, LLMError, Trace
from .planner import load_config, load_triggers, make_plan
from .render import render_markdown
from .template_writer import write_template
from .tools import REGISTRY, ToolContext, resolve_client
from .verifier import normalize_draft, remove_failed, verify
from .writer import repair_llm, write_llm


class ResolutionError(ValueError):
    def __init__(self, message: str, result: dict[str, Any]):
        super().__init__(message)
        self.result = result


@dataclass
class RunResult:
    client_id: str
    trigger: str
    markdown: str
    draft: dict[str, Any]
    evidence: EvidenceStore
    verification: dict[str, Any]
    trace: Trace
    plan: dict[str, Any]
    paths: dict[str, str]


def _is_injected(draft: dict[str, Any], path: str) -> bool:
    from .writer import _get
    c = _get(draft, path)
    return bool(isinstance(c, dict) and c.get("_injected"))


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def run(client: str, trigger: str, rep_context: str = "", *, llm: BaseLLM | None = None,
        out_dir: Path | str | None = None, config: dict[str, Any] | None = None,
        triggers: dict[str, Any] | None = None, data_dir: str | None = None,
        trace: Trace | None = None, inject_faults: bool = False) -> RunResult:
    t_start = time.time()
    cfg = config or load_config()
    trg = triggers or load_triggers()
    trace = trace or (llm.trace if llm else Trace())
    ds = load_dataset(data_dir)
    as_of = date.fromisoformat(str(cfg.get("as_of", "2026-11-01")))

    # 1. resolve the client
    res = resolve_client(ds, client)
    trace.add(kind="step", step="resolve_client", seconds=0.0, result=res["status"])
    if res["status"] != "resolved":
        names = ", ".join(f"{m['client_id']} {m['client_name']}" for m in res["matches"])
        raise ResolutionError(f"Client '{client}' is {res['status'].replace('_', ' ')}."
                              + (f" Candidates: {names}" if names else ""), res)
    cid = res["matches"][0]["client_id"]
    ctx = ToolContext(ds, cid, as_of, cfg)
    ev = EvidenceStore()
    profile = ev.add(REGISTRY["get_client_profile"](ctx))

    # 2. plan
    t0 = time.time()
    plan = make_plan(trigger, trg, rep_context, profile.output, llm)
    trace.add(kind="step", step="plan", seconds=round(time.time() - t0, 2), planner=plan.planner,
              tools=plan.tools, rejected_tools=plan.rejected_tools)

    # 3. specialists in parallel (deterministic, read-only)
    def call(name):
        t = time.time()
        r = REGISTRY[name](ctx)
        return name, r, round(time.time() - t, 3)

    todo = [t for t in plan.tools if t != "get_client_profile"]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(call, todo))
    for name, r, secs in results:  # add in plan order -> stable call ids
        ev.add(r)
        trace.add(kind="tool", step=name, call_id=r.call_id, seconds=secs, source_rows=len(r.source_ids))

    # 4. write
    vcfg = cfg.get("verifier", {})
    writer_name = "template"
    t0 = time.time()
    draft = None
    if llm is not None:
        try:
            draft = write_llm(llm, plan, ev, profile.output["client_name"], rep_context,
                              compact=bool(cfg.get("llm", {}).get("compact_evidence", True)))
            writer_name = f"llm ({llm.name})"
        except LLMError as e:
            trace.add(kind="step", step="write_llm_failed", seconds=0.0, error=str(e))
            writer_name = "template (LLM failed: see trace)"
    if draft is None:
        draft = write_template(plan, ev)
    normalize_draft(draft)
    trace.add(kind="step", step="write", writer=writer_name, seconds=round(time.time() - t0, 2))
    injected: list[dict[str, Any]] = []
    if inject_faults:
        from .redteam import inject
        injected = inject(draft, ev)
        trace.add(kind="step", step="redteam_inject", seconds=0.0, faults=[f["_fault"] for f in injected])

    # 5. verify -> repair -> policy
    checks = verify(draft, ev)
    first_pass = sum(c.ok for c in checks)
    n_claims = len(checks)
    failed_first = {c.path for c in checks if not c.ok}
    inj_paths = {c.path for c in checks if _is_injected(draft, c.path)}
    inj_detected = len(inj_paths & failed_first)
    failed = [c for c in checks if not c.ok]
    rounds = 0
    while failed and llm is not None and rounds < int(vcfg.get("max_repair_rounds", 1)):
        rounds += 1
        try:
            draft = repair_llm(llm, draft, failed, ev)
        except LLMError as e:
            trace.add(kind="step", step="repair_failed", seconds=0.0, error=str(e))
            break
        normalize_draft(draft)
        checks = verify(draft, ev)
        failed = [c for c in checks if not c.ok]
    repaired = len(failed_first & {c.path for c in checks if c.ok})

    # Quality guard: if most of the model's claims still fail, the draft is unusable. Use the
    # deterministic writer instead of handing the rep a near-empty page, and say so.
    min_ratio = float(vcfg.get("min_pass_ratio", 0.5))
    real = [c for c in checks if c.path not in inj_paths]
    if llm is not None and real and sum(c.ok for c in real) / len(real) < min_ratio:
        trace.add(kind="step", step="quality_guard", seconds=0.0,
                  detail=f"only {sum(c.ok for c in real)} of {len(real)} model claims verified; "
                         "fell back to the template writer", failed_examples=[c.to_dict() for c in failed[:5]])
        writer_name = f"template (fallback: {writer_name} draft failed verification)"
        draft = normalize_draft(write_template(plan, ev))
        if inject_faults:
            from .redteam import inject
            injected = inject(draft, ev)
        checks = verify(draft, ev)
        n_claims, first_pass, repaired = len(checks), sum(c.ok for c in checks), 0
        failed_first = set()
        inj_paths = {c.path for c in checks if _is_injected(draft, c.path)}
        inj_detected = sum(1 for c in checks if c.path in inj_paths and not c.ok)
    mode = vcfg.get("on_failure", "remove")
    inj_repaired = sum(1 for c in checks if c.path in inj_paths and c.ok)
    draft, dropped = remove_failed(draft, checks, mode)
    verification = {
        "claims_checked": n_claims, "passed_first_pass": first_pass, "repaired": repaired, "repair_rounds": rounds,
        "removed": len(dropped) if mode == "remove" else 0, "flagged": len(dropped) if mode == "flag" else 0,
        "removed_claims": dropped if mode == "remove" else [], "flagged_claims": dropped if mode == "flag" else [],
        "final_checks": [c.to_dict() for c in verify(draft, ev)], "policy": mode,
    }
    if inject_faults:
        verification["redteam"] = {
            "injected": len(inj_paths), "detected": inj_detected,   # failed the first check
            "repaired": inj_repaired,                               # model fixed it (e.g. correct citation)
            "removed": inj_detected - inj_repaired if mode == "remove" else 0,
            "faults": [f["_fault"] for f in injected]}
    trace.add(kind="step", step="verify", seconds=0.0, **{k: v for k, v in verification.items()
                                                         if k not in ("final_checks", "removed_claims",
                                                                      "flagged_claims")})

    # 6. render + persist
    out = Path(out_dir) if out_dir else ROOT / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{cid}_{_slug(profile.output['client_name'])}_{trigger}"
    md_path, ev_path, tr_path = out / f"{stem}.md", out / f"{stem}.evidence.json", out / f"{stem}.trace.json"
    meta = {"client_id": cid, "client_name": profile.output["client_name"], "trigger": trigger,
            "as_of": as_of.isoformat(), "writer": writer_name, "evidence_file": ev_path.name,
            "account_owner": profile.output["account_owner"], "rep_context": rep_context}
    md = render_markdown(meta, draft, ev, verification)
    md_path.write_text(md, encoding="utf-8")
    ev.dump(ev_path)
    trace.add(kind="step", step="total", seconds=round(time.time() - t_start, 2))
    tr = {"request": {"client": client, "trigger": trigger, "rep_context": rep_context},
          "resolved": res, "plan": plan.to_dict(), "writer": writer_name, "verification": verification,
          "steps": trace.steps, "totals": trace.totals(), "draft": draft}
    tr_path.write_text(json.dumps(tr, indent=2, default=str), encoding="utf-8")
    return RunResult(cid, trigger, md, draft, ev, verification, trace, plan.to_dict(),
                     {"briefing": str(md_path), "evidence": str(ev_path), "trace": str(tr_path)})
