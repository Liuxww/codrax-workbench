"""端到端基准：旧路径与新原生单次执行路径的同条件对照。

当前测量范围是完整 SYS 解析、事实构建、显式线程窗口查询及该窗口首根因。
不包含自动找帧、Fence／启动范围选择、操作归属、版本对应或报告发布，不能作为完整
生产任务端到端验收。每次在新子进程中执行并采样进程树 RSS；不清除操作系统页缓存。
重复运行仅记录暖读趋势，当前两条路径均未接持久缓存，不能声称测得缓存命中收益。
不自动打开报告，不提交真实 Trace；默认使用合成输入。

用法：
  runtime/venv/Scripts/python.exe scripts/benchmark_native_analysis_end_to_end.py \
      --session-library build/perfsage_vnext.dll --repeats 3 \
      --output outputs/native-analysis-benchmark.json
"""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))

WINDOW = dict(source=0, tid=1, start_ns=1_000_000_000, end_ns=1_036_000_000)


def build_trace(directory, events_count=None):
    """Synthetic SYS input; never a real Trace."""
    from test_sys_native_facts import capture, events
    rows = events()
    if events_count:
        base = max(stamp for stamp, _kind, _tid, _fields in rows) + 1_000_000
        rows = rows + [(base + index * 1_000_000, 'print', 1, dict(buf='B|1|work'))
                       for index in range(events_count)]
    directory.mkdir(parents=True, exist_ok=True)
    return capture(directory / 'benchmark.sys', rows)


def run_old_path(path, workspace):
    """Pre-migration oracle: Python-orchestrated facts, query and projection."""
    import hashlib as _hashlib
    from perfsage.trace_pipeline_vnext import snapshot as oracle_snapshot, query_snapshot
    from perfsage.analysis.pipeline import analyze_observation
    digest = _hashlib.sha256(path.read_bytes()).hexdigest()
    facts = oracle_snapshot(path, digest, dict(lexer_backend='python'))
    query = dict(thread_id=WINDOW['tid'], start_time_us=WINDOW['start_ns'] // 1000,
                 end_time_us=WINDOW['end_ns'] // 1000, analysis_depth='deep')
    [result] = query_snapshot(facts, [query], 'cpp')
    observation = dict(observation_id='benchmark-window-0', result=result,
                       thread_id=WINDOW['tid'], start_ns=WINDOW['start_ns'],
                       end_ns=WINDOW['end_ns'], evidence_refs=[])
    hypotheses, _records, _optimization = analyze_observation(observation, dict(result=result))
    return dict(states_ns={key: int(value) for key, value in result['states_ns'].items()},
                unknown_ns=int(result['unknown_ns']),
                primary=(hypotheses[0] if hypotheses else None))


def run_new_path(path, workspace):
    """One native call for the declared explicit-window workload."""
    from perfsage.native_analysis import execute
    document = execute([dict(path=path, identity='benchmark-observation')],
                       [dict(WINDOW)], unit_identity='benchmark-unit')
    result = (document.get('results') or [{}])[0]
    return dict(states_ns={key: int(value) for key, value in (result.get('states_ns') or {}).items()},
                unknown_ns=int(result.get('unknown_ns') or 0),
                primary=result.get('primary_conclusion'))


def worker(path, workspace, mode):
    """Subprocess entry: one measurement, printed as a single JSON line."""
    start = time.monotonic()
    outcome = run_old_path(path, workspace) if mode == 'old' else run_new_path(path, workspace)
    elapsed = time.monotonic() - start
    # ASCII-only so any host locale can decode the pipe.
    print(json.dumps(dict(elapsed_s=elapsed, conclusion=outcome), ensure_ascii=True, sort_keys=True))


def _tree_rss(process, peak, stop):
    import psutil
    while not stop.is_set():
        try:
            total = process.memory_info().rss
            for child in process.children(recursive=True):
                try:
                    total += child.memory_info().rss
                except psutil.Error:
                    pass
            peak[0] = max(peak[0], total)
        except psutil.Error:
            return
        stop.wait(0.05)


def measure(path, workspace, mode, session_library):
    environment = dict(os.environ)
    environment['PYTHONIOENCODING'] = 'utf-8'
    environment['PYTHONUTF8'] = '1'
    if session_library:
        environment['PERFSAGE_NATIVE_LIBRARY'] = str(session_library)
        environment['PERFSAGE_INTERVAL_LIBRARY'] = str(session_library)
    command = [sys.executable, str(Path(__file__).resolve()), '--worker', mode,
               '--trace', str(path), '--workspace', str(workspace)]
    started = time.monotonic()
    child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, encoding='utf-8', env=environment, cwd=str(ROOT))
    peak = [0]
    stop = threading.Event()
    sampler = threading.Thread(target=_tree_rss, args=(__import__('psutil').Process(child.pid), peak, stop),
                               daemon=True)
    sampler.start()
    stdout, stderr = child.communicate()
    stop.set()
    sampler.join(timeout=1)
    wall = time.monotonic() - started
    if child.returncode:
        raise SystemExit('worker %s failed: %s' % (mode, (stderr or stdout).strip()[-400:]))
    payload = json.loads(stdout.strip().splitlines()[-1])
    return dict(mode=mode, wall_s=round(wall, 4), worker_s=round(payload['elapsed_s'], 4),
                peak_tree_rss_bytes=peak[0], conclusion=payload['conclusion'],
                command=' '.join(command))


def main():
    parser = argparse.ArgumentParser(description='旧路径与新原生单次执行端到端对照')
    parser.add_argument('--trace', help='已存在的合成 SYS；缺省时在 workspace 内生成')
    parser.add_argument('--session-library', default=os.environ.get('PERFSAGE_NATIVE_LIBRARY'),
                        help='导出单次执行 ABI 的原生库；缺省用进程环境变量')
    parser.add_argument('--workspace', default=str(ROOT / 'outputs' / 'native-analysis-benchmark'))
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--cache', choices=('cold', 'warm', 'both'), default='both')
    parser.add_argument('--output')
    parser.add_argument('--worker', choices=('old', 'new'), help=argparse.SUPPRESS)
    args = parser.parse_args()

    workspace = Path(args.workspace)
    if args.worker:
        # Subprocess measurement: the workspace is prepared by the parent.
        worker(Path(args.trace), workspace, args.worker)
        return

    if workspace.exists() and any(workspace.iterdir()):
        raise SystemExit('工作区已存在且非空，避免混入旧缓存：%s' % workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    trace = Path(args.trace) if args.trace else build_trace(workspace)
    digest = hashlib.sha256(trace.read_bytes()).hexdigest()

    conditions = ('cold', 'warm') if args.cache == 'both' else (args.cache,)
    runs = []
    for condition in conditions:
        for mode in ('old', 'new'):
            for index in range(args.repeats):
                runs.append(dict(condition=condition, repeat=index,
                                 **measure(trace, workspace, mode, args.session_library)))

    conclusions = {mode: [run['conclusion'] for run in runs if run['mode'] == mode] for mode in ('old', 'new')}
    parity = {mode: len({json.dumps(items, sort_keys=True, ensure_ascii=False) for items in values}) == 1
              for mode, values in conclusions.items()}
    comparable=('state','mechanism','status','candidate_impact_ns')
    reference=conclusions['old'][0];actual=conclusions['new'][0]
    between=dict(states_ns=reference['states_ns']==actual['states_ns'],
                 unknown_ns=reference['unknown_ns']==actual['unknown_ns'],
                 primary={key: (reference.get('primary') or {}).get(key)==
                          (actual.get('primary') or {}).get(key) for key in comparable})
    report = dict(schema='perfsage-native-analysis-benchmark/1',
                  environment=dict(platform=platform.platform(), python=sys.version.split()[0],
                                   processor=platform.processor(), cwd=str(ROOT),
                                   session_library=args.session_library, cache=args.cache,
                                   repeats=args.repeats),
                  trace=dict(path=str(trace), sha256=digest, bytes=trace.stat().st_size, synthetic=not bool(args.trace)),
                  window=dict(WINDOW), runs=runs,
                  parity_within_path=parity, parity_between_paths=between,
                  notes=['显式窗口对照；未覆盖自动找帧、操作、对比和报告，不能作为完整生产端到端验收。',
                         'cold/warm 是运行顺序标签；未清除 OS 缓存，两条路径均无持久缓存，不能解释为缓存命中收益。',
                         '每次测量的墙钟包含子进程解释器启动；合成小输入下启动占主导，不构成规模结论。',
                         '机器负载与缓存条件未受控，不据此宣称收益百分比。',
                         '未打开任何报告。'])
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(text, encoding='utf-8')
        print('已写入', args.output)
    for condition in conditions:
        for mode in ('old', 'new'):
            times = [run['wall_s'] for run in runs if run['mode'] == mode and run['condition'] == condition]
            rss = [run['peak_tree_rss_bytes'] for run in runs if run['mode'] == mode and run['condition'] == condition]
            if times:
                print('%-4s %-3s  wall 中位 %.3fs  峰值RSS %.1f MiB  n=%d'
                      % (condition, mode, sorted(times)[len(times) // 2], max(rss) / 1048576, len(times)))
    print('同路径重复运行结论一致：', parity)


if __name__ == '__main__':
    main()
