# Client intelligence agent

Given a client (name as a rep types it, or ID) and a trigger (`renewal`, `meeting_prep`, `upsell`, `at_risk`),
the agent gathers evidence from the starter data with deterministic tools, writes a one-page briefing in
which every claim is cited, verifies every number and citation against the evidence, and saves the
briefing, the evidence (all tool outputs with their source row IDs) and a run trace.

## Run it

```bash
pip install -r requirements.txt                # Python 3.11+
export GROQ_API_KEY=...                        # free key from console.groq.com (or ANTHROPIC_API_KEY). Optional

cd client-intel-agent
export PYTHONPATH=src                           # Windows PowerShell: $env:PYTHONPATH="src"
python -m cia brief "Halden Bet" at_risk --context "Usage feels down and they have been complaining"
python -m cia brief C009 upsell
python -m cia batch data/starter_pack/sample_requests.json
python -m cia portfolio                         # all 25 clients ranked by risk and growth
python -m cia serve                             # web UI: http://127.0.0.1:8000
python -m pytest -q                             # 518 tests, offline, ~8 min
python eval/run_eval.py [--live] [--judge]      # evaluation / regression run -> eval/results.md
```

**Web UI** (`python -m cia serve`, then open http://127.0.0.1:8000). It's a plain HTML/CSS/JS page
(`src/cia/web/`) on Python's built-in HTTP server, so there are no extra dependencies, and it listens on
localhost only. You can:
- generate a briefing (any client/trigger, offline, Groq or Claude) and click any citation to open the
  exact evidence behind it;
- see the verifier and independent fact-check results, every tool output, and the step-by-step trace;
- browse a sortable portfolio of all clients (click a row for its at-risk briefing);
- run the test suite or the evaluation with a button and watch the output stream in.

Deep links such as `/#client=C001&trigger=at_risk` open and run that briefing directly.

Outputs go to `outputs/` as `<client>_<trigger>.md`, `.evidence.json` and `.trace.json`.

**Which model.** The agent picks the model from whichever key is set:
- `GROQ_API_KEY` (free, https://console.groq.com/keys): `openai/gpt-oss-120b` through Groq's
  OpenAI-compatible API. Free-tier rate limits are handled by waiting and retrying.
- `ANTHROPIC_API_KEY` (paid): Claude (`claude-opus-5-5` by default; `CIA_MODEL=claude-haiku-5-5` is
  far cheaper and enough for this job).
- No key, or `--offline`: the configuration planner and a deterministic template writer. The tools, verifier,
  data-gaps section, evidence and trace are identical in all three modes.

Force a provider with `CIA_PROVIDER=groq|anthropic` and a model with `CIA_MODEL`. Each report sends about
5,000-6,000 tokens of evidence to the model.

The sample outputs in `outputs/` were produced **offline**. The Groq path has since been run live from the
web UI (11 briefings, `openai/gpt-oss-120b`, free tier); those briefings are kept in
`tests/fixtures/model_outputs/` as a regression set. The Claude path is tested only against a scripted model.

## Design

```
request ─► resolve_client ─► planner ─► specialist tools (parallel) ─► EvidenceStore
                                                                          │
 briefing.md / evidence.json / trace.json ◄─ render ◄─ verifier ◄─ writer ┘
                                                          │   ▲
                                                          └───┘ one repair round, then remove (or flag)
```

| Step | What it does | Model? |
|---|---|---|
| `resolve_client` | Exact ID/name, then token and fuzzy match. Stops and lists candidates when ambiguous or unknown, never guesses. | No |
| Planner | Base plan per trigger from `config/triggers.yaml` (tools, section order, emphasis). With rep context and a key, Claude may **add** tools and focus points; output is validated against the tool registry and can't drop base tools. Falls back to config on any error. | Optional |
| Tools (`src/cia/tools/`) | Profile, contract/renewal, usage trend, white-space, support, opportunities, notes, data quality, note-vs-data conflicts, risk and growth scoring. Pure functions over cleaned data; JSON out, with the source row IDs used. Run in parallel. | **Never** |
| Writer | Claude gets the plan and the evidence JSON and returns a structured draft (JSON schema): headline, sections of claims, questions for the rep, next steps. Each claim has citations. Offline: rule-based template writer. | Yes |
| Verifier | Per claim: ≥1 citation; every citation resolves to a tool call (`calc:usage_trend#3`) or a source row in this run (`contracts:K-0002`); every number and date appears in the outputs **of the evidence the claim cites** (rounding to the written precision allowed). Separates *unsupported* (in no output) from *miscited* (exists, but not where cited). | No |
| Repair / policy | Failed claims go back to Claude once with the specific problems. Whatever still fails is **removed** and listed under "Verification" at the end of the briefing (`verifier.on_failure: flag` keeps it, marked unverified). | Yes (repair) |
| Data gaps | "Data gaps and confidence" is rendered **deterministically** from `check_data_quality`, so it can't be dropped or softened by the writer. | No |

**Why these choices**
- *The model never sees a number it could have computed.* Every metric (YoY change, utilisation, overage,
  notice deadline, peer adoption) is in a tool output. The writer prompt forbids arithmetic, and the
  verifier enforces it: a derived number not in the evidence fails.
- *Remove, not flag, by default*: a rep will repeat a number in front of a client, so an unverifiable figure
  is worse than a missing one. One repair round fixes the common failures (wrong citation, rounding) at
  low cost. Removed claims stay visible at the end of the briefing, so nothing disappears silently.
- *Seasonality-safe trends*: the recent 3 months are compared with the same months last year (the trend
  label uses this) and with the previous 3 months. Many clients dip every summer, so a plain
  quarter-on-quarter comparison would mislead.
- *Contract truth from dates*: the contract in force is worked out from dates and signature, not the
  `status` label. A `pending_signature` contract is never treated as in force.
- *Generality*: no client-specific code. Trigger behaviour is configuration, thresholds and keyword
  vocabularies are in `config/agent.yaml`, and a test fails if a client ID or name appears in the code,
  config or prompts. `qbr` is an example trigger added through configuration only.

**Data handling (found by profiling the data first)**

| Issue in the data | Handling |
|---|---|
| Duplicate contract `K-0010`, ticket `T-0281`, usage `U-00422`/`U-01991` (same client/product/month) | Deduplicated in code, recorded as a data issue, shown in the client's data-gaps section |
| C005 has no usage rows for 2026-03 (all products) | Reported as unknown, not zero; any window containing a missing month gets no % change |
| C004 has 2 months of history | No YoY comparison; flagged "short history" |
| C007: contract expired 2026-09-30, renewal `K-0045` unsigned, usage continues with blank included volume | "No signed contract in force" + "usage without contract" (high severity → low confidence); comparison labelled vs *last signed* ARR |
| Brenmoor note N-006 says streaming is "up massively"; metered STREAM is -22.6% vs last year (+24.0% vs previous 3 months: seasonal) | `check_note_conflicts` raises it as a question for the rep and doesn't pick a side |
| Status labels vs dates, ARR vs sum of line fees, CRM opps past their close date, sparse CSAT, no notes | Checked for every client; flagged where they occur |

## Evaluation (`eval/results.md`)

29 runs: the 5 sample requests plus 6 clients chosen to cover the data traps (C001, C002, C003, C004,
C005, C007) × the 4 triggers. Offline mode. Every run is checked **independently on the saved files**
(`src/cia/factcheck.py` re-reads the Markdown and the evidence JSON; it doesn't reuse the draft).

| Check | Result |
|---|---|
| Numbers in briefings not found in any tool output | **0** (543 claims) |
| Dates not in any tool output / unresolvable citations / uncited claim lines | 0 / 0 / 0 |
| Numbers present in the evidence but not in what the line cites | 0 |
| Mutation test on the saved Markdown (independent check): one number changed by 7–50% | **88.0%** detected with citation scoping (72.8% with the global check only) |
| Same corruption sent through the in-pipeline verifier | **88.7%** of number changes caught |
| Meaning changed, numbers kept (sign or trend word flipped, e.g. "declining" → "growing") | **95.7%** caught by the verifier |

**Failures found and what they taught me**
- The mutation test shows the main weakness of value-level checking. The misses I inspected are
  corruptions that land on another real value in the same cited output, mostly small counts (`1 were
  P1/P2` → `2`, "3 of 5 peers" → "3 of 2"), plus words changed inside a quoted meeting note, which has no
  figure to check against. Catching those needs claim-to-field binding (next steps).
- The first live Groq run lost all 36 claims: the verifier was too strict about citation format
  (`contract_status#2` without `calc:`, two citations in one string, Unicode hyphens), and the repair
  request exceeded the free tier's 8,000 tokens/minute. Fixed with citation normalisation, a compact
  evidence view for the model, and a quality guard that falls back to the offline writer if most claims fail.
- Adversarial tests then showed that a number that exists *somewhere* can still be wrong. Six realistic
  model mistakes passed the verifier: wrong product ("STREAM fell 40%" when 40% is ODDS_LIVE), flipped
  sign ("grew 36.3%" for −36.3%), wrong trend word, "EUR 999k", "within seven days", "doubled". The verifier
  now binds figures to the product/ticket/contract a sentence names, checks direction and trend words,
  parses abbreviations and number words (Groq really writes "seven hundred fifty-two thousand euros"), and
  requires a percentage to match a percentage. All 259 sentences of the live Groq briefings still pass.
- The all-client oracle found a rounding bug: Python's `round()` turned 6.25% into 6.2% (it rounds halves
  to even, on binary floats). Tools now round half-up with `Decimal`.
- Building it caught three real bugs, each now covered by a test: (1) the agent recommended "a larger in-play
  allowance" to Halden, a client *cutting* in-play, because its overage months were earlier in the year
  (volume upsell now requires high utilisation *now* and a non-declining trend); (2) the fact checker
  counted Markdown list numbers ("1.") as figures; (3) client names had leaked into CLI docstrings,
  caught by the generalisation guard.
- Known false positive: the portfolio's risk keywords flag Corvane for "budget", taken from a note about a
  *past* declined proposal. Keyword matching on notes is crude; it is one low-weight signal, and the
  LLM writer reads the full notes.
- Not yet measured: the full live evaluation and LLM-as-judge scores (`--live --judge`); the free Groq
  tier's per-minute limit makes a 29-run live eval slow. The two `live` tests skip without a key.

**Tests (518, offline, `python -m pytest -q`).** Organised around the brief's requirements:

| Requirement | Tests |
|---|---|
| Numbers right | `test_oracle_all_clients.py`: contract, usage (every product), overage, missing months, support, CRM and notes recomputed from the raw CSVs with plain pandas for **all 25 clients**; tool unit tests on a synthetic dataset for edge cases |
| Verifier catches mistakes | `test_verifier_semantics.py`: for every client, 8 kinds of realistic false claim built from its own evidence must be rejected and correct paraphrases (model styles: "752k", "per cent", "5 000", number words) must pass; the real Groq briefings must keep passing, and tampered copies of them must be caught |
| General, no client logic | `test_requirements.py`: every client renamed with a shuffled new ID; briefings must be identical apart from names. Plus the source-code guard |
| Gaps stated honestly | `test_requirements.py`: an independent scan of the raw files (missing months, short history, duplicates, unsigned/expired contracts, usage without contract volume, no notes); each finding must appear in that client's Data gaps section for every trigger; confidence must follow its stated rule |
| Orchestrated, safe whatever the model does | `test_requirements.py`: a sloppy scripted model runs the full pipeline for all 25 clients; none of its false claims survive, all true ones do, the fact check passes; a mostly-false draft falls back to the offline writer. `test_e2e.py`: all 125 client × trigger runs verified and fact-checked, repair/remove/flag policies, red-team mode, CLI, determinism |
| Plumbing | Groq client against a fake server (schema fallback, rate-limit retry, bad key, request too large); web server endpoints, job whitelist, static-file restriction |

## Known limitations
- The Groq path has been run live only from the web UI (11 briefings); the Claude path has not been run
  against the real API. The full live evaluation has not been run.
- The verifier checks values, the item a sentence names, percentage direction and trend words, but not
  full meaning: two equal small counts can't be told apart, a sentence that names no item isn't bound to
  one, product *names* (not IDs) aren't recognised, and claims with no numbers ("they are happy") are
  checked only for a valid citation. Paraphrased meaning is left to the prompt and the judge.
- Note-vs-data conflicts and note risk signals use keyword vocabularies from config: transparent and
  general, but they will miss paraphrases and catch some irrelevant mentions (as with Corvane above).
- White-space fit and risk/growth scores are transparent heuristics with hand-set weights, not trained models.
- Single as-of date from config; no live data, auth or multi-user concerns.

## Next steps to production
1. Bind each claim to evidence fields (`calc:usage_trend#3/products/STREAM/change_vs_last_year_pct`), so
   the verifier checks the exact value (closes the small-count gap), and add an LLM entailment check for
   claims without numbers.
2. Run the live eval, tune the writer prompt against the judge rubric, and fix a regression baseline in CI.
3. Use an LLM classifier instead of keywords for note claims and risk language, kept behind the same tool interface.
4. Read from the source systems instead of the extract; cache tool outputs per as-of date; add per-tool latency and error budgets.
5. Rep feedback on each briefing (useful / wrong) feeding the eval set, captured in the web UI.

## How I built it (working with coding tools)
Built in one Claude Code session. Steps:
1. Checked the starter pack for anything unsafe.
2. Profiled the data with pandas before writing any agent code. This found the duplicates, the missing
   month, the unsigned contract and the note/data conflict, which shaped the tool contracts.
3. Wrote `CLAUDE.md` with the rules the agent's code must keep: numbers only from tools, no client-specific
   logic, never edit the source data, missing means unknown.
4. Built bottom-up (data → tools → verifier → writer → orchestrator), with a smoke run over all
   25 clients after each layer.
5. Made tests the main check: expected values are recomputed independently from the raw CSVs, not
   snapshotted from tool output. The scripted LLM made the whole loop testable offline.

What had to be corrected along the way: the in-play upsell logic bug, the list-number false positive, the
client names in docstrings, and an unmeasured claim in the eval report (that scoped checking would be
stricter), which was replaced by a measured comparison and an inspection of the misses. No sub-agents
were used; the job was small enough for one context with a tight test loop.

## Repository map
`src/cia/` agent code · `config/` triggers and thresholds · `prompts/` runtime prompts (planner, writer,
repair, judge) · `tests/` · `eval/` evaluation script and results · `outputs/` sample briefings, evidence,
traces, portfolio · `data/starter_pack/` the provided data, unmodified (brief .docx excluded) · `CLAUDE.md`
coding-agent instructions.
