"""Compact an existing startup result without reparsing or changing conclusions."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.startup_result import compact_startup_result
from perfsage.startup_report import render_startup_report
from perfsage.report_recovery import atomic_text


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result')
    parser.add_argument('--output',help='defaults to analysis-compact.json beside the input')
    parser.add_argument('--report',help='optional regenerated HTML report path')
    args=parser.parse_args()
    source=Path(args.result)
    original=json.loads(source.read_text(encoding='utf-8'))
    saved=compact_startup_result(original,(original.get('result_storage') or {}).get('trace_cache'))
    # Require identical report output before migrating an existing result.
    html=render_startup_report(saved)
    if html!=render_startup_report(original):
        raise ValueError('Compaction changed the report; original result was not modified')
    target=Path(args.output) if args.output else source.with_name('analysis-compact.json')
    atomic_text(target,json.dumps(saved,ensure_ascii=False,separators=(',',':'),allow_nan=False))
    if args.report:atomic_text(Path(args.report),html)
    print(json.dumps(dict(result_path=str(target.resolve()),before_bytes=source.stat().st_size,
                          after_bytes=target.stat().st_size,report_identical=True),ensure_ascii=False))


if __name__=='__main__':main()
