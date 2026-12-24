"""Evaluation / regression run.

    python eval/run_eval.py            # offline (template writer), no key needed
    python eval/run_eval.py --live     # Claude writer (needs ANTHROPIC_API_KEY)
    python eval/run_eval.py --live --judge   # + LLM-as-judge rubric scores

For every run it records verifier stats and an *independent* fact check of the
persisted briefing (numbers/dates not in any tool output, unresolvable
citations, uncited claim lines). It then runs a mutation test: corrupt numbers
in each briefing and measure how many corruptions the fact checker catches.
Results go to eval/results.md and eval/results.json; briefings to outputs/eval/.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from cia.factcheck import CIT_RE, factcheck  # noqa: E402
from cia.llm import Trace, make_llm  # noqa: E402
from cia.numbers import NUM_RE  # noqa: E402
from cia.orchestrator import run  # noqa: E402
from cia.planner import load_config, load_prompt  # noqa: E402

# Clients chosen to cover the data traps: declining + complaints (C001), growing + overage (C002),
# note-vs-data conflict (C003), short history (C004), missing month (C005), no signed contract (C007).
MATRIX_CLIENTS = ["C001", "C002", "C003", "C004", "C005", "C007"]
MATRIX_TRIGGERS = ["renewal", "meeting_prep", "upsell", "at_risk"]

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {k: {"type": "object", "properties": {"score": {"type": "integer"}, "why": {"type": "string"}},
                       "required": ["score", "why"], "additionalProperties": False}
                   for k in ["trigger_fit", "actionability", "honesty", "concision", "clarity"]},
    "required": ["trigger_fit", "actionability", "honesty", "concision", "clarity"],
    "additionalProperties": False,
}


def mutate_numbers(md: str, rng: random.Random, n: int = 5) -> list[str]:
    """Return up to n copies of md, each with ONE number in a claim line changed."""
    body = md.split("## Verification")[0]
    lines = body.splitlines()
    sites = []
    for i, ln in enumerate(lines):
        if not CIT_RE.search(ln) or ln.startswith("**Confidence"):
            continue
        text = CIT_RE.sub(lambda m: " " * len(m.group(0)), ln)  # never mutate inside citations
        for m in NUM_RE.finditer(re.sub(r"^\s*\d+\.", "  ", text)):
            if re.search(r"\d{4}-\d{2}", ln[max(0, m.start() - 8): m.end() + 3]):
                continue  # skip date components
            sites.append((i, m.start(), m.end(), m.group(0)))
    rng.shuffle(sites)
    out = []
    for i, s, e, tok in sites[:n]:
        num = float(tok.replace(",", ""))
        new = num * rng.choice([1.07, 0.93, 1.5]) + rng.choice([0, 1])
        new_tok = f"{new:.1f}" if "." in tok else f"{int(round(new)):,}" if "," in tok else str(int(round(new)))
        if new_tok == tok:
            continue
        mutated = lines.copy()
        mutated[i] = mutated[i][:s] + new_tok + mutated[i][e:]
        out.append("\n".join(mutated) + "\n## Verification\n")
    return out


SWAP = {"declining": "growing", "growing": "declining", "stable": "declining", "fell": "grew", "grew": "fell",
        "down": "up", "up": "down", "decline": "growth"}


def mutate_claims(draft: dict, rng: random.Random, n: int = 5) -> tuple[list[dict], list[dict]]:
    """Corrupt claims of the final (all-verified) draft, for the in-pipeline verifier:
    (number changed by 7-50%) and (meaning changed: sign or trend word flipped, numbers kept)."""
    from cia.verifier import iter_claims
    claims = [c for _, c in iter_claims(draft) if isinstance(c, dict) and c.get("citations")]
    nums, meaning = [], []
    for c in rng.sample(claims, len(claims)):
        sites = [m for m in NUM_RE.finditer(c["text"])
                 if not re.search(r"\d{4}-\d{2}", c["text"][max(0, m.start() - 8): m.end() + 3])]
        if sites and len(nums) < n:
            m = rng.choice(sites)
            tok = m.group(0)
            new = float(tok.replace(",", "")) * rng.choice([1.07, 0.93, 1.5]) + rng.choice([0, 1])
            new_tok = f"{new:.1f}" if "." in tok else f"{int(round(new)):,}" if "," in tok else str(int(round(new)))
            if new_tok != tok:
                nums.append({**c, "text": c["text"][:m.start()] + new_tok + c["text"][m.end():]})
        signed = re.search(r"(?<![\w.])([+-])(\d+(?:\.\d+)?%)", c["text"])
        word = re.search(r"\b(" + "|".join(SWAP) + r")\b", c["text"])
        if len(meaning) < n and (signed or word):
            if signed:
                t = c["text"][:signed.start()] + ("-" if signed.group(1) == "+" else "+") + c["text"][signed.start() + 1:]
            else:
                t = c["text"][:word.start()] + SWAP[word.group(1)] + c["text"][word.end():]
            meaning.append({**c, "text": t})
    return nums, meaning


def _caught_by_verifier(claims: list[dict], ev_store) -> int:
    from cia.verifier import verify
    if not claims:
        return 0
    return sum(not c.ok for c in verify({"sections": [{"title": "m", "claims": claims}]}, ev_store))


def judge(llm, md: str, trigger: str, rep_context: str) -> dict:
    user = f"TRIGGER: {trigger}\nREP CONTEXT: {rep_context or '(none)'}\n\nBRIEFING:\n{md}"
    return llm.json("judge", load_prompt("judge"), user, JUDGE_SCHEMA)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "outputs" / "eval"))
    args = ap.parse_args()
    from cia.cli import load_dotenv
    load_dotenv()
    cfg = load_config()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    requests = [(q["client"], q["trigger"], q.get("rep_context", ""), q["request_id"])
                for q in json.loads((ROOT / "data/starter_pack/sample_requests.json").read_text())]
    requests += [(c, t, "", f"M-{c}-{t}") for c in MATRIX_CLIENTS for t in MATRIX_TRIGGERS]

    rng = random.Random(7)
    rows, totals = [], {"mutations": 0, "caught": 0}
    judge_llm = make_llm(cfg["llm"], False, Trace()) if args.judge else None
    for client, trigger, ctx, rid in requests:
        llm = make_llm(cfg["llm"], False, Trace()) if args.live else None
        t0 = time.time()
        try:
            r = run(client, trigger, ctx, llm=llm, out_dir=out)
        except Exception as e:  # report, don't hide, failures
            rows.append({"id": rid, "client": client, "trigger": trigger, "error": f"{type(e).__name__}: {e}"})
            continue
        ev = json.loads(Path(r.paths["evidence"]).read_text())
        fc = factcheck(r.markdown, ev)
        muts = mutate_numbers(r.markdown, rng)
        results = [factcheck(m, ev) for m in muts]
        caught_global = sum(1 for x in results if x["unsupported_numbers"])
        caught = sum(1 for x in results if x["unsupported_numbers"] or x["not_in_cited_evidence"])
        totals["mutations"] += len(muts)
        totals["caught"] += caught
        totals["caught_global"] = totals.get("caught_global", 0) + caught_global
        vn, vm = mutate_claims(r.draft, rng)
        for key, group in (("v_num", vn), ("v_meaning", vm)):
            totals[key] = totals.get(key, 0) + len(group)
            totals[key + "_caught"] = totals.get(key + "_caught", 0) + _caught_by_verifier(group, r.evidence)
        v = r.verification
        row = {"id": rid, "client": f"{r.client_id}", "trigger": trigger, "writer": "llm" if llm else "template",
               "claims": v["claims_checked"], "first_pass": v["passed_first_pass"], "repaired": v["repaired"],
               "removed": v["removed"], "removed_claims": v["removed_claims"],
               "fc_unsupported_numbers": len(fc["unsupported_numbers"]),
               "fc_unsupported_dates": len(fc["unsupported_dates"]),
               "fc_bad_citations": len(fc["bad_citations"]), "fc_uncited_lines": len(fc["uncited_lines"]),
               "fc_not_in_cited_evidence": len(fc["not_in_cited_evidence"]),
               "fc_details": {k: fc[k] for k in ("unsupported_numbers", "unsupported_dates", "bad_citations",
                                                  "uncited_lines", "not_in_cited_evidence")},
               "mutations": len(muts), "mutations_caught": caught,
               "seconds": round(time.time() - t0, 2), **{f"tok_{k}": v_ for k, v_ in r.trace.totals().items()
                                                         if k in ("input_tokens", "output_tokens", "cost_usd")},
               "briefing": Path(r.paths["briefing"]).name}
        if judge_llm:
            try:
                row["judge"] = judge(judge_llm, r.markdown, trigger, ctx)
            except Exception as e:
                row["judge"] = {"error": str(e)}
        rows.append(row)
        print(f"{rid:<22} {row['client']} {trigger:<13} claims={row['claims']:>3} removed={row['removed']} "
              f"factcheck={'OK' if fc['ok'] else 'FAIL'} mutations caught {caught}/{len(muts)}")

    (ROOT / "eval" / "results.json").write_text(json.dumps({"rows": rows, "totals": totals}, indent=2,
                                                           default=str), encoding="utf-8")
    write_report(rows, totals, args)
    return 0 if all("error" not in r and r["fc_unsupported_numbers"] == 0
                    and r["fc_not_in_cited_evidence"] == 0 for r in rows) else 1


def _pct(a, b) -> str:
    return f"{a / b * 100:.1f}%" if b else "n/a"


def write_report(rows, totals, args) -> None:
    ok = [r for r in rows if "error" not in r]
    L = ["# Evaluation results", "",
         f"Mode: **{'live LLM writer' if args.live else 'offline template writer'}**"
         f"{' + LLM judge' if args.judge else ''}. Runs: {len(rows)} "
         f"({len(ok)} completed, {len(rows) - len(ok)} errors). Generated by `python eval/run_eval.py"
         f"{' --live' if args.live else ''}{' --judge' if args.judge else ''}`.", "",
         "## Factual checks (independent, on the saved files)", "",
         f"- Claims checked by the in-pipeline verifier: {sum(r['claims'] for r in ok)}; passed first time: "
         f"{sum(r['first_pass'] for r in ok)}; repaired: {sum(r['repaired'] for r in ok)}; "
         f"removed: {sum(r['removed'] for r in ok)}.",
         f"- Numbers in final briefings not found in any tool output: "
         f"**{sum(r['fc_unsupported_numbers'] for r in ok)}**; unsupported dates: "
         f"{sum(r['fc_unsupported_dates'] for r in ok)}; unresolvable citations: "
         f"{sum(r['fc_bad_citations'] for r in ok)}; uncited claim lines: {sum(r['fc_uncited_lines'] for r in ok)}.",
         f"- Numbers present in the evidence but not in the evidence the line cites: "
         f"{sum(r['fc_not_in_cited_evidence'] for r in ok)}.",
         f"- Mutation test ({totals['mutations']} briefing copies, each with one number changed by 7-50%): "
         f"**{totals['caught']} detected ({_pct(totals['caught'], totals['mutations'])})** with the "
         f"citation-scoped check; {totals.get('caught_global', 0)} ({_pct(totals.get('caught_global', 0), totals['mutations'])}) "
         "with the global 'appears in any tool output' check alone. Inspected misses are all corruptions that "
         "land on another value in the same cited tool output, mostly small counts (tickets, months, peers), "
         "e.g. '1 were P1/P2' changed to '2'. This independent check only compares values; the in-pipeline "
         "verifier (below) also checks which item a figure belongs to.",
         f"- In-pipeline verifier, same kind of corruption applied to verified claims: "
         f"**{totals.get('v_num_caught', 0)} of {totals.get('v_num', 0)} number changes caught "
         f"({_pct(totals.get('v_num_caught', 0), totals.get('v_num', 0))})**, and "
         f"**{totals.get('v_meaning_caught', 0)} of {totals.get('v_meaning', 0)} meaning changes caught "
         f"({_pct(totals.get('v_meaning_caught', 0), totals.get('v_meaning', 0))})** (sign or trend word "
         "flipped with the numbers left intact, e.g. 'declining' -> 'growing').", "",
         "## Per run", "",
         "| Run | Client | Trigger | Claims | 1st pass | Repaired | Removed | Unsupported nums | Mutations caught | s |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if "error" in r:
            L.append(f"| {r['id']} | {r['client']} | {r['trigger']} | ERROR: {r['error']} |||||||")
            continue
        L.append(f"| {r['id']} | {r['client']} | {r['trigger']} | {r['claims']} | {r['first_pass']} | "
                 f"{r['repaired']} | {r['removed']} | {r['fc_unsupported_numbers']} | "
                 f"{r['mutations_caught']}/{r['mutations']} | {r['seconds']} |")
    removed = [(r["id"], c) for r in ok for c in r["removed_claims"]]
    if removed:
        L += ["", "## Claims removed by the verifier", ""]
        L += [f"- {rid}: \"{c['text']}\" - {'; '.join(c['problems'])}" for rid, c in removed]
    judged = [r for r in ok if isinstance(r.get("judge"), dict) and "error" not in r["judge"]]
    if judged:
        keys = ["trigger_fit", "actionability", "honesty", "concision", "clarity"]
        L += ["", "## LLM judge (1-5)", "", "| Run | " + " | ".join(keys) + " |", "|---|" + "---|" * len(keys)]
        for r in judged:
            L.append(f"| {r['id']} | " + " | ".join(str(r["judge"][k]["score"]) for k in keys) + " |")
        L.append("| **mean** | " + " | ".join(f"{sum(r['judge'][k]['score'] for r in judged) / len(judged):.2f}"
                                             for k in keys) + " |")
    if args.live:
        L += ["", f"Total LLM cost: ${sum(r.get('tok_cost_usd', 0) for r in ok):.3f}, input tokens "
                  f"{sum(r.get('tok_input_tokens', 0) for r in ok)}, output tokens "
                  f"{sum(r.get('tok_output_tokens', 0) for r in ok)}."]
    (ROOT / "eval" / "results.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
