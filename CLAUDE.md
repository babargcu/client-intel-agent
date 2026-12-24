# CLAUDE.md: instructions for coding agents working in this repo

## What this is
A client-intelligence agent: client + trigger -> cited one-page briefing + evidence file.
Flow: resolve -> plan -> deterministic tools (parallel) -> writer -> verifier -> repair/remove -> render.
Read `README.md` (design) and `data/starter_pack/data_dictionary.md` (data semantics) before changing anything.

## Non-negotiable rules
1. **Numbers come from tools, never from the model.** Any figure a briefing can show must be computed in
   `src/cia/tools/` and present in a tool output. If the writer needs a new figure, add it to a tool.
2. **No client-specific logic.** Never write a client ID, client name or case-specific branch in `src/`,
   `config/` or `prompts/`. `tests/test_e2e.py::test_no_client_specific_logic_in_source` enforces this.
   Behaviour differences between triggers belong in `config/triggers.yaml`; thresholds in `config/agent.yaml`.
3. **Never edit `data/starter_pack/`.** Clean data in code (`src/cia/data.py`) and record every cleaning
   action as a `DataIssue` so it shows in "Data gaps and confidence".
4. **Missing month = unknown, not zero.** Never fill gaps; do not add usage across products (units differ).
5. **Every tool output must list the source row IDs it used** (`source_ids`, prefixes: client, contracts,
   line, usage, ticket, opp, note, product). Citations resolve against these.
6. Contract status is computed from dates + signature, not trusted from the `status` label.

## Workflow
- Run `python -m pytest -q` after every change (offline, ~8 min, no API key needed). It must stay green.
  For a quick loop: `python -m pytest -q tests/test_verifier.py tests/test_verifier_semantics.py tests/test_tools.py`.
- When you change the verifier, `tests/fixtures/model_outputs/` (real Groq briefings) must still pass: a stricter
  check must not start rejecting true sentences a real model wrote.
- When you change a tool, add/adjust a test that recomputes the expected value independently from the raw
  CSVs (`raw` fixture) - do not just snapshot the tool's own output.
- Edge cases go in the synthetic `mini_data` fixture (tests/conftest.py), not in the real data.
- After changing prompts or writer logic, run `python eval/run_eval.py` (add `--live` with a key) and
  compare `eval/results.md` with the previous run: unsupported numbers must stay 0.
- Keep the template writer passing the verifier for every client x trigger (asserted in tests).

## Layout
- `src/cia/data.py` load/clean/dedupe; `src/cia/tools/*` deterministic tools (registered via `@tool`)
- `src/cia/planner.py` config plan (+ optional LLM additions, validated against the registry)
- `src/cia/writer.py` LLM writer + repair; `src/cia/template_writer.py` deterministic offline writer
- `src/cia/verifier.py` per-claim checks (values, the item a sentence names, direction, trend words);
  `src/cia/numbers.py` tokenizer shared with `src/cia/factcheck.py`, the independent check of saved files
- Rounding: tools use `rnd`/`r1`/`pct_change` from `tools/base.py` (half-up Decimal), never bare `round()`
- `src/cia/orchestrator.py` the pipeline; `src/cia/cli.py` entry point
- `src/cia/server.py` + `src/cia/web/` local web UI (stdlib server, vanilla JS, no build step)
- `prompts/*.md` runtime prompts; `config/*.yaml` behaviour; `eval/run_eval.py` regression run
