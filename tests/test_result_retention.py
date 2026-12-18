import json
from pathlib import Path
import pytest
from perfsage.result_retention import cache_home, clean_completed_run


def published(root):
    root.mkdir()
    (root/'report.html').write_text('report')
    (root/'result.json').write_text('{}')


@pytest.mark.parametrize('external',[False,True])
def test_inventory_is_temporary_but_final_selection_survives(tmp_path,external):
    from perfsage.runtime_storage import artifact_directory
    run=tmp_path/'run'
    published(run)
    storage={'checkpoints':str(tmp_path/'checkpoints')} if external else {}
    (run/'import.json').write_text(json.dumps({'_runtime_storage':storage}))
    plan=run/'native-fragment-plan.json'
    plan.write_text('{}')
    inventory=artifact_directory(run,'native-planning-results')
    inventory.mkdir(parents=True)
    (inventory/'catalogue.json').write_text('{}')
    clean_completed_run(run,'running')
    assert inventory.is_dir()
    clean_completed_run(run,'completed')
    assert not inventory.exists() and plan.read_text()=='{}'


def test_only_terminal_export_releases_owned_frame_payload(tmp_path):
    from perfsage.vnext.result_writer import write_frame_preview
    from perfsage.vnext.result_store import ResultReader,write_result
    from perfsage.result_retention import working_targets,existing_working_targets
    run=tmp_path/'run';published(run)
    path=run/'analysis.json'
    data=dict(findings=[dict(observation_id='saved')])
    write_frame_preview(path,data)
    payload=ResultReader(path).frame_payload
    other=run/'frame-data-user.json'
    other.write_text('keep')
    assert all(payload not in read(run) for read in (working_targets,existing_working_targets))
    write_result(path,data)
    assert all(payload in read(run) for read in (working_targets,existing_working_targets))
    clean_completed_run(run,'completed',protected_paths=[payload])
    assert payload.exists()
    clean_completed_run(run,'completed')
    assert not payload.exists() and other.exists() and ResultReader(path).read()==data


def test_cleanup_only_removes_owned_work_and_preserves_results_and_other_tasks(tmp_path):
    run=tmp_path/'run';published(run)
    for name in ('trace-downloads','trace_cache','stage-cache','codrax'):
        directory=run/name;directory.mkdir();(directory/'data.db').write_bytes(b'123')
    (run/'fact-query-cache.sqlite.artifacts').mkdir()
    (run/'fact-query-cache.sqlite.artifacts'/'fact').write_bytes(b'12')
    (run/'startup-checkpoints.json').write_text('{}')
    external=tmp_path/'original.sys';external.write_bytes(b'original')
    shared=tmp_path/'stage-cache';shared.mkdir();(shared/'other.db').write_bytes(b'other')
    receipt=clean_completed_run(run,'completed')
    assert receipt['status']=='completed' and receipt['removed_bytes']==16
    assert external.read_bytes()==b'original' and (shared/'other.db').is_file()
    assert (run/'report.html').is_file() and (run/'result.json').is_file()
    assert not (run/'trace_cache').exists()
    assert clean_completed_run(run,'completed')['removed_bytes']==16


def test_completed_cleanup_releases_only_this_runs_external_copies(tmp_path):
    from perfsage.runtime_storage import artifact_directory
    run=tmp_path/'run';published(run)
    storage={'shared_traces':str(tmp_path/'trace-disk')}
    (run/'import.json').write_text(json.dumps({'_runtime_storage':storage}))
    copies=artifact_directory(run,'case-inputs');copies.mkdir(parents=True)
    (copies/'one.sys').write_bytes(b'copy')
    other=artifact_directory(tmp_path/'other-run','case-inputs',storage=storage)
    other.mkdir(parents=True);(other/'two.sys').write_bytes(b'keep')
    assert clean_completed_run(run,'cancelled') is None
    assert copies.is_dir()
    receipt=clean_completed_run(run,'completed')
    assert receipt['removed_bytes']==4 and receipt['removed']==['external-case-inputs']
    assert not copies.exists() and (other/'two.sys').is_file() and (run/'report.html').is_file()


@pytest.mark.parametrize('capture',[False,True])
def test_published_run_releases_frame_work_unless_owned_by_case_delivery(tmp_path,capture):
    run=tmp_path/'run';published(run)
    (run/'analysis.json').write_text('{}')
    frames=run/'completed-frames';frames.mkdir()
    (frames/'unit.sqlite').write_bytes(b'frames')
    legacy=run/'completed-frames.sqlite-wal';legacy.write_bytes(b'wal')
    names=['import.json','native-unit-order.json','native-frame-marker-history.json']
    if capture:names.append('case-receipts.json')
    for name in names:
        (run/name).write_text('{"receipts":[]}')

    assert clean_completed_run(run,'completed')['removed_bytes']==(0 if capture else 9)
    assert frames.exists() is capture and legacy.exists() is capture
    assert all((run/name).is_file() for name in names)


@pytest.mark.parametrize('status',['failed','cancelled','partial','running'])
def test_incomplete_tasks_preserve_recovery_data(tmp_path,status):
    run=tmp_path/'run';published(run)
    (run/'trace_cache').mkdir()
    assert clean_completed_run(run,status) is None
    assert (run/'trace_cache').exists()


def test_external_symlink_is_never_followed(tmp_path):
    run=tmp_path/'run';published(run)
    external=tmp_path/'external';external.mkdir();(external/'raw.sys').write_text('secret')
    try:(run/'trace_cache').symlink_to(external,target_is_directory=True)
    except OSError:pytest.skip('symlink privilege unavailable')
    assert clean_completed_run(run,'pass')['status']=='pending'
    assert (external/'raw.sys').is_file()


def test_new_cache_layout_is_run_owned_and_old_layout_is_preserved(tmp_path):
    run=tmp_path/'run'
    assert cache_home(run,{'cache_scope':'run'})==run
    assert cache_home(run,{})==tmp_path
    assert cache_home(run)==run


def test_completed_cleanup_releases_enrichment_but_preserves_tools_and_speed_metrics(tmp_path):
    run=tmp_path/'run';published(run)
    for name in ('io-conversion','local-tools','codrax-metrics'):
        folder=run/name;folder.mkdir();(folder/'request.json').write_text('{}')
    for name in ('io-conversion-cache.sqlite','io-conversion-cache.sqlite-wal'):
        (run/name).write_bytes(b'cache')
    tool=tmp_path/'local-tools';tool.mkdir();(tool/'scope_catalog.py').write_text('external')
    receipt=clean_completed_run(run,'completed')
    assert receipt['status']=='completed'
    assert all(not (run/name).exists() for name in ('io-conversion','local-tools',
               'io-conversion-cache.sqlite','io-conversion-cache.sqlite-wal'))
    # Agent monitoring consumes these bounded endpoint summaries after cleanup.
    assert (run/'codrax-metrics'/'request.json').is_file()
    assert (tool/'scope_catalog.py').read_text()=='external'


def test_branded_report_is_sufficient_for_completed_cleanup(tmp_path):
    run=tmp_path/'run';published(run)
    (run/'report.html').rename(run/'codrax-report.html')
    cache=run/'trace_cache';cache.mkdir();(cache/'data.db').write_bytes(b'123')
    assert clean_completed_run(run,'completed')['removed_bytes']==3
    assert (run/'codrax-report.html').is_file() and not cache.exists()


def test_indexes_parser_artifacts_and_temporaries_are_released(tmp_path):
    run=tmp_path/'run';published(run)
    for name in ('compact-indices','official-traces','tmp','temp','case-caches'):
        directory=run/name;directory.mkdir();(directory/'data.psidx').write_bytes(b'123')
    for name in ('output.part','output.tmp','fact-query-cache.sqlite.leases','fact-query-cache.sqlite.artifacts'):
        target=run/name
        if name.endswith(('.leases','.artifacts')):target.mkdir();(target/'data').write_bytes(b'123')
        else:target.write_bytes(b'123')
    (run/'fact-query-cache.sqlite.report').write_bytes(b'not a cache')
    (run/'import.json').write_text('{}');(run/'reconciliation.json').write_text('{}')
    receipt=clean_completed_run(run,'completed')
    assert receipt['status']=='completed' and receipt['removed_bytes']==27
    assert (run/'fact-query-cache.sqlite.report').exists()
    assert (run/'import.json').exists() and (run/'reconciliation.json').exists()


@pytest.mark.parametrize('status',['running','partial','failed','cancelled','queued'])
def test_published_files_do_not_override_unfinished_task_state(tmp_path,status):
    import sqlite3
    run=tmp_path/'run';published(run)
    cache=run/'compact-indices';cache.mkdir();(cache/'data.psidx').write_bytes(b'123')
    with sqlite3.connect(str(tmp_path/'catalog.sqlite')) as db:
        db.execute('CREATE TABLE window_task(run_id TEXT,status TEXT,cancel_requested INTEGER)')
        db.execute('INSERT INTO window_task VALUES(?,?,0)',('run',status))
    assert clean_completed_run(run,'completed') is None
    assert (cache/'data.psidx').exists()


@pytest.mark.parametrize('legacy',[False,True])
def test_trace_task_nested_catalog_and_completion_release(tmp_path,legacy):
    import sqlite3
    from perfsage.vnext.window_tasks import _catalog
    parent=tmp_path/'e';parent.mkdir();run=parent/'run';published(run)
    cache=run/'compact-indices';cache.mkdir();(cache/'data.psidx').write_bytes(b'123')
    database=tmp_path/'catalog.sqlite' if legacy else _catalog(tmp_path).path
    with sqlite3.connect(str(database)) as db:
        if legacy:db.execute('CREATE TABLE window_task(run_id TEXT,status TEXT,cancel_requested INTEGER)')
        db.execute("INSERT INTO window_task(run_id,status,cancel_requested) VALUES('run','running',0)")
    assert clean_completed_run(run,'completed') is None
    with sqlite3.connect(str(database)) as db:db.execute("UPDATE window_task SET status='completed'")
    assert clean_completed_run(run,'completed')['removed_bytes']==3


def test_cleanup_failure_preserves_result_and_is_retryable(tmp_path,monkeypatch):
    run=tmp_path/'run';published(run);cache=run/'compact-indices';cache.mkdir()
    path=cache/'index.psidx';path.write_bytes(b'123')
    unlink=Path.unlink
    def fail(target,*args,**kwargs):
        if target==path:raise PermissionError('synthetic')
        return unlink(target,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',fail)
    assert clean_completed_run(run,'completed')['status']=='pending'
    assert (run/'result.json').is_file() and (run/'report.html').is_file()
    monkeypatch.setattr(Path,'unlink',unlink)
    assert clean_completed_run(run,'completed')['status']=='completed'


def test_indexed_result_remains_readable_after_cache_cleanup(tmp_path):
    from perfsage.vnext.result_store import write_result,read_result,ResultReader
    run=tmp_path/'run';published(run)
    result=dict(status='completed',groups=[dict(group_id='g',cause='known')],
                metrics=[dict(side='baseline',metric_kind='jank',count=3)],
                ledgers=dict(overall=dict(target=0,baseline=3,delta=-3)),
                findings=[dict(observation_id='o',result=dict(evidence=[{'fact':'confirmed','duration_us':123}]))])
    write_result(run/'analysis.json',result)
    cache=run/'compact-indices';cache.mkdir();(cache/'index.psidx').write_bytes(b'regenerable')
    assert clean_completed_run(run,'completed')['status']=='completed'
    assert read_result(run/'analysis.json')==result
    assert ResultReader(run/'analysis.json').has_field('groups')


def test_manifest_input_is_not_deleted_even_inside_work_directory(tmp_path):
    run=tmp_path/'run';published(run)
    cache=run/'official-traces';cache.mkdir();source=cache/'original.ftrace';source.write_bytes(b'original')
    (run/'import.json').write_text(json.dumps({'sources':[{'path':str(source)}]}))
    clean_completed_run(run,'completed')
    assert source.read_bytes()==b'original'


@pytest.mark.parametrize('receipt',['{', '[]', '{"removed_bytes":"invalid"}', '{"removed":false}'])
def test_invalid_cleanup_receipt_does_not_fail_published_analysis(tmp_path,receipt):
    run=tmp_path/'run';published(run)
    (run/'result-retention.json').write_text(receipt)
    cache=run/'trace_cache';cache.mkdir();(cache/'data.db').write_bytes(b'123')
    result=clean_completed_run(run,'completed')
    assert result['status']=='completed' and result['removed_bytes']==3
    assert json.loads((run/'result-retention.json').read_text())==result
