"""Number extraction, verifier and the independent fact-checker."""
from decimal import Decimal

import pytest

from cia.evidence import EvidenceStore
from cia.factcheck import factcheck
from cia.numbers import date_supported, extract_tokens, number_supported
from cia.tools.base import ToolResult
from cia.verifier import remove_failed, verify


@pytest.mark.parametrize("text,dates,nums", [
    ("ARR EUR 752,000 (-22.6%)", set(), ["752000", "22.6"]),
    ("K-0002 U-00422 C009 P1 Q1 N-006", set(), []),
    ("ends 2027-01-31, window 2026-08", {"2027-01-31", "2026-08"}, []),
    ("3 tickets [calc:support#4] [ticket:T-0123]", set(), ["3"]),
    ("up +10% to 1.5.", set(), ["10", "1.5"]),
    ("score 16; >= 6", set(), ["16", "6"]),
])
def test_extract_tokens(text, dates, nums):
    d, n = extract_tokens(text)
    assert d == dates
    assert [str(x) for x in n] == nums


def test_rounding_to_written_precision_is_allowed():
    ev = {Decimal("22.6"), Decimal("132.7")}
    assert number_supported(Decimal("23"), ev)
    assert number_supported(Decimal("22.6"), ev)
    assert number_supported(Decimal("133"), ev)
    assert not number_supported(Decimal("22.7"), ev)
    assert not number_supported(Decimal("25"), ev)


def test_month_supported_by_date_in_month():
    assert date_supported("2026-10", {"2026-10-07"})
    assert not date_supported("2026-11", {"2026-10-07"})


@pytest.fixture
def ev():
    s = EvidenceStore()
    s.add(ToolResult("get_contract_status", {}, {"arr_eur": 752000, "end_date": "2027-01-31",
                                                 "change_pct": -28.0}, ["contracts:K-0002"]))
    s.add(ToolResult("get_support_summary", {}, {"tickets_in_window": 9, "avg_csat": 1.5}, ["ticket:T-0279"]))
    return s


def claim(text, *c):
    return {"text": text, "citations": list(c)}


def test_good_claims_pass(ev):
    draft = {"headline": claim("ARR is 752,000 and ends 2027-01-31.", "calc:contract_status#1"),
             "sections": [{"title": "S", "claims": [
                 claim("9 tickets, CSAT 1.5.", "calc:support_summary#2"),
                 claim("Proposal is -28% vs ARR.", "contracts:K-0002")]}],
             "questions_for_rep": [], "next_steps": []}
    assert all(c.ok for c in verify(draft, ev))


@pytest.mark.parametrize("c,problem", [
    (claim("ARR is 800,000.", "calc:contract_status#1"), "unsupported number 800000"),
    (claim("ARR is 752,000.", "calc:support_summary#2"), "miscited number 752000"),
    (claim("9 tickets.", "calc:nope#9"), "unknown citation"),
    (claim("9 tickets."), "no citation"),
    (claim("Ends 2027-02-28.", "calc:contract_status#1"), "unsupported date 2027-02-28"),
    (claim("CSAT 1.7.", "calc:support_summary#2"), "unsupported number 1.7"),
])
def test_bad_claims_are_caught(ev, c, problem):
    (chk,) = verify({"sections": [{"title": "S", "claims": [c]}]}, ev)
    assert not chk.ok
    assert any(problem in p for p in chk.problems), chk.problems


def test_remove_and_flag_policies(ev):
    draft = {"headline": claim("ARR 752,000.", "calc:contract_status#1"),
             "sections": [{"title": "S", "claims": [claim("ARR 1,000,000.", "calc:contract_status#1"),
                                                    claim("9 tickets.", "calc:support_summary#2")]}],
             "questions_for_rep": [], "next_steps": [claim("Do X by 2030-01-01.", "calc:contract_status#1")]}
    checks = verify(draft, ev)
    clean, dropped = remove_failed(draft, checks, "remove")
    assert len(dropped) == 2
    assert [c["text"] for c in clean["sections"][0]["claims"]] == ["9 tickets."]
    assert clean["next_steps"] == []
    flagged, _ = remove_failed(draft, checks, "flag")
    assert flagged["sections"][0]["claims"][0]["flagged"]
    assert len(flagged["sections"][0]["claims"]) == 2


def test_factcheck_on_markdown():
    evidence = [{"call_id": "usage_trend#3", "tool": "get_usage_trend",
                 "output": {"change": -36.3, "window": "2026-08 to 2026-10"}, "source_ids": ["usage:U-1"]}]
    good = "# T\n*As of 2026-11-01*\n\n**LIVE_DATA -36.3% [calc:usage_trend#3]**\n- window 2026-08 [usage:U-1]\n"
    assert factcheck(good, evidence)["ok"]
    bad = good + "- LIVE_DATA fell 41% [calc:usage_trend#3]\n- no cite here 36.3\n- x [calc:other#1]\n"
    r = factcheck(bad, evidence)
    assert [n for n, _ in r["unsupported_numbers"]] == ["41"]
    assert len(r["uncited_lines"]) == 1
    assert r["bad_citations"][0][0] == "calc:other#1"


def test_factcheck_ignores_verification_section_and_rep_quote():
    evidence = [{"call_id": "a#1", "tool": "t", "output": {"x": 1}, "source_ids": []}]
    md = "# T\n> Rep asked: about +10% growth\n- x 1 [calc:a#1]\n## Verification\n\n32 claims checked\n"
    assert factcheck(md, evidence)["ok"]


# ---- formats real models produce (regression: first live Groq run lost all 36 claims) ----

@pytest.mark.parametrize("raw,expected", [
    (["contract_status#2"], ["calc:contract_status#2"]),
    (["contract_status#2, opportunities#5"], ["calc:contract_status#2", "calc:opportunities#5"]),
    (["[calc:usage_trend#3]", "opp:O\u20110001"], ["calc:usage_trend#3", "opp:O-0001"]),
    (["calc:risk#9; note:N-003"], ["calc:risk#9", "note:N-003"]),
    (["calc:a#1", "calc:a#1"], ["calc:a#1"]),
    (["made up"], ["made", "up"]),          # not rescued: still fails as unknown citations
])
def test_normalize_citations(raw, expected):
    from cia.verifier import normalize_citations
    assert normalize_citations(raw) == expected


def test_unicode_hyphens_are_not_numbers():
    d, n = extract_tokens("O\u20110001 proposes \u221228% (\u2011210,500) on 2026\u201112\u201102")
    assert [str(x) for x in n] == ["28", "210500"]
    assert d == {"2026-12-02"}


def test_groq_style_draft_passes_after_normalisation(ev):
    from cia.verifier import normalize_draft
    draft = {"headline": claim("ARR 752000 EUR, ends 2027\u201101\u201131.", "contract_status#1"),
             "sections": [{"title": "S", "claims": [
                 claim("9 tickets; CSAT 1.5.", "support_summary#2, contract_status#1")]}],
             "questions_for_rep": [], "next_steps": []}
    assert all(c.ok for c in verify(normalize_draft(draft), ev))
    assert draft["headline"]["citations"] == ["calc:contract_status#1"]


def test_rounding_half_up_is_accepted():
    from decimal import Decimal as D
    from cia.numbers import number_supported
    assert number_supported(D("4755"), {D("4754.5")})       # people round halves up
    assert number_supported(D("6.3"), {D("6.25")})
    assert not number_supported(D("6.4"), {D("6.25")})


def test_tools_round_half_up():
    from cia.tools.base import pct_change, r1
    assert pct_change(476, 448) == 6.3       # 6.25% (Python's round() gives 6.2)
    assert r1(342 / 480 * 100) == 71.3       # 71.25
    assert pct_change(-1, 2) == -150.0 and r1(-2.25) == -2.3


def test_priority_words_are_ticket_labels_not_counts():
    """Real Groq false alarm on C005: 'priority 3' was read as the number 3."""
    from cia.numbers import extract_tokens, normalize_text
    assert "P3" in normalize_text("Both tickets were priority 3 feature requests.")
    assert "P2" in normalize_text("no Priority-2 tickets")
    assert 3 not in extract_tokens("Both tickets were priority 3 feature requests.")[1]
