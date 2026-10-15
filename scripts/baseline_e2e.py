"""Controlled end-to-end baseline: fixed synthetic input, repeat runs, per-phase spread.

Repeatable measurement for the single-machine 4000-trace goal. Uses only
synthetic traces (never real Trace or private config), a fresh workspace per
repeat (cold parse), and reports per-phase median plus min/max instead of a
single uncontrolled number. Relative phase distribution is the signal; the
absolute seconds are not a production-scale claim.

Phases come from three existing sources, not a new framework:
  1. PhaseProgress 'completed' lines on the perfsage.vnext logger (ms)
  2. analysis.json stage_metrics via run_status (parse/facts, ms)
  3. Catalog render/analyze stage records (ms)
"""
import argparse
import cProfile
import io
import json
import logging
import platform
import pstats
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

_PHASE_LINE = re.compile(r'stage=(?P<stage>\S+) status=(?P<status>\S+) elapsed_s=(?P<elapsed>[0-9.]+)')


class PhaseCapture(logging.Handler):
    """Collect PhaseProgress completion lines emitted on the vnext logger."""

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.rows = []

    def emit(self, record):
        if record.name != 'perfsage.vnext':
            return
        match = _PHASE_LINE.search(record.getMessage())
        if match and match.group('status') in ('completed', 'failed'):
            self.rows.append((match.group('stage'), float(match.group('elapsed'))))


def _environment(workers, traces, cycles):
    return dict(python=platform.python_version(), platform=platform.platform(),
                processor=platform.processor(), workers=workers,
                traces_per_side=traces, cycles_per_trace=cycles,
                semantics='synthetic input, fresh workspace per repeat; not production scale')


def _write_traces(directory, count, cycles, side):
    from perfsage.synthetic_trace import write_trace
    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    for number in range(count):
        path = directory / ('%s-%03d.ftrace' % (side, number))
        write_trace(path, cycles, 'running', side)
        paths.append(path)
    return paths


def _one_repeat(root, index, *, traces, cycles, workers, targets=None, baselines=None):
    """Run the full pipeline once in a fresh workspace; return per-phase seconds."""
    from perfsage.vnext import engine

    workspace = root / ('repeat-%02d' % index)
    if targets:
        target = [Path(path).resolve() for path in targets]
        baseline = [Path(path).resolve() for path in (baselines or [])]
    else:
        target = _write_traces(workspace / 'target', traces, cycles, 'target')
        baseline = _write_traces(workspace / 'baseline', traces, cycles, 'baseline')
    input_bytes = sum(path.stat().st_size for path in target + baseline)

    capture = PhaseCapture()
    logger = logging.getLogger('perfsage.vnext')
    logger.addHandler(capture)
    try:
        started = time.perf_counter()
        run = engine.create_run(target, workspace / 'run', baseline=baseline, workers=workers)
        create_s = time.perf_counter() - started

        started = time.perf_counter()
        result = engine.analyze_run(run, workers=workers)
        analyze_s = time.perf_counter() - started

        started = time.perf_counter()
        engine.render_run(run)
        render_s = time.perf_counter() - started

        status = engine.run_status(run)
    finally:
        logger.removeHandler(capture)

    phases = {}
    for stage, elapsed in capture.rows:
        phases[stage] = phases.get(stage, 0.0) + elapsed
    for stage, row in (status.get('cache', {}).get('by_stage') or {}).items():
        phases['metrics.' + stage] = phases.get('metrics.' + stage, 0.0) + row.get('elapsed_ms', 0.0) / 1000.0
    for row in status.get('stages', []):
        if row.get('elapsed_ms') is not None:
            phases['catalog.' + row['stage']] = phases.get('catalog.' + row['stage'], 0.0) + row['elapsed_ms'] / 1000.0

    phases['wall.create_run'] = create_s
    phases['wall.analyze_run'] = analyze_s
    phases['wall.render_run'] = render_s
    phases['wall.total'] = create_s + analyze_s + render_s
    return dict(run_id=result.get('run_id'), status=result.get('status'),
                findings=len(result.get('findings', [])), input_bytes=input_bytes, phases=phases)


def _profile(root, *, traces, cycles, workers, limit):
    """Optional function-level hotspots; complements the coarse phase breakdown."""
    from perfsage.vnext import engine
    workspace = root / 'profile'
    target = _write_traces(workspace / 'target', traces, cycles, 'target')
    baseline = _write_traces(workspace / 'baseline', traces, cycles, 'baseline')
    profiler = cProfile.Profile()
    profiler.enable()
    run = engine.create_run(target, workspace / 'run', baseline=baseline, workers=workers)
    engine.analyze_run(run, workers=workers)
    engine.render_run(run)
    profiler.disable()
    stream = io.StringIO()
    stats = pstats.Stats(profiler, stream=stream).sort_stats('cumulative')
    stats.print_stats(limit)
    return stream.getvalue().splitlines()


def _aggregate(repeats):
    names = sorted({name for row in repeats for name in row['phases']})
    summary = {}
    for name in names:
        values = [row['phases'][name] for row in repeats if name in row['phases']]
        summary[name] = dict(median=round(statistics.median(values), 3),
                             minimum=round(min(values), 3), maximum=round(max(values), 3),
                             spread=round(max(values) - min(values), 3), samples=len(values))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', default='outputs/baseline-e2e')
    parser.add_argument('--output', default='outputs/baseline-e2e/baseline.json')
    parser.add_argument('--traces', type=int, default=2, help='Traces per side')
    parser.add_argument('--cycles', type=int, default=60, help='Frame-like cycles per trace')
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--profile', type=int, metavar='N', default=0,
                        help='Also print top-N cumulative functions')
    parser.add_argument('--targets', help='Comma-separated real trace files (target side); skips synthetic input')
    parser.add_argument('--baselines', help='Comma-separated real trace files (baseline side)')
    args = parser.parse_args(argv)
    if args.traces < 1 or args.cycles < 1 or args.repeats < 1 or args.workers < 1:
        parser.error('traces, cycles, repeats and workers must be positive')
    targets = [part.strip() for part in args.targets.split(',') if part.strip()] if args.targets else None
    baselines = [part.strip() for part in args.baselines.split(',') if part.strip()] if args.baselines else None
    if targets is None and baselines is not None:
        parser.error('--baselines requires --targets')

    workspace = Path(args.workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    environment = _environment(args.workers, args.traces, args.cycles)
    if targets is not None:
        environment.update(input='real files', targets=targets, baselines=baselines or [])
    report = dict(schema='perfsage-baseline-e2e/1',
                  environment=environment,
                  repeats=[], phases={}, status='running')

    for index in range(args.repeats):
        row = _one_repeat(workspace, index, traces=args.traces, cycles=args.cycles, workers=args.workers,
                          targets=targets, baselines=baselines)
        report['repeats'].append(row)
        print('repeat %d status=%s total=%.3fs findings=%d' % (
            index, row['status'], row['phases']['wall.total'], row['findings']), flush=True)

    report['phases'] = _aggregate(report['repeats'])
    report['status'] = 'passed' if all(row['status'] == 'succeeded' for row in report['repeats']) else 'failed'
    if args.workers > 1:
        report['phase_capture_note'] = ('PhaseProgress phases are emitted inside spawned worker processes and are '
                                        'not captured here; use workers=1 for a complete phase breakdown, or read '
                                        'the metrics.* rows (from analysis.json) which stay complete.')
    if args.profile:
        report['hotspots'] = _profile(workspace, traces=args.traces, cycles=args.cycles,
                                      workers=args.workers, limit=args.profile)

    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')

    print('\n%-28s %9s %9s %9s %9s' % ('phase', 'median', 'min', 'max', 'spread'))
    for name, stats in sorted(report['phases'].items(), key=lambda item: -item[1]['median']):
        print('%-28s %9.3f %9.3f %9.3f %9.3f' % (
            name, stats['median'], stats['minimum'], stats['maximum'], stats['spread']))
    if args.profile:
        print('\n'.join(report['hotspots'][:args.profile + 8]))
    print('\nstatus=%s output=%s' % (report['status'], output), flush=True)
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
