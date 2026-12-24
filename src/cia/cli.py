"""Command line entry point.

    python -m cia brief "<client name>" at_risk --context "<rep context>"
    python -m cia brief <client id> upsell --offline
    python -m cia batch data/starter_pack/sample_requests.json
    python -m cia portfolio
    python -m cia serve            # web UI on http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .llm import LLMError, Trace, make_llm, pick_provider
from .orchestrator import ResolutionError, run
from .planner import UnknownTrigger, load_config, load_triggers


def _llm(args, cfg):
    provider = pick_provider()
    offline = args.offline or not (provider or args.online)
    if offline and not args.offline:
        print("No GROQ_API_KEY or ANTHROPIC_API_KEY set: running offline with the deterministic template "
              "writer (use --online to force the API).", file=sys.stderr)
    return make_llm(cfg.get("llm", {}), offline, Trace(), provider)


def cmd_brief(args) -> int:
    cfg = load_config()
    try:
        r = run(args.client, args.trigger, args.context or "", llm=_llm(args, cfg), out_dir=args.out)
    except ResolutionError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except UnknownTrigger as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except LLMError as e:
        print(f"error: {e}", file=sys.stderr)
        return 3
    if not args.quiet:
        print(r.markdown)
    v = r.verification
    print(f"\nwrote {r.paths['briefing']}\n      {r.paths['evidence']}\n      {r.paths['trace']}\n"
          f"verification: {v['claims_checked']} claims, {v['passed_first_pass']} passed first time, "
          f"{v['repaired']} repaired, {v['removed']} removed | {json.dumps(r.trace.totals())}", file=sys.stderr)
    return 0


def cmd_batch(args) -> int:
    cfg = load_config()
    reqs = json.loads(Path(args.file).read_text(encoding="utf-8"))
    rc = 0
    for q in reqs:
        try:
            r = run(q["client"], q["trigger"], q.get("rep_context", ""), llm=_llm(args, cfg), out_dir=args.out)
            v = r.verification
            print(f"{q.get('request_id', '')} {r.client_id} {q['trigger']}: {v['claims_checked']} claims, "
                  f"{v['removed']} removed -> {r.paths['briefing']}")
        except (ResolutionError, UnknownTrigger, LLMError) as e:
            print(f"{q.get('request_id', '')} {q['client']} {q['trigger']}: error: {e}")
            rc = 1
    return rc


def cmd_portfolio(args) -> int:
    from .portfolio import portfolio_markdown
    md = portfolio_markdown(load_config())
    out = Path(args.out or "outputs") / "portfolio.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(md)
    print(f"wrote {out}", file=sys.stderr)
    return 0


def cmd_serve(args) -> int:
    from .server import serve
    serve(args.port)
    return 0


def load_dotenv(path: Path | None = None) -> None:
    """Read KEY=value lines from .env into the environment (never overrides variables already set)."""
    import os
    from .data import ROOT
    p = path or ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v and not v.startswith("your-") and k not in os.environ:
            os.environ[k] = v


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    p = argparse.ArgumentParser(prog="cia", description="Client intelligence agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--offline", action="store_true", help="no LLM: config planner + template writer")
    common.add_argument("--online", action="store_true", help="use the API even if no key env var is set")
    common.add_argument("--out", default=None, help="output directory (default: outputs/)")
    b = sub.add_parser("brief", parents=[common], help="write one briefing")
    b.add_argument("client", help="client name or ID, as the rep types it, or the client ID")
    b.add_argument("trigger", help=f"one of: {', '.join(load_triggers())}")
    b.add_argument("--context", help="free-text context from the rep")
    b.add_argument("--quiet", action="store_true", help="do not print the briefing")
    b.set_defaults(fn=cmd_brief)
    bt = sub.add_parser("batch", parents=[common], help="run a JSON file of requests")
    bt.add_argument("file")
    bt.set_defaults(fn=cmd_batch)
    pf = sub.add_parser("portfolio", parents=[common], help="rank all clients by risk and growth")
    pf.set_defaults(fn=cmd_portfolio)
    sv = sub.add_parser("serve", help="start the local web UI")
    sv.add_argument("--port", type=int, default=8000)
    sv.set_defaults(fn=cmd_serve)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
