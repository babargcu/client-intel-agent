"""Tiny local web UI + JSON API (standard library only).

    python -m cia serve            # http://127.0.0.1:8000

Binds to localhost only. Endpoints:
  GET  /api/meta                 clients, triggers, which providers have keys
  POST /api/brief                {client, trigger, context, mode: offline|groq|anthropic, redteam?: bool}
  GET  /api/portfolio            risk/growth table rows
  POST /api/jobs                 {kind: tests|eval|eval_live} -> {id}; runs a fixed command
  GET  /api/jobs/<id>            status + output so far
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .data import ROOT, load_dataset
from .factcheck import factcheck
from .llm import LLMError, Trace, make_llm
from .orchestrator import ResolutionError, run
from .planner import UnknownTrigger, load_config, load_triggers

WEB = Path(__file__).parent / "web"
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/styles.css": ("styles.css", "text/css")}
OUT_DIR = ROOT / "outputs" / "ui"

# Only these commands can be started from the UI (no user input reaches the command line).
JOB_COMMANDS: dict[str, list[str]] = {
    "tests": [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--color=no"],
    "eval": [sys.executable, "eval/run_eval.py"],
    "eval_live": [sys.executable, "eval/run_eval.py", "--live"],
}
JOBS: dict[str, dict[str, Any]] = {}
_RUN_LOCK = threading.Lock()  # the pipeline shares a dataset cache; keep briefing runs one at a time


def providers() -> dict[str, bool]:
    return {"offline": True, "groq": bool(os.environ.get("GROQ_API_KEY")),
            "anthropic": bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))}


def meta() -> dict[str, Any]:
    ds = load_dataset()
    trg = load_triggers()
    return {"clients": [{"client_id": r.client_id, "client_name": r.client_name, "segment": r.segment,
                         "tier": r.tier} for _, r in ds["clients"].iterrows()],
            "triggers": [{"id": k, "question": v["question"]} for k, v in trg.items()],
            "providers": providers(),
            "samples": json.loads((ROOT / "data/starter_pack/sample_requests.json").read_text(encoding="utf-8"))}


def brief(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    client, trigger = str(body.get("client", "")).strip(), str(body.get("trigger", "")).strip()
    context, mode = str(body.get("context", "")), body.get("mode", "offline")
    redteam = bool(body.get("redteam"))
    if not client or not trigger:
        return 400, {"error": "client and trigger are required"}
    if mode not in providers():
        return 400, {"error": f"unknown mode {mode}"}
    if not providers()[mode]:
        return 400, {"error": f"No API key set for {mode}. Set it in the terminal before `cia serve`."}
    cfg = load_config()
    try:
        llm = make_llm(cfg["llm"], mode == "offline", Trace(), None if mode == "offline" else mode)
        with _RUN_LOCK:
            r = run(client, trigger, context, llm=llm, out_dir=OUT_DIR, config=cfg, inject_faults=redteam)
    except ResolutionError as e:
        return 404 if e.result["status"] == "not_found" else 409, {"error": str(e), "resolution": e.result}
    except UnknownTrigger as e:
        return 400, {"error": str(e)}
    except LLMError as e:
        return 502, {"error": str(e)}
    trace = json.loads(Path(r.paths["trace"]).read_text(encoding="utf-8"))
    evidence = r.evidence.to_json()
    return 200, {"client_id": r.client_id, "trigger": trigger, "markdown": r.markdown,
                 "verification": {k: v for k, v in r.verification.items() if k != "final_checks"},
                 "factcheck": factcheck(r.markdown, json.loads(json.dumps(evidence, default=str))),
                 "plan": r.plan, "evidence": json.loads(json.dumps(evidence, default=str)),
                 "trace": {"steps": trace["steps"], "totals": trace["totals"], "writer": trace["writer"]},
                 "files": {k: _display_path(v) for k, v in r.paths.items()}}


def _display_path(p: str) -> str:
    try:
        return str(Path(p).relative_to(ROOT))
    except ValueError:
        return str(p)


def portfolio() -> dict[str, Any]:
    from .portfolio import portfolio_rows
    with _RUN_LOCK:
        return {"rows": portfolio_rows(load_config())}


def start_job(kind: str) -> tuple[int, dict[str, Any]]:
    if kind not in JOB_COMMANDS:
        return 400, {"error": f"unknown job {kind}"}
    if kind == "eval_live" and not (providers()["groq"] or providers()["anthropic"]):
        return 400, {"error": "eval_live needs GROQ_API_KEY or ANTHROPIC_API_KEY"}
    if any(j["status"] == "running" for j in JOBS.values()):
        return 409, {"error": "a job is already running"}
    jid = uuid.uuid4().hex[:8]
    job = {"id": jid, "kind": kind, "status": "running", "output": "", "returncode": None}
    JOBS[jid] = job

    def worker():
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"}
        try:
            p = subprocess.Popen(JOB_COMMANDS[kind], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            for line in p.stdout:
                job["output"] += line
            job["returncode"] = p.wait()
            job["status"] = "passed" if job["returncode"] == 0 else "failed"
        except OSError as e:
            job["output"] += f"\n{e}"
            job["status"] = "failed"
        if kind.startswith("eval"):
            res = ROOT / "eval" / "results.md"
            job["results_md"] = res.read_text(encoding="utf-8") if res.exists() else ""

    threading.Thread(target=worker, daemon=True).start()
    return 202, {"id": jid}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # keep the terminal quiet
        pass

    def _send(self, code: int, body: Any, ctype: str = "application/json") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict[str, Any]:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 100_000:
            raise ValueError("request too large")
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError as e:
            raise ValueError("invalid JSON") from e

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in STATIC:
            name, ctype = STATIC[path]
            return self._send(200, (WEB / name).read_bytes(), ctype)
        if path == "/api/meta":
            return self._send(200, meta())
        if path == "/api/portfolio":
            return self._send(200, portfolio())
        if path.startswith("/api/jobs/"):
            job = JOBS.get(path.rsplit("/", 1)[1])
            return self._send(200, job) if job else self._send(404, {"error": "no such job"})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        try:
            body = self._body()
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        if self.path == "/api/brief":
            try:
                code, out = brief(body)
            except Exception as e:  # surface unexpected errors to the UI instead of a dropped connection
                code, out = 500, {"error": f"{type(e).__name__}: {e}"}
            return self._send(code, out)
        if self.path == "/api/jobs":
            code, out = start_job(str(body.get("kind", "")))
            return self._send(code, out)
        self._send(404, {"error": "not found"})


def make_server(port: int = 8000) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(port: int = 8000) -> None:
    srv = make_server(port)
    print(f"Client intelligence UI: http://127.0.0.1:{port}  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
