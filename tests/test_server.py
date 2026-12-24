"""Web UI server: endpoints, errors, jobs, static files (real HTTP on a random local port)."""
import sys
import threading
import time

import httpx
import pytest

from cia import server


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    server.OUT_DIR = tmp_path_factory.mktemp("ui")
    srv = server.make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for k in ("GROQ_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(k, raising=False)


def test_binds_to_localhost_only():
    srv = server.make_server(0)
    assert srv.server_address[0] == "127.0.0.1"
    srv.server_close()


@pytest.mark.parametrize("path,ctype,needle", [
    ("/", "text/html", "Generate briefing"), ("/app.js", "text/javascript", "renderMarkdown"),
    ("/styles.css", "text/css", "--accent"),
])
def test_static_files(base, path, ctype, needle):
    r = httpx.get(base + path)
    assert r.status_code == 200 and r.headers["content-type"].startswith(ctype) and needle in r.text


@pytest.mark.parametrize("path", ["/../README.md", "/server.py", "/web/app.js", "/%2e%2e/config/agent.yaml"])
def test_no_other_files_served(base, path):
    assert httpx.get(base + path).status_code == 404


def test_meta(base):
    m = httpx.get(base + "/api/meta").json()
    assert len(m["clients"]) == 25
    assert {t["id"] for t in m["triggers"]} >= {"renewal", "meeting_prep", "upsell", "at_risk"}
    assert m["providers"] == {"offline": True, "groq": False, "anthropic": False}
    assert len(m["samples"]) == 5


def test_brief_offline(base):
    r = httpx.post(base + "/api/brief", json={"client": "C001", "trigger": "at_risk",
                                              "context": "worried", "mode": "offline"}, timeout=60)
    assert r.status_code == 200
    d = r.json()
    assert d["markdown"].startswith("# ") and "> Rep asked: worried" in d["markdown"]
    assert d["factcheck"]["ok"] and d["verification"]["removed"] == 0
    assert [e["tool"] for e in d["evidence"]] == d["plan"]["tools"]
    assert d["trace"]["totals"]["tool_calls"] > 5
    assert d["files"]["briefing"].endswith(".md")


@pytest.mark.parametrize("body,code,needle", [
    ({"client": "Sport", "trigger": "renewal"}, 409, "ambiguous"),
    ({"client": "Nobody Ltd", "trigger": "renewal"}, 404, "not found"),
    ({"client": "C001", "trigger": "party"}, 400, "Unknown trigger"),
    ({"client": "", "trigger": "renewal"}, 400, "required"),
    ({"client": "C001", "trigger": "renewal", "mode": "groq"}, 400, "No API key"),
    ({"client": "C001", "trigger": "renewal", "mode": "gpt9"}, 400, "unknown mode"),
])
def test_brief_errors(base, body, code, needle):
    r = httpx.post(base + "/api/brief", json=body, timeout=60)
    assert r.status_code == code and needle in r.json()["error"]


def test_ambiguous_returns_candidates(base):
    d = httpx.post(base + "/api/brief", json={"client": "Sport", "trigger": "renewal"}).json()
    assert len(d["resolution"]["matches"]) >= 2


def test_bad_json(base):
    r = httpx.post(base + "/api/brief", content=b"{nope", headers={"Content-Type": "application/json"})
    assert r.status_code == 400


def test_portfolio(base):
    rows = httpx.get(base + "/api/portfolio", timeout=60).json()["rows"]
    assert len(rows) == 25 and {"risk_score", "growth_score", "confidence"} <= set(rows[0])


def test_jobs_whitelist_and_lifecycle(base, monkeypatch):
    monkeypatch.setitem(server.JOB_COMMANDS, "tests", [sys.executable, "-c", "print('hello from job')"])
    assert httpx.post(base + "/api/jobs", json={"kind": "rm -rf /"}).status_code == 400
    assert httpx.post(base + "/api/jobs", json={"kind": "eval_live"}).status_code == 400  # no key
    r = httpx.post(base + "/api/jobs", json={"kind": "tests"})
    assert r.status_code == 202
    jid = r.json()["id"]
    for _ in range(100):
        job = httpx.get(f"{base}/api/jobs/{jid}").json()
        if job["status"] != "running":
            break
        time.sleep(0.1)
    assert job["status"] == "passed" and "hello from job" in job["output"]
    assert httpx.get(base + "/api/jobs/nope").status_code == 404


def test_one_job_at_a_time(base, monkeypatch):
    monkeypatch.setitem(server.JOB_COMMANDS, "tests", [sys.executable, "-c", "import time; time.sleep(1.5)"])
    assert httpx.post(base + "/api/jobs", json={"kind": "tests"}).status_code == 202
    assert httpx.post(base + "/api/jobs", json={"kind": "tests"}).status_code == 409
    time.sleep(2)


def test_brief_redteam_flag(base):
    r = httpx.post(base + "/api/brief", json={"client": "C001", "trigger": "renewal", "mode": "offline",
                                              "redteam": True}, timeout=60).json()
    assert r["verification"]["redteam"]["detected"] == 5
    assert "redteam" not in httpx.post(base + "/api/brief", json={"client": "C001", "trigger": "renewal"},
                                       timeout=60).json()["verification"]
