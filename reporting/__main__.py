"""Command line: python -m reporting run | approve | reject | show | export"""
import argparse
import json
import sys

from . import pipeline


def main():
    parser = argparse.ArgumentParser(prog="reporting")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("run", help="build the report for a month")
    start.add_argument("--month", help="for example 2026-11. Default: last finished month")
    start.add_argument("--offline", action="store_true", help="use the files already in data/raw")
    for name in ("approve", "reject"):
        decision = commands.add_parser(name)
        decision.add_argument("run_id", type=int)
        decision.add_argument("--by", required=True, help="who decided")
        decision.add_argument("--note")
    commands.add_parser("show").add_argument("run_id", type=int)
    commands.add_parser("export", help="copy the Power BI files of the last approved run again")
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    if args.command == "export":
        print(pipeline.publish())
        return 0
    if args.command == "run":
        result = pipeline.run(args.month, download=not args.offline)
    elif args.command == "show":
        result = pipeline.describe(args.run_id)
    else:
        result = pipeline.decide(args.run_id, args.command == "approve", args.by, args.note)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 1 if result is None or result["status"] in ("failed", "blocked") else 0


if __name__ == "__main__":
    raise SystemExit(main())
