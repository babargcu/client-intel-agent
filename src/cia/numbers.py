"""Number extraction shared by the verifier and the evaluation.

The same tokenizer is applied to briefing text and to tool outputs, so what
counts as "a number" is identical on both sides.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Iterable

CITATION_RE = re.compile(r"\[[^\[\]]*\]")
DATE_RE = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b")
# A number not glued to a letter/ID on the left (excludes P1, Q1, K-0002, U-00422, client IDs)
NUM_RE = re.compile(r"(?<![A-Za-z0-9_#.])(?<![A-Za-z0-9]-)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![A-Za-z0-9_]|-\d)")


def strip_citations(text: str) -> str:
    return CITATION_RE.sub(" ", text)


DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"})


def normalize_text(text: str) -> str:
    """Models often write typographic hyphens/minus signs and space-separated thousands ('5 000')."""
    t = text.translate(DASHES).replace("\u00a0", " ").replace("\u202f", " ").replace("\u2009", " ")
    t = re.sub(r"(?<=\d) (?=\d{3}\b)", "", t)
    # "priority 3" is the ticket label P3, not a count: treat it like the data writes it.
    return re.sub(r"\bpriority[ -]?([1-4])\b", r"P\1", t, flags=re.I)


# Abbreviated amounts: 752k, EUR 2.5m, 1.2 million. Checked with a tolerance of half the last written digit.
ABBR_RE = re.compile(r"(?<![A-Za-z0-9_.,])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?(k|m|bn|thousand|million|billion)\b", re.I)
MULT = {"k": 1000, "thousand": 1000, "m": 10**6, "million": 10**6, "bn": 10**9, "billion": 10**9}
# Numbers written as words are checked like digits ("one" is left out: too common in ordinary prose).
WORD_NUMS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
             "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
             "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
             "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
             "hundred": 100, "dozen": 12}
WORD_UNITS = {"thousand": 1000, "million": 10**6, "billion": 10**9}
_W = "|".join(list(WORD_NUMS) + ["one", "zero"] + list(WORD_UNITS))
# a run of number words: "seven hundred fifty-two thousand five hundred", "forty-eight", "twelve"
WORD_RE = re.compile(rf"\b(?:{_W})(?:(?:[\s-]+|\s+and\s+)(?:{_W}))*\b", re.I)


def words_to_number(phrase: str) -> int | None:
    vals = {**WORD_NUMS, "one": 1, "zero": 0}
    total = current = 0
    words = re.findall(r"[a-z]+", phrase.lower())
    if len(words) == 1 and words[0] in ("one", "zero", "thousand", "million", "billion", "hundred"):
        return None  # a lone "one"/"hundred" is ordinary prose, not a figure
    for w in words:
        if w == "and":
            continue
        if w == "hundred":
            current = (current or 1) * 100
        elif w in WORD_UNITS:
            total += (current or 1) * WORD_UNITS[w]
            current = 0
        elif w in vals:
            current += vals[w]
    return total + current
# Multiplicative claims need a matching % change in the evidence (doubled ~ +100%).
MULTIPLIERS = {"doubled": (90, 110), "doubling": (90, 110), "tripled": (190, 210), "tripling": (190, 210),
               "halved": (-55, -45), "halving": (-55, -45)}
MULTIPLIER_RE = re.compile(r"\b(" + "|".join(MULTIPLIERS) + r")\b", re.I)

PCT_RE = re.compile(r"(?<![A-Za-z0-9_.])([+-])?\s?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s?(%|per ?cent|pct)", re.I)
UP_WORDS = {"up", "grew", "grown", "growing", "growth", "increase", "increased", "increasing", "rose", "risen",
            "rise", "rising", "higher", "gain", "gained", "jumped", "jump", "climbed", "surged", "more"}
DOWN_WORDS = {"down", "fell", "fallen", "falling", "fall", "drop", "dropped", "dropping", "decline", "declined",
              "declining", "decrease", "decreased", "decreasing", "lower", "reduction", "reduced", "cut",
              "shrank", "shrunk", "lost", "loss", "less", "fewer", "contracted", "slid", "slipped"}


MONEY_BEFORE = re.compile(r"(EUR|€|euros?)\s*$", re.I)
MONEY_AFTER = re.compile(r"^\s*(EUR|euros?)\b", re.I)


def extract_amounts(text: str) -> list[tuple[Decimal, Decimal, str, bool]]:
    """Abbreviated amounts as (value, tolerance, as written). `as written` keeps the bare number,
    so a figure stated with its unit word ('27.6 million impressions' for a unit in millions) matches."""
    text = strip_citations(normalize_text(text))
    out = []
    t = DATE_RE.sub(" ", text)
    for m in ABBR_RE.finditer(t):
        num, unit = Decimal(m.group(1).replace(",", "")), MULT[m.group(2).lower()]
        tol = Decimal(1).scaleb(-_decimals(num)) / 2 * unit
        money = bool(MONEY_BEFORE.search(t[max(0, m.start() - 8):m.start()]) or MONEY_AFTER.match(t[m.end():]))
        out.append((num * unit, tol, m.group(0), money))
    return out


def amount_supported(value: Decimal, tol: Decimal, evidence: set[Decimal], raw: str = "",
                     money: bool = False) -> bool:
    """Accept the full value (752k = 752000), the value in thousands (usage units are often
    'thousands', so '4,755.7 k calls' restates 4755.7), or the bare written number when the word is
    the unit itself ('27.6 million impressions' for a unit in millions)."""
    if any(abs(e - value) <= tol for e in evidence):
        return True
    if money:  # EUR 752k must be 752000; the unit readings below are for usage volumes only
        return False
    if any(abs(e * 1000 - value) <= tol for e in evidence):
        return True
    m = re.match(r"[\d,.]+", raw)
    return bool(m) and number_supported(Decimal(m.group(0).replace(",", "")), evidence)


def extract_directed_pcts(text: str) -> list[tuple[Decimal, str, str]]:
    """Percentages whose direction the text states: (absolute value, '+' or '-', as written).

    Direction comes from an explicit sign, else a direction word right after ("200% increase"),
    else the nearest direction word before it since the previous number ("fell 36.3%")."""
    text = DATE_RE.sub(" ", strip_citations(normalize_text(text)))
    out, prev_end = [], 0
    for m in PCT_RE.finditer(text):
        val = abs(Decimal(m.group(2).replace(",", "") + (m.group(3) or "")))
        direction = None
        if m.group(1):
            direction = m.group(1)
        else:
            after = re.findall(r"[A-Za-z]+", text[m.end():m.end() + 25].lower())[:2]
            before = re.findall(r"[A-Za-z]+", text[prev_end:m.start()].lower())[-6:]
            for words in (after, list(reversed(before))):
                for w in words:
                    if w in UP_WORDS or w in DOWN_WORDS:
                        direction = "+" if w in UP_WORDS else "-"
                        break
                if direction:
                    break
        if direction:
            out.append((val, direction, m.group(0).strip()))
        prev_end = m.end()
    return out


def extract_pcts(text: str) -> list[Decimal]:
    """Every percentage written in the text (absolute values)."""
    t = DATE_RE.sub(" ", strip_citations(normalize_text(text)))
    return [Decimal(m.group(2).replace(",", "") + (m.group(3) or "")) for m in PCT_RE.finditer(t)]


TREND_WORDS = {"growing": "growing", "shrinking": "declining", "declining": "declining",
               "stable": "stable", "flat": "stable"}
TREND_RE = re.compile(r"\b(" + "|".join(TREND_WORDS) + r")\b", re.I)


def extract_trend_words(text: str) -> set[str]:
    """Trend labels a sentence asserts (growing / declining / stable)."""
    return {TREND_WORDS[w.lower()] for w in TREND_RE.findall(strip_citations(normalize_text(text)))}


def extract_multipliers(text: str) -> list[str]:
    return [m.group(1).lower() for m in MULTIPLIER_RE.finditer(strip_citations(normalize_text(text)))]


def extract_tokens(text: str) -> tuple[set[str], list[Decimal]]:
    """Return (date tokens, numeric values) found in free text (citations removed).
    Abbreviated amounts (752k) are excluded here; see extract_amounts."""
    text = strip_citations(normalize_text(text))
    dates = set(DATE_RE.findall(text))
    rest = ABBR_RE.sub(" ", DATE_RE.sub(" ", text))
    nums: list[Decimal] = []
    for m in WORD_RE.finditer(rest):
        v = words_to_number(m.group(0))
        if v is not None:
            nums.append(Decimal(v))
    rest = WORD_RE.sub(" ", rest)
    for m in NUM_RE.finditer(rest):
        raw = m.group(1).replace(",", "") + (m.group(2) or "")
        try:
            nums.append(Decimal(raw))
        except InvalidOperation:
            continue
    return dates, nums


def walk_values(obj: Any) -> Iterable[Any]:
    if isinstance(obj, dict):
        for v in obj.values():
            yield from walk_values(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from walk_values(v)
    else:
        yield obj


def evidence_tokens(obj: Any) -> tuple[set[str], set[Decimal]]:
    """All dates and absolute numeric values in a (nested) tool output."""
    dates: set[str] = set()
    nums: set[Decimal] = set()
    for v in walk_values(obj):
        if isinstance(v, bool) or v is None:
            continue
        if isinstance(v, (int, float)):
            if v != v:  # NaN
                continue
            nums.add(abs(Decimal(str(v))))
        elif isinstance(v, str):
            d, n = extract_tokens(v)
            dates |= d
            nums |= {abs(x) for x in n}
    return dates, nums


def _decimals(x: Decimal) -> int:
    exp = x.as_tuple().exponent
    return max(0, -exp) if isinstance(exp, int) else 0


def number_supported(value: Decimal, evidence: set[Decimal]) -> bool:
    """True if `value` equals an evidence number, allowing rounding to value's precision."""
    if value in evidence:
        return True
    places = _decimals(value)
    q = Decimal(1).scaleb(-places)
    for e in evidence:
        try:  # people round halves up (4754.5 -> 4755); also accept banker's rounding
            if e.quantize(q, rounding=ROUND_HALF_UP) == value or e.quantize(q) == value:
                return True
        except InvalidOperation:
            continue
    return False


def date_supported(token: str, dates: set[str]) -> bool:
    if token in dates:
        return True
    # a month "2026-10" is supported by any date inside that month
    return len(token) == 7 and any(d.startswith(token) for d in dates)
