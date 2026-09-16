"""Resume or re-render an already received report without an upstream data reload."""
import argparse
import importlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))


def main():
    from perfsage.config import DEFAULT_CONFIG_PATH, Settings
    from perfsage.diagnostics import configure_debug_logging
    from perfsage.report_service import FrameReportService
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--provider-module", help="optional module exposing create_trace_context_provider")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--render-only", action="store_true")
    group.add_argument("--repair", type=Path, help='JSON: {"rows": [...], "replacements": {"record_id": {...}}}')
    args = parser.parse_args()
    configure_debug_logging()
    if args.render_only:
        settings = Settings.from_file(args.config)
        service = FrameReportService(settings.report_output_path, workflow=None,
            recovery_state_path=settings.report_state_path or None)
        path = service.render_saved_report()
    else:
        provider = importlib.import_module(args.provider_module).create_trace_context_provider() if args.provider_module else None
        service = FrameReportService.from_config(args.config, trace_context_provider=provider)
        if args.repair:
            payload = json.loads(args.repair.read_text(encoding="utf-8"))
            path = service.repair_frames(payload.get("rows", []), replacements=payload.get("replacements"))
        else:
            path = service.resume()
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
