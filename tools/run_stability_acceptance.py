"""Run bounded real-resource scenarios against an explicit frozen native build.

No worker/scheduler implementation lives here. Each node is a normal pytest
behavior test; this entry point only imposes owned-process/disk/host safety and
records structured results. Nonzero exit means a product/test/safety failure.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET


SCENARIOS=[
 ('sqlite_process_retry','real SQLite process + upload + prepare',
  ['test_stability_control_plane.py::test_real_process_writer_upload_prepare_retry'],
  'A real independent writer holds >100ms; upload registers once and prepares complete bytes after admission retry.'),
 ('sqlite_deadline_and_cancel','real SQLite + HTTP',
  ['test_stability_control_plane.py::test_http_writer_deadline_has_retryable_response_and_recovers',
   'test_stability_control_plane.py::test_storage_timeout_preserves_sqlite_error_and_body_errors_are_not_retryable',
   'test_workbench_storage_contention.py::test_writer_deadline_does_not_enter_body_and_remains_usable',
   'test_workbench_storage_contention.py::test_cancel_during_publication_lock_wait_leaves_no_asset'],
  'Configured short deadline is bounded/retryable, no transaction-body replay, no partial asset; cancellation returns and subsequent writes succeed.'),
 ('acquire_release_prepare_race','real SQLite threads + production transfer/release/preparation',
  ['test_stability_control_plane.py::test_parallel_acquire_release_upload_prepare_preserves_manifest',
   'test_version_release_contention.py::test_parallel_source_release_preserves_both_pending_protocols'],
  'Concurrent release, controlled-provider acquire and upload/prepare preserve all distinct sources and two-phase release protocol.'),
 ('cache_reclaim_deadline','forced filesystem race in owned child',
  ['test_stability_control_plane.py::test_reclaim_conflict_obeys_configured_deadline'],
  'Persistent forced replacement of expired real lease files still obeys configured deadline; no hang.'),
 ('launch_cancel_progress','real Store + real queue/launch with cancellation interposition',
  ['test_stability_control_plane.py::test_queue_cancel_between_selection_and_launch_releases_guard'],
  'Cancel selected job before actual begin_attempt; fresh queue removes it, tick exits, guard and later admission remain available.'),
 ('memory_protection','real ProcessTree/psutil + bounded 64MiB allocation',
  ['test_stability_control_plane.py::test_real_child_memory_limit_cancels_without_host_oom',
   'test_workbench_scheduler.py::test_shared_worker_budget_allows_same_user_and_project'],
  'Real child exceeds 32MiB USS budget; registered tree is cancelled with diagnostics, worker slots are not oversubscribed.'),
 ('worker_exit_resume','real owned ProcessTree + persistent job authority',
  ['test_stability_control_plane.py::test_real_worker_exit_requires_explicit_resume'],
  'Child exit17 is recovery_required, never completed; only explicit resume restores eligibility.'),
 ('native_checkpoint_corruption','actual native unit + actual checkpoint',
  ['test_stability_native_recovery.py::test_actual_native_checkpoint_rejects_corruption_then_restores'],
  'Corrupt saved actual native outcome fails integrity gate; restoring original bytes recovers the identical outcome.'),
 ('native_cancel_resume','actual multi-case native task',
  ['test_native_version_acceptance.py::test_cancelled_multicase_task_resumes_committed_case_without_reanalysis'],
  'Cancel after first committed case; explicit resume retains committed unit and finishes report without recomputing it.'),
 ('publication_memory_disk_recovery','actual native worker + real SQLite rollback/fault injection',
  ['test_stability_native_recovery.py::test_native_done_publication_fault_rolls_back_and_explicit_resume_publishes'],
  'After native/report completion, injected MemoryError/ENOSPC before terminal commit rolls back all artifacts; explicit resume publishes without native recomputation.'),
 ('report_required_atomicity','real service artifact transaction',
  ['test_workbench_atomic_publication.py::test_success_without_report_is_not_committed',
   'test_workbench_atomic_publication.py::test_completion_failure_rolls_back_registered_artifacts'],
  'Missing report cannot complete; terminal-commit failure rolls back artifact registrations.'),
 ('version_four_trace_e2e','actual local catalog + localhost download + Store worker + native/reduce/report',
  ['test_workbench_version_comparison_simulation.py::test_two_target_two_baseline_real_comparison[normal-baseline]'],
  'Four synthetic target/baseline captures complete preparation, native, reduce and published report with complete source/operation identities.'),
 ('failed_source_sibling_recovery','real input preparation/Store; controlled provider, no native execution',
  ['test_stability_native_recovery.py::test_failed_source_sibling_recovery_short_workspace'],
  'One failed input preserves valid sibling/explicit failure manifest; retry restores complete source set without downloading valid sibling again.'),
]


def bytes_in(root):
    total=0
    for directory,folders,files in os.walk(str(root),followlinks=False):
        folders[:]=[name for name in folders if not (Path(directory)/name).is_symlink()]
        for name in files:
            path=Path(directory)/name
            try:
                if not path.is_symlink():total+=path.stat().st_size
            except FileNotFoundError:pass
    return total


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--native-library',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--scratch',required=True,type=Path)
    parser.add_argument('--dependency-path',action='append',default=[])
    parser.add_argument('--profile',choices=('quick','bounded-stress'),default='quick')
    parser.add_argument('--owned-root',type=Path)
    parser.add_argument('--only',default='')
    args=parser.parse_args()
    source=Path(__file__).resolve().parents[1]
    args.output=args.output.resolve();args.scratch=args.scratch.resolve()
    if args.output.exists() and any(args.output.iterdir()):raise SystemExit('output must be a new/empty owned directory')
    if args.scratch.exists() and any(args.scratch.iterdir()):raise SystemExit('scratch must be a new/empty owned directory')
    args.output.mkdir(parents=True,exist_ok=True);args.scratch.mkdir(parents=True,exist_ok=True)
    fixed_bytes=bytes_in(args.owned_root.resolve()) if args.owned_root else bytes_in(source)
    for path in reversed(args.dependency_path):sys.path.insert(0,path)
    import psutil
    assert tuple(map(int,psutil.__version__.split('.')[:2]))>=(6,1),'real working psutil required'
    env=os.environ.copy()
    env.update(PYTHONPATH=os.pathsep.join([str(source/'src'),str(source/'tests')]+args.dependency_path),
               PYTHONDONTWRITEBYTECODE='1',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',PYTHONUTF8='1',PERFSAGE_NATIVE_LIBRARY=str(args.native_library.resolve()))
    env.pop('PERFSAGE_DISABLE_NATIVE',None)
    digest=lambda:hashlib.sha256(args.native_library.read_bytes()).hexdigest()
    native_sha=digest();rows=[]
    source_hashes={name:hashlib.sha256((source/name).read_bytes()).hexdigest() for name in (
        'src/perfsage/workbench/storage.py','src/perfsage/workbench/app.py','src/perfsage/stage_cache_vnext.py',
        'tests/test_stability_control_plane.py','tests/test_stability_native_recovery.py')}
    selected=[row for row in SCENARIOS if not args.only or row[0] in args.only.split(',')]
    if args.only and len(selected)!=len(set(args.only.split(','))):raise SystemExit('unknown scenario')
    repeats=1 if args.profile=='quick' else 3
    started_all=time.monotonic()
    for repeat in range(repeats):
        for index,(name,coverage,nodes,expected) in enumerate(selected):
            host=psutil.virtual_memory()
            if host.available/host.total<.1:
                stopped=dict(case=name,setup=coverage,expected=expected,result='safety_stopped',failure='host_available_below_10_percent',
                             elapsed_s=0,rss_peak_bytes=0,cleanup=dict(root_started=False,leaked_owned_pids=[]))
                rows.append(stopped)
                (args.output/'results.json').write_text(json.dumps(dict(schema='perfsage-stability-acceptance/1',rows=rows,native_sha256=native_sha),indent=2),encoding='utf8')
                return 2
            folder=args.output/('%02d-'%repeat+name);folder.mkdir()
            temp=args.scratch/('%02d-%02d'%(repeat,index));temp.mkdir()
            evidence=folder/'evidence';evidence.mkdir()
            env['STABILITY_EVIDENCE_DIR']=str(evidence)
            xml=folder/'junit.xml'
            command=[sys.executable,'-m','pytest','-q','-p','no:cacheprovider','-c',str(source/'tests'/'stability-pytest.ini'),
                     '--confcutdir',str(source),'--basetemp',str(temp/'p'),'--junitxml',str(xml)]+[str(source/'tests'/node) for node in nodes]
            scene_timeout=150 if name=='version_four_trace_e2e' else 90
            started=time.monotonic();samples=[];tracked={};safety=None;monitor_errors=[];peak=0;disk=0;last_disk=-1
            with (folder/'pytest.log').open('w',encoding='utf8') as log:
                child=subprocess.Popen(command,cwd=str(source),env=env,stdout=log,stderr=subprocess.STDOUT)
                root=psutil.Process(child.pid);tracked[(root.pid,root.create_time())]=root
                while True:
                    elapsed=time.monotonic()-started
                    for key,process in list(tracked.items()):
                        try:
                            if process.create_time()!=key[1]:continue
                            for item in process.children(recursive=True):tracked[(item.pid,item.create_time())]=item
                        except psutil.NoSuchProcess:pass
                        except psutil.AccessDenied as error:monitor_errors.append(type(error).__name__)
                    members=[]
                    for key,process in list(tracked.items()):
                        try:
                            if process.create_time()==key[1]:members.append(dict(pid=key[0],rss_bytes=process.memory_info().rss,cpu_s=sum(process.cpu_times()[:2])))
                        except psutil.NoSuchProcess:pass
                        except psutil.AccessDenied as error:monitor_errors.append(type(error).__name__)
                    rss=sum(row['rss_bytes'] for row in members);peak=max(peak,rss)
                    samples.append(dict(elapsed_s=round(elapsed,4),rss_bytes=rss,processes=members))
                    if elapsed-last_disk>=1:
                        disk=fixed_bytes+bytes_in(args.scratch)+bytes_in(args.output);last_disk=elapsed
                    host=psutil.virtual_memory()
                    if host.available/host.total<.1:safety='host_available_below_10_percent'
                    elif rss>1024**3:safety='owned_process_tree_above_1GiB'
                    elif disk>500*1024**2:safety='scratch_output_above_500MiB'
                    elif elapsed>scene_timeout:safety='scenario_timeout_%ds'%scene_timeout
                    elif monitor_errors:safety='process_monitor_access_denied'
                    if safety or child.poll() is not None:break
                    time.sleep(.05)
                if safety:
                    for key,process in reversed(list(tracked.items())):
                        try:
                            if process.create_time()==key[1]:process.terminate()
                        except psutil.NoSuchProcess:pass
                    child.wait(timeout=8)
                else:child.wait(timeout=3)
            leaked=[]
            for key,process in list(tracked.items()):
                try:
                    if process.create_time()==key[1] and process.is_running():
                        leaked.append(key[0]);process.terminate()
                except psutil.NoSuchProcess:pass
            tests=[]
            if xml.exists():
                for item in ET.parse(xml).getroot().iter('testcase'):
                    failed=item.find('failure');failed=failed if failed is not None else item.find('error')
                    tests.append(dict(name=item.attrib['name'],duration_s=float(item.attrib.get('time',0)),
                                      result='failed' if failed is not None else 'skipped' if item.find('skipped') is not None else 'passed',
                                      failure=failed.attrib.get('message') if failed is not None else None))
            row=dict(case=name,repeat=repeat,setup=coverage,failure=safety or ('pytest_failure' if child.returncode else None),expected=expected,
                     result='passed' if child.returncode==0 and tests and all(x['result']=='passed' for x in tests) and not safety and not leaked else 'failed',
                     exit_code=child.returncode,scene_timeout_s=scene_timeout,elapsed_s=round(time.monotonic()-started,4),rss_peak_bytes=peak,scratch_output_bytes=disk,
                     cleanup=dict(leaked_owned_pids=leaked,root_exited=child.poll() is not None),tests=tests,log=str(folder/'pytest.log'),evidence_dir=str(evidence))
            rows.append(row)
            (folder/'resources.json').write_text(json.dumps(samples,indent=2),encoding='utf8')
            summary=dict(schema='perfsage-stability-acceptance/1',suite_baseline_commit='0bcaf7da35da6ff3ce4e301057c30c415e7682f4',source=str(source),source_sha256=source_hashes,profile=args.profile,
                         native_library=str(args.native_library),native_sha256=native_sha,python=sys.version,platform=sys.platform,
                         psutil_version=psutil.__version__,limits=dict(scene_timeout_s=90,full_e2e_timeout_s=150,tree_rss_bytes=1024**3,temp_bytes=500*1024**2,host_min_available_ratio=.1),
                         rows=rows,elapsed_s=round(time.monotonic()-started_all,3))
            (args.output/'results.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
            print(name,row['result'],row['elapsed_s'],round(peak/1024**2,1),'MiB',len(tests),'tests',flush=True)
            if safety:break
        if any(row.get('result')=='safety_stopped' or row.get('failure','').startswith(('host_','owned_','scratch_','process_monitor')) for row in rows if row.get('failure')):break
    assert digest()==native_sha,'frozen native library changed during test'
    return 0 if rows and all(row['result']=='passed' for row in rows) else 1


if __name__=='__main__':sys.exit(main())
