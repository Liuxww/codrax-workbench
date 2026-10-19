"""阶段耗时与重复解析诊断：判断是否存在可省的一整趟解析。

只读一个已提交的 ``analysis.json``（以及同目录 ``import.json``），不做分析。

用法::

    python scripts/report_phase_breakdown.py <run_dir 或 analysis.json>

输出：

1. 按 stage 汇总的耗时与占比（含单位数）。
2. 是否执行了 fragment inventory 预扫——若存在且主分析同样解析全部 Trace，
   则该任务对每份 Trace 解析了两次，可省约 1/3 墙钟。
3. ``case_batch_execution`` 的批次/完成数，用于估算有效并发。
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

INVENTORY_STAGES = ('fragment_inventory', 'fragment_global_plan')


def load(run_dir):
    run_dir = Path(run_dir)
    if run_dir.is_file():
        analysis_path, run_dir = run_dir, run_dir.parent
    else:
        analysis_path = run_dir / 'analysis.json'
        if not analysis_path.is_file():
            analysis_path = run_dir / 'e' / run_dir.name / 'analysis.json'
    if not analysis_path.is_file():
        raise SystemExit('no analysis.json under %s' % run_dir)
    return run_dir, json.loads(analysis_path.read_text(encoding='utf-8'))


def main(argv):
    if len(argv) != 2:
        raise SystemExit(__doc__)
    run_dir, analysis = load(argv[1])

    metrics = analysis.get('stage_metrics') or []
    by_stage = defaultdict(lambda: dict(units=0, elapsed_ms=0.0, hits=0, misses=0))
    for row in metrics:
        stage = row.get('stage') or 'unknown'
        item = by_stage[stage]
        item['units'] += 1
        item['elapsed_ms'] += float(row.get('elapsed_ms') or 0)
        if row.get('cache_hit'):
            item['hits'] += 1
        else:
            item['misses'] += 1

    total_ms = sum(item['elapsed_ms'] for item in by_stage.values())
    print('run: %s' % run_dir)
    print('recorded stage wall time: %.1f s (sum of unit elapsed_ms)' % (total_ms / 1000.0))
    print()
    print('%-26s %6s %12s %8s %6s' % ('stage', 'units', 'elapsed_s', 'share', 'hits'))
    for stage, item in sorted(by_stage.items(), key=lambda kv: -kv[1]['elapsed_ms']):
        share = 100.0 * item['elapsed_ms'] / total_ms if total_ms else 0.0
        print('%-26s %6d %12.1f %7.1f%% %6d'
              % (stage, item['units'], item['elapsed_ms'] / 1000.0, share, item['hits']))

    inventory = [stage for stage in INVENTORY_STAGES if stage in by_stage]
    print()
    if inventory:
        units = sum(by_stage[stage]['units'] for stage in inventory)
        seconds = sum(by_stage[stage]['elapsed_ms'] for stage in inventory) / 1000.0
        print('DUPLICATE PARSE: fragment inventory pre-pass ran (%s), %d units, %.1f s'
              % (', '.join(inventory), units, seconds))
        print('  -> every Trace was parsed once for inventory and again for analysis.')
        print('  -> scoping or disabling this pass saves roughly that share of the run.')
    else:
        print('no fragment inventory pre-pass: each Trace parsed once.')

    batching = analysis.get('case_batch_execution') or {}
    if batching:
        print()
        print('batches: %s / completed %s (boundary=%s)'
              % (batching.get('batches'), batching.get('completed'),
                 batching.get('boundary')))
        if batching.get('batches'):
            print('avg units per batch: %.2f' % (1.0 * batching.get('completed', 0)
                                                 / batching['batches']))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
