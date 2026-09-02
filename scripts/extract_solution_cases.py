from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from perfsage.case_extraction import CaseDocumentExtractor, build_combined_library
from perfsage.config import Settings
from perfsage.model import OpenAICompatibleClient


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Extract pending Android performance cases from internal documents"
    )
    parser.add_argument(
        "--input",
        action="append",
        type=Path,
        required=True,
        help="internal document or directory; repeatable",
    )
    parser.add_argument("--config", type=Path, required=True, help="internal model JSON config")
    parser.add_argument("--output", type=Path, required=True, help="combined case library JSON")
    parser.add_argument(
        "--pending-output",
        type=Path,
        help="optional extracted pending-only JSON for human review",
    )
    parser.add_argument(
        "--base",
        action="append",
        type=Path,
        default=[],
        help="additional reviewed case library to merge; repeatable",
    )
    parser.add_argument(
        "--no-public",
        action="store_true",
        help="do not include the bundled official public case library",
    )
    parser.add_argument("--max-chunk-chars", type=int, default=12000)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_file(args.config)
    endpoint = settings.model_endpoint.lower()
    if settings.external_model or any(
        host in endpoint
        for host in ("api.deepseek.com", "api.openai.com", "dashscope.aliyuncs.com")
    ):
        raise SystemExit("Refusing to send internal documents to an external model")
    model = OpenAICompatibleClient(settings)
    extracted = CaseDocumentExtractor(model, args.max_chunk_chars).extract(args.input)
    generated_at = datetime.now(timezone.utc).isoformat()
    if args.pending_output:
        _write_json(args.pending_output, extracted.to_dict(generated_at))
    combined = build_combined_library(
        extracted,
        base_paths=args.base,
        include_public=not args.no_public,
    )
    _write_json(args.output, combined.to_dict(generated_at))
    print(
        json.dumps(
            {
                "pending_cases": len(extracted.cases),
                "combined_cases": len(combined.cases),
                "output": str(args.output),
                "pending_output": str(args.pending_output) if args.pending_output else "",
            },
            ensure_ascii=False,
        )
    )
    return 0


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


if __name__ == "__main__":
    raise SystemExit(main())
