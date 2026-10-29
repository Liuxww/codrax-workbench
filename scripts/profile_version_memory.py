"""End-to-end local paired-version memory curve using real Trace replicas.

Uses the production public task API and existing ProcessTree/sample_tree owner.
Does not contact a service or alter production configuration. Inputs are copied
under the requested output directory; same-content replicas are explicit.
"""
import argparse
import csv
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def snapshot():
    return {str(p.relative_to(ROOT)): digest(p) for folder, suffixes in
            [('native', {'.cpp', '.h'}), ('src/perfsage', {'.py', '.json'})]
            for p in (ROOT / folder).rglob('*') if p.is_file() and p.suffix in suffixes}


def marker(phase, status='started', **extra):
    print('CURVE_EVENT '+json.dumps(dict(epoch=time.time(), phase=phase, status=status, **extra)), flush=True)


def child(args):
    root = Path(args.output)
    marker('startup')
    os.environ.update(PERFSAGE_NATIVE_LIBRARY=args.library, PERFSAGE_INTERVAL_LIBRARY=args.library,
                      PERFSAGE_FRAME_MARKER_STATS=str(root/'frame-marker-statistics.sqlite'))
    os.environ['PERFSAGE_PARSE_ADMISSION'] = json.dumps(dict(directory=str(root/'parse-admission'),
        memory_bytes=args.memory_gib*1024**3, slots=args.workers, root_pid=os.getpid()))
    os.environ['CODRAX_DELIVERY_POLICY'] = json.dumps(dict(deadline=time.time()+args.timeout,
                                                         reserve_seconds=min(180, args.timeout/10)))
    logging.basicConfig(level=logging.WARNING, format='%(created).6f %(message)s', force=True)
    from perfsage.vnext import tasks, engine, run_publication
    from perfsage import result_retention
    from perfsage.vnext.result_store import ResultReader
    from perfsage import native_unit
    inventory = json.loads((root/'inputs.json').read_text(encoding='utf-8'))
    config = json.loads((ROOT/'src/perfsage/vnext/default_config.json').read_text(encoding='utf-8'))
    config.update(workers=args.workers, backend='cpp', frame_platform='all', history_runs=[])
    config['jank_detection'].update(mode='frame_duration', frame_duration_ms=args.threshold_ms)
    config['thresholds']['frame_duration_ms'] = args.threshold_ms
    for name in ('trace_streamer', 'llm', 'codrax', 'io_conversion'):
        config[name]['enabled'] = False
    config['source_contexts'] = {row['path']:dict(data_directory=str(Path(row['path']).parent),
        case_directory=str(Path(row['path']).parent.parent), business_identity_required=True)
        for row in inventory['entries']}
    write(root/'configuration.json', config)

    def observed(original, phase):
        def wrapped(*values, **options):
            marker(phase)
            try:return original(*values, **options)
            finally:marker(phase, 'completed')
        return wrapped
    # Delegate unchanged public operations; these wrappers only timestamp them.
    run_publication.render_run = observed(run_publication.render_run, 'report')
    run_publication.persist_analysis = observed(run_publication.persist_analysis, 'result_save')
    original_cleanup = result_retention.clean_completed_run
    result_retention.clean_completed_run = observed(original_cleanup, 'cleanup')
    engine.clean_completed_run = result_retention.clean_completed_run
    marker('import')
    started = time.perf_counter()
    record = dict(success=False, workspace=str(root/'workspace'))
    try:
        task = tasks.submit_trace_task(root/'workspace', 'local-version-memory-curve',
            [row['path'] for row in inventory['entries'] if row['side']=='target'],
            baseline=[row['path'] for row in inventory['entries'] if row['side']=='baseline'],
            configuration=config)
        write(root/'task.json', task)
        marker('execute', run_id=task['run_id'])
        result = tasks.execute_task(root/'workspace', task['run_id'], execution_workers=args.workers)
        marker('task_returned', status=result['status'])
        completed = time.perf_counter()
        analysis = Path(result['artifacts']['analysis.json'])
        header = ResultReader(analysis).read(('status','coverage','sources','case_batch_execution',
                                             'baseline_source_count','target_source_count','unit_count'))
        record.update(success=result['status']=='completed', task=result, analysis_header=header,
                      task_seconds=completed-started, implementation=native_unit.implementation_identity(),
                      observed_source_count=sum(s.get('status')=='observed' for s in header['sources']),
                      unique_trace_content_count=len({s.get('sha256') for s in header['sources']}))
        assert record['observed_source_count']==args.cases*2, record['observed_source_count']
        assert header['case_batch_execution']['completed']==args.cases, header['case_batch_execution']
        assert record['success'], result['status']
    except BaseException as exc:
        traceback.print_exc()
        record.update(error_type=type(exc).__name__, error=str(exc))
        raise
    finally:
        record['child_seconds'] = time.perf_counter()-started
        write(root/'result.json', record)
        marker('finished', 'completed' if record['success'] else 'failed')


def prepare(args, root):
    source_rows = [dict(path=str(Path(p).resolve()), sha256=digest(p), bytes=Path(p).stat().st_size)
                   for p in args.inputs]
    entries = []
    for case in range(args.cases):
        source = source_rows[case % len(source_rows)]
        for side in ('baseline', 'target'):
            path = root/'inputs'/side/('CurveCase%02d_1' % (case+1))/'hitrace'/Path(source['path']).name
            path.parent.mkdir(parents=True)
            shutil.copy2(source['path'], path)
            assert digest(path)==source['sha256']
            entries.append(dict(path=str(path.resolve()), side=side, case=case+1, **{
                key:source[key] for key in ('sha256','bytes')}))
    inventory = dict(entries=entries, originals=source_rows, cases=args.cases,
                     input_count=len(entries), unique_content_hashes=len({r['sha256'] for r in entries}),
                     construction='unchanged real Trace replicas; same content on both version sides')
    write(root/'inputs.json', inventory)
    return inventory


def classify(line, current):
    detail = re.search(r'\bphase=([^\s]+)', line)
    detail = detail.group(1).strip('"') if detail else ''
    stage = re.search(r'\bstage=([^\s]+)', line)
    stage = stage.group(1) if stage else ''
    if 'CURVE_EVENT ' in line:
        event = json.loads(line.split('CURVE_EVENT ',1)[1])
        if event['status']=='started':return event['phase'], event['phase']
        if event['phase']=='task_returned':return 'verification', event['status']
        if event['phase']=='finished':return 'finished', event['status']
        return current
    if stage=='native_reduce':return 'global_reduce', detail
    if stage=='report_generation' and 'status=running' in line:return 'report', 'report_generation'
    if stage in ('import_prepare','scope_catalog','input_discovery','trace_scan'):return 'import', stage
    if stage=='source_validation':return 'source_validation', stage
    if stage=='unit_phase' and 'status=running' in line:
        return dict(source_prepare='source_prepare',checkpoint_write='checkpoint',
                    checkpoint_callback='checkpoint', native_execute='case_analysis').get(detail, 'case_analysis'), detail
    if '[native_phase]' in line and ('status=started' in line or 'status=running' in line):
        return ('fact_loading' if detail=='load_sources' else 'case_analysis'), detail
    if 'stage=job_locals_released' in line:return 'case_release', 'job_locals_released'
    return current


def parent(args):
    import psutil
    from perfsage.workbench.processes import ProcessTree
    from perfsage.vnext.tasks import cancel_task
    root = Path(args.output).resolve()
    root.mkdir(parents=True, exist_ok=False)
    inventory = prepare(args, root)
    before = snapshot()
    write(root/'identity.json', dict(source_snapshot=before, library=args.library,
        library_sha256=digest(args.library), workers=args.workers, cases=args.cases,
        sampling_idle_seconds=.2, task_memory_budget_bytes=args.memory_gib*1024**3,
        host_total_bytes=psutil.virtual_memory().total, host_available_before=psutil.virtual_memory().available,
        benchmark_includes='task admission through publication, retention and process exit; local inputs only'))
    command = [sys.executable, '-B', str(Path(__file__).resolve()), *args.inputs,
               '--library', args.library, '--output', str(root), '--cases', str(args.cases),
               '--workers', str(args.workers), '--threshold-ms', str(args.threshold_ms),
               '--memory-gib', str(args.memory_gib), '--timeout', str(args.timeout), '--child']
    start_epoch = time.time()
    tree = ProcessTree(command, log_path=root/'worker.log', memory_bytes=args.memory_gib*1024**3)
    stage, detail = 'startup', ''
    pending = b''
    offset = 0
    guard = None
    guard_at = None
    pressure_samples = 0
    count = 0
    all_complete = True
    phase_summary = {}
    peak = dict(uss_bytes=0)
    events = []
    try:
        with (root/'samples.jsonl').open('w',encoding='utf-8') as raw, (root/'curve.csv').open('w',newline='',encoding='utf-8') as csvfile:
            fields = ['elapsed_seconds','uss_bytes','rss_bytes','private_committed_bytes','host_available_bytes',
                      'host_used_bytes','swap_used_bytes','cpu_seconds','process_count','memory_sample_complete','stage','detail']
            writer = csv.DictWriter(csvfile, fieldnames=fields)
            writer.writeheader()
            while True:
                sample = tree.sample()
                with (root/'worker.log').open('rb') as log:
                    log.seek(offset)
                    block = log.read()
                    offset += len(block)
                lines = (pending+block).split(b'\n')
                pending = lines.pop()
                for encoded in lines:
                    line = encoded.decode('utf-8', 'replace')
                    updated = classify(line,(stage,detail))
                    if updated!=(stage,detail) or 'CURVE_EVENT ' in line:
                        stamp = re.match(r'^(\d{10}\.\d+) ',line)
                        epoch = float(stamp.group(1)) if stamp else None
                        if 'CURVE_EVENT ' in line:
                            epoch=json.loads(line.split('CURVE_EVENT ',1)[1])['epoch']
                        event=dict(elapsed_seconds=sample['elapsed_seconds'] if epoch is None else epoch-start_epoch,
                                   stage=updated[0],detail=updated[1],line=line,
                                   timestamp_kind='external_observation' if epoch is None else 'producer_timestamp')
                        events.append(event)
                    stage,detail = updated
                committed = 0
                commit_complete = True
                for process in tuple(tree.members.values()):
                    try:committed += process.memory_info().private
                    except psutil.NoSuchProcess:pass
                    except (psutil.AccessDenied,AttributeError):commit_complete=False
                try:
                    if tree.process.poll() is None:committed += psutil.Process(tree.pid).memory_info().private
                except psutil.NoSuchProcess:pass
                host = psutil.virtual_memory()
                sample.update(private_committed_bytes=committed if commit_complete else None,
                              host_available_bytes=host.available,host_used_bytes=host.used,
                              swap_used_bytes=psutil.swap_memory().used,stage=stage,detail=detail)
                all_complete &= sample['memory_sample_complete']
                count += 1
                raw.write(json.dumps(sample)+'\n')
                raw.flush()
                writer.writerow({key:sample.get(key) for key in fields})
                csvfile.flush()
                if sample['uss_bytes']>peak['uss_bytes']:peak=dict(sample)
                state=phase_summary.setdefault(stage,dict(samples=0,peak_uss_bytes=0,peak_rss_bytes=0,
                    peak_private_committed_bytes=0,first_seconds=sample['elapsed_seconds'],last_seconds=0))
                state['samples']+=1
                state['last_seconds']=sample['elapsed_seconds']
                for field in ('uss_bytes','rss_bytes','private_committed_bytes'):
                    if sample.get(field) is not None:state['peak_'+field]=max(state['peak_'+field],sample[field])
                if tree.process.poll() is not None:break
                pressure=(sample['uss_bytes']>args.memory_gib*1024**3 or host.available<768*1024**2)
                pressure_samples=pressure_samples+1 if pressure else 0
                if guard is None and (pressure_samples>=3 or sample['elapsed_seconds']>args.timeout):
                    guard=dict(reason='host_or_task_memory' if pressure_samples>=3 else 'timeout',sample=sample)
                    guard_at=time.monotonic()
                    if (root/'task.json').is_file():
                        task=json.loads((root/'task.json').read_text(encoding='utf-8'))
                        cancel_task(root/'workspace',task['run_id'])
                    else:tree.terminate()
                if guard_at is not None and time.monotonic()-guard_at>30:tree.terminate()
                time.sleep(.2)
        exit_code=tree.process.wait(timeout=10)
    finally:
        if not tree.stopped():tree.terminate()
        stopped=tree.stopped()
        tree.close()
        write(root/'events.json',events)
        write(root/'resources.json',dict(exit_code=tree.process.returncode,sample_count=count,
            samples_complete=all_complete,peak=peak,phases=phase_summary,guard=guard,tree_stopped=stopped,
            source_generation_unchanged=before==snapshot(),
            originals_unchanged=all(digest(r['path'])==r['sha256'] for r in inventory['originals'])))
    print(json.dumps(dict(exit_code=exit_code,peak_uss_bytes=peak['uss_bytes'],peak_stage=peak.get('stage'),
                          peak_detail=peak.get('detail'),guard=guard is not None,tree_stopped=stopped)),flush=True)
    return exit_code


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs',nargs='+')
    parser.add_argument('--library',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--cases',type=int,default=4)
    parser.add_argument('--workers',type=int,default=1)
    parser.add_argument('--threshold-ms',type=float,default=33.3)
    parser.add_argument('--memory-gib',type=int,default=4)
    parser.add_argument('--timeout',type=float,default=2400)
    parser.add_argument('--child',action='store_true')
    args=parser.parse_args()
    if args.child:child(args)
    else:raise SystemExit(parent(args))
