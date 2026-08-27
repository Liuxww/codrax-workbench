from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import Settings
from .model import MockModelClient, OpenAICompatibleClient
from .schemas import IssueCard
from .workflow import OptimizationWorkflow


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="perfsage")
    subparsers = parser.add_subparsers(dest="command")
    analyze = subparsers.add_parser("analyze", help="analyze one IssueCard JSON")
    analyze.add_argument("input", type=Path)
    analyze.add_argument("--output", type=Path)
    analyze.add_argument("--mock", action="store_true", help="use offline smoke-test model")
    analyze.add_argument("--pretty", action="store_true")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command != "analyze":
        build_parser().print_help()
        return 2
    try:
        raw = json.loads(args.input.read_text(encoding="utf-8"))
        issue = IssueCard.from_dict(raw)
        settings = Settings.from_env()
        model = MockModelClient() if args.mock else OpenAICompatibleClient(settings)
        result = OptimizationWorkflow(model=model, settings=settings).run(issue).to_dict()
        rendered = json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")
        else:
            print(rendered)
        return 0
    except Exception as exc:
        print("PerfSage failed: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
