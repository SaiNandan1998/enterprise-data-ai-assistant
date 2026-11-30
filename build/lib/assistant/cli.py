from __future__ import annotations

import argparse
import json


def main() -> None:
    ap = argparse.ArgumentParser(prog="assistant", description="Enterprise Data & AI Assistant")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("bootstrap", help="generate data, build dbt warehouse, index documents")
    sub.add_parser("ingest", help="(re)index knowledge_base/")
    a = sub.add_parser("ask", help="ask a question")
    a.add_argument("question")
    a.add_argument("--json", action="store_true", help="print the full response including trace")
    args = ap.parse_args()

    if args.cmd == "bootstrap":
        from assistant.bootstrap import main as m

        m()
    elif args.cmd == "ingest":
        from assistant.ingest import main as m

        m()
    else:
        from assistant.agent.factory import build_assistant

        r = build_assistant().ask(args.question)
        if args.json:
            print(json.dumps(r, indent=2, default=str))
            return
        print(f"\n[route: {r['route']}]  {r['route_reason']}\n")
        print(r["answer"])
        if r["sql"] and r["sql"]["query"]:
            print("\n--- SQL ---\n" + r["sql"]["query"])
        if r["citations"]:
            print("\n--- Sources ---\n" + ", ".join(r["citations"]))
        if r["warnings"]:
            print("\n--- Warnings ---\n" + "\n".join(r["warnings"]))
        t = r["trace"]
        print(
            f"\n[trace {t['trace_id']}: {t['total_ms']} ms, tokens in/out {t['tokens']['input']}/{t['tokens']['output']}]"
        )


if __name__ == "__main__":
    main()
