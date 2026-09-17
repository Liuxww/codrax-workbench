"""Run the new matcher without changing the existing production report path."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT))
from perfsage.interaction_alignment import InteractionFrameMatcher
from perfsage.report_recovery import atomic_text
from perfsage.diagnostics import configure_debug_logging


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', help='JSON with target/baseline frames and events; omitted runs synthetic demo')
    parser.add_argument('--output', default=str(ROOT / 'outputs/interaction_matching_demo.json'))
    args = parser.parse_args()
    configure_debug_logging()
    if args.input:
        data = json.loads(Path(args.input).read_text(encoding='utf-8'))
    else:
        from examples.interaction_matching_fixture import build_inputs
        data = build_inputs()
    matcher = InteractionFrameMatcher()
    results = matcher.align_operations(data['target']['frames'], data['baseline']['frames'],
                                       data['target']['events'], data['baseline']['events'])
    summary = {'groups': len(results), 'matched': sum(len(r['alignment']['matches']) for r in results),
        'unmatched_target': sum(len(r['alignment']['unmatched_target_frame_keys']) for r in results)}
    atomic_text(args.output, json.dumps({'synthetic': not bool(args.input), 'summary': summary,
                                        'results': results}, ensure_ascii=False, indent=2))
    print(json.dumps(summary), flush=True)
    print(args.output, flush=True)


if __name__ == '__main__':
    main()
