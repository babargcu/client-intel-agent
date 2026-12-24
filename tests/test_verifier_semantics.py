"""The verifier against realistic model mistakes, built from each client's own evidence.

A number that exists somewhere in the evidence can still be wrong: wrong product, wrong direction,
an abbreviation that hides a bad value, a figure written in words. Each attack below is generated
for every client, and each correct paraphrase must keep passing (no false alarms).
Real model output (tests/fixtures/model_outputs, written by a live Groq model) is replayed too.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from cia.evidence import EvidenceStore
from cia.numbers import number_supported
from cia.orchestrator import run
from cia.tools.base import ToolResult
from cia.verifier import verify

CLIENTS = [f"C{i:03d}" for i in range(1, 26)]
FIXTURES = Path(__file__).parent / "fixtures" / "model_outputs"
WORDS = {7: "seven", 9: "nine", 11: "eleven", 13: "thirteen", 17: "seventeen", 19: "nineteen"}


@pytest.fixture(scope="module")
def evidence(tmp_path_factory):
    out = tmp_path_factory.mktemp("sem")
    return {c: run(c, "renewal", out_dir=out).evidence for c in CLIENTS}


def check(ev: EvidenceStore, text: str, *tools: str) -> list[str]:
    cits = [f"calc:{ev.by_tool(t).call_id}" for t in tools]
    (c,) = verify({"sections": [{"title": "t", "claims": [{"text": text, "citations": cits}]}]}, ev)
    return c.problems


def usage_products(ev):
    return [p for p in ev.by_tool("get_usage_trend").output["products"] if p.get("change_vs_last_year_pct")]


def scope_nums(ev, *tools):
    return ev.scope_tokens([f"calc:{ev.by_tool(t).call_id}" for t in tools])[1]


def attacks(ev: EvidenceStore) -> list[tuple[str, str, tuple[str, ...]]]:
    """(kind, sentence, cited tools): every sentence here is false and must be rejected."""
    out = []
    ps = usage_products(ev)
    for p in ps[:2]:
        c, pid = p["change_vs_last_year_pct"], p["product_id"]
        out.append(("sign flipped in words", f"{pid} {'grew' if c < 0 else 'fell'} {abs(c)}% vs last year.",
                    ("get_usage_trend",)))
        out.append(("sign flipped explicitly", f"{pid}: {-c:+}% vs the same months last year.", ("get_usage_trend",)))
    for a, b in zip(ps, ps[1:]):
        other = abs(Decimal(str(b["change_vs_last_year_pct"])))
        own = {abs(Decimal(str(v))) for v in a.values() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        if not number_supported(other, own):
            out.append(("figure of a different product", f"{a['product_id']} changed by {other}% vs last year.",
                        ("get_usage_trend",)))
            break
    k = ev.by_tool("get_contract_status").output
    cur = k.get("current_contract")
    if cur:
        from cia.numbers import amount_supported
        allnums = ev.all_tokens()[1]
        wrong = next(v for f in (1.13, 1.37, 0.71, 1.59, 0.83)
                     if not amount_supported(Decimal(v := round(cur["arr_eur"] * f / 1000)) * 1000, Decimal(500),
                                             allnums, money=True))
        out.append(("abbreviated wrong amount", f"ARR is EUR {wrong}k.", ("get_contract_status",)))
        y, rest = cur["end_date"][:4], cur["end_date"][4:]
        out.append(("wrong year", f"The contract ends on {int(y) + 1}{rest}.", ("get_contract_status",)))
    nums = scope_nums(ev, "get_support_summary")
    n = next(v for v in WORDS if Decimal(v) not in nums)
    out.append(("invented number in words", f"Send a post-mortem within {WORDS[n]} days.", ("get_support_summary",)))
    if not any(90 <= c <= 110 for c in _changes(ev)):
        out.append(("unsupported 'doubled'", "Usage doubled compared with last year.", ("get_usage_trend",)))
    allnums = ev.all_tokens()[1]
    v = next(x for x in (15, 35, 45, 65, 85) if not number_supported(Decimal(x), allnums))
    out.append(("number echoed from the rep's own words", f"They will accept a {v}% price increase.",
                ("get_contract_status",)))
    return out


def _changes(ev):
    ents, free = ev.entity_scope([f"calc:{ev.by_tool('get_usage_trend').call_id}"])
    return set(free["changes"]).union(*(e["changes"] for e in ents.values()))


def truths(ev: EvidenceStore) -> list[tuple[str, str, tuple[str, ...]]]:
    """Correct paraphrases in the styles models actually use: every one must pass."""
    out = []
    for p in usage_products(ev)[:2]:
        c, pid = p["change_vs_last_year_pct"], p["product_id"]
        out += [(f"{pid} {'fell' if c < 0 else 'grew'} {abs(c)}% vs last year.", ("get_usage_trend",)),
                (f"{pid}: {c:+}% vs the same months last year.", ("get_usage_trend",)),
                (f"{pid} is {'down' if c < 0 else 'up'} {abs(c)} per cent year on year.", ("get_usage_trend",))]
        if p.get("recent_monthly_avg"):
            out.append((f"{pid} averages {p['recent_monthly_avg']:,} {p['usage_unit']} a month.", ("get_usage_trend",)))
    cur = ev.by_tool("get_contract_status").output.get("current_contract")
    if cur:
        arr = cur["arr_eur"]
        out += [(f"ARR is EUR {arr:,}.", ("get_contract_status",)),
                (f"ARR is EUR {arr / 1000:g}k.", ("get_contract_status",)),
                (f"ARR is EUR {arr:,}".replace(",", " ") + ".", ("get_contract_status",)),
                (f"Contract {cur['contract_id']} ends {cur['end_date']} ({cur['days_to_end']} days).",
                 ("get_contract_status",))]
        for line in cur["products"][:1]:
            out.append((f"{line['product_id']} is on contract {cur['contract_id']}, which ends {cur['end_date']}.",
                        ("get_contract_status",)))
    s = ev.by_tool("get_support_summary").output
    out.append((f"{s['tickets_in_window']} tickets in the last {s['window_days']} days.", ("get_support_summary",)))
    return out


@pytest.mark.parametrize("cid", CLIENTS)
def test_every_realistic_mistake_is_caught(evidence, cid):
    ev = evidence[cid]
    cases = attacks(ev)
    assert len(cases) >= 3
    missed = [(kind, text) for kind, text, tools in cases if not check(ev, text, *tools)]
    assert not missed, f"{cid}: verifier accepted false claims: {missed}"


@pytest.mark.parametrize("cid", CLIENTS)
def test_correct_paraphrases_are_not_rejected(evidence, cid):
    ev = evidence[cid]
    wrong = [(text, check(ev, text, *tools)) for text, tools in truths(ev)]
    wrong = [w for w in wrong if w[1]]
    assert not wrong, f"{cid}: verifier rejected true claims: {wrong}"


def test_attack_kinds_are_all_exercised(evidence):
    kinds = {k for ev in evidence.values() for k, _, _ in attacks(ev)}
    assert kinds >= {"sign flipped in words", "sign flipped explicitly", "figure of a different product",
                     "abbreviated wrong amount", "wrong year", "invented number in words",
                     "unsupported 'doubled'", "number echoed from the rep's own words"}


# ---- real model output --------------------------------------------------------------------------

def _claims_from_markdown(md: str) -> list[dict]:
    body = md.split("## Data gaps")[0].split("\n", 3)[-1]
    claims = []
    for line in body.splitlines():
        cits = re.findall(r"\[([^\[\]]+)\]", line)
        if not cits:
            continue
        text = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", re.sub(r"\[[^\[\]]+\]", "", line)).replace("**", "").strip()
        claims.append({"text": text, "citations": [c for x in cits for c in x.split()]})
    return claims


def _store(path: Path) -> EvidenceStore:
    ev = EvidenceStore()
    for e in json.loads(path.read_text(encoding="utf-8")):
        r = ToolResult(e["tool"], e["inputs"], e["output"], e["source_ids"])
        r.call_id = e["call_id"]
        ev.calls.append(r)
    return ev


MODEL_RUNS = sorted(FIXTURES.glob("*.md"))


@pytest.mark.parametrize("md", MODEL_RUNS, ids=[p.stem for p in MODEL_RUNS])
def test_real_model_briefings_still_verify(md):
    """Briefings a live model wrote (and the verifier accepted) must keep passing as the checks
    get stricter: real phrasing like 'seven hundred fifty-two thousand euros', '4,755.7 k calls'."""
    ev = _store(md.parent / (md.stem + ".evidence.json"))
    claims = _claims_from_markdown(md.read_text(encoding="utf-8"))
    assert len(claims) >= 5
    bad = [(c.text, c.problems) for c in verify({"sections": [{"title": "t", "claims": claims}]}, ev) if not c.ok]
    assert not bad


@pytest.mark.parametrize("md", MODEL_RUNS, ids=[p.stem for p in MODEL_RUNS])
def test_tampered_real_model_briefing_is_caught(md):
    """Take sentences a real model wrote and tamper with them the way a model goes wrong:
    flip the direction of a percentage, swap a trend label. The verifier must notice each one."""
    from cia.numbers import PCT_RE, extract_directed_pcts  # noqa: F401
    ev = _store(md.parent / (md.stem + ".evidence.json"))
    claims = _claims_from_markdown(md.read_text(encoding="utf-8"))
    tampered = []
    for c in claims:
        directed = extract_directed_pcts(c["text"])
        if directed and not re.search(r"\b(doubl|tripl|halv)", c["text"]):
            val, sign, _ = directed[0]
            m = next(m for m in PCT_RE.finditer(c["text"])
                     if Decimal(m.group(2).replace(",", "") + (m.group(3) or "")) == val)
            flipped = f" {'-' if sign == '+' else '+'}{val}%"
            text = c["text"][:m.start()] + flipped + c["text"][m.end():]
            # drop the direction words too, so only the explicit (now wrong) sign states direction
            text = re.sub(r"\b(grew|rose|increase[ds]?|up|fell|declined|decrease[ds]?|down|growth|decline)\b",
                          "changed", text)
            tampered.append(dict(c, text=text))
            break
    swap = {"growing": "declining", "declining": "growing", "stable": "declining"}
    for c in claims:
        w = re.search(r"\b(growing|declining|stable)\b", c["text"])
        if w and re.search(r"\b[A-Z][A-Z_]{3,}\b", c["text"]):
            tampered.append(dict(c, text=c["text"][:w.start()] + swap[w.group(1)] + c["text"][w.end():]))
            break
    if not tampered:
        pytest.skip("nothing directional to tamper with in this briefing")
    missed = [t["text"] for t, chk in zip(tampered, verify({"sections": [{"title": "t", "claims": tampered}]}, ev))
              if chk.ok]
    assert not missed
