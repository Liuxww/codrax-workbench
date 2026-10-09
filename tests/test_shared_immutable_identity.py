import json
from pathlib import Path
import pytest
from perfsage.source_identity import immutable_identity,fingerprint,validate_identity
from perfsage.workbench.shared_directories import configure,public_roots
from perfsage.workbench.storage import Store,encode
from perfsage.workbench.inputs import prepare_dataset,validate_manifest_entry
from perfsage.vnext import tasks
from perfsage.vnext.configuration import load_configuration

TRACE=('main-10 ( 100) [000] .... 1.000000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n'
       'main-10 ( 100) [000] .... 1.000001: tracing_mark_write: B|10|Choreographer#doFrame 100\n'
       'main-10 ( 100) [000] .... 1.120001: tracing_mark_write: E\n')


def test_shared_preparation_submission_parse_and_resume_without_full_hash(tmp_path,monkeypatch):
    root=tmp_path/'mount';root.mkdir();trace=root/'a.ftrace';trace.write_text(TRACE)
    store=Store(tmp_path/'service').initialize()
    configure(store,[dict(id='lab',label='lab',path=str(root))]);mount=public_roots(store)[0]
    with store.db(write=True) as db:
        db.execute("INSERT INTO users(id,username,password_hash) VALUES('u','u','unused')")
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                   ('data',mount['project_id'],'u','accepted',encode(dict(sources=[dict(root_id=mount['id'],relative_path='a.ftrace',kind='trace')])),0))
    def forbidden(path,*args,**kwargs):
        if Path(path).resolve()==trace.resolve():pytest.fail('shared Trace was fully hashed')
        return original_digest(path,*args,**kwargs)
    from perfsage.vnext.importer import digest as original_digest
    monkeypatch.setattr('perfsage.workbench.inputs._hash',lambda *args:pytest.fail('shared preparation hashed content'))
    for module,name in [('perfsage.vnext.importer','digest'),('perfsage.vnext.window_tasks','digest'),
                        ('perfsage.vnext.engine','file_digest'),('perfsage.trace_pipeline_vnext','file_digest')]:
        monkeypatch.setattr(module+'.'+name,forbidden)
    manifest=prepare_dataset(store,'data');entry=manifest['entries'][0]
    assert entry['file_identity']['kind']=='immutable_shared/1'
    assert prepare_dataset(store,'data')==manifest
    assert validate_manifest_entry(store,mount['project_id'],entry)==trace
    monkeypatch.setattr('perfsage.vnext.importer.detect',lambda *args:pytest.fail('prepared immutable format was read again'))
    config=load_configuration();config['workers']=1
    config['codrax']={'enabled':False};config['llm']={'enabled':False}
    config['jank_detection']['mode']='frame_duration'
    config['source_contexts']={str(trace.resolve()):dict(file_identity=entry['file_identity'])}
    # Exercise the workbench handoff instead of only passing a handcrafted engine config.
    from perfsage.workbench.worker import submit_analysis
    job=dict(id='job',project_id=mount['project_id'],attempt=1,engine_request_id='request')
    monkeypatch.setattr('perfsage.workbench.worker.frozen_inputs',lambda *args:[entry])
    monkeypatch.setattr('perfsage.workbench.worker.cancellation_requested',lambda *args:False)
    submitted=submit_analysis(store,job,dict(configuration=config,kind='trace'))
    from perfsage.workbench.worker import execution_workspace
    workspace=execution_workspace(store,job)
    result=tasks.execute_task(workspace,submitted['run_id'])
    assert result['status'] in ('completed','partial')
    assert tasks.execute_task(workspace,submitted['run_id'],resume=True)['status'] in ('completed','partial')
    imported=json.loads((workspace/'e'/submitted['run_id']/'import.json').read_text())
    assert imported['sources'][0]['file_identity']==entry['file_identity']
    trace.write_text(TRACE+'changed')
    from perfsage.workbench.contracts import WorkbenchError
    with pytest.raises(WorkbenchError,match='input_changed'):validate_manifest_entry(store,mount['project_id'],entry)


def test_scan_reuses_format_only_for_unchanged_immutable_source(tmp_path,monkeypatch,capsys):
    from perfsage.vnext import importer
    trace=tmp_path/'a.ftrace';trace.write_text(TRACE)
    key=str(trace.resolve())
    identity=immutable_identity(trace,['mount',1,'target'],fingerprint(trace.stat()))
    original=importer.detect;calls=[]
    def detect(*args,**kwargs):
        calls.append(args[0]);return original(*args,**kwargs)
    monkeypatch.setattr(importer,'detect',detect)
    rows=importer.scan([trace],immutable_sources={key:identity},prepared_formats={key:'text_ftrace'})
    assert rows[0].status=='observed' and calls==[]
    assert '属性校验 1份 | 全量校验 0份' in capsys.readouterr().err
    # A declared prepared format cannot bypass content inspection on old inputs.
    importer.scan([trace],prepared_formats={key:'text_ftrace'})
    assert calls==[trace.resolve()]
    assert '属性校验 0份 | 全量校验 1份' in capsys.readouterr().err
    trace.write_text(TRACE+'changed')
    rows=importer.scan([trace],immutable_sources={key:identity},prepared_formats={key:'text_ftrace'})
    assert rows[0].status=='failed' and calls==[trace.resolve()]


def test_identity_distinguishes_paths_sides_and_replacements(tmp_path):
    one=tmp_path/'one';two=tmp_path/'two';one.write_text('same');two.write_text('same')
    identity=immutable_identity(one,['root',1,'target'],fingerprint(one.stat()))
    assert validate_identity(one,identity)==identity['key']
    assert immutable_identity(two,['root',1,'target'],fingerprint(two.stat()))['key']!=identity['key']
    assert immutable_identity(one,['root',1,'baseline'],fingerprint(one.stat()))['key']!=identity['key']
    one.write_text('new content')
    with pytest.raises(ValueError,match='changed'):validate_identity(one,identity)


def test_window_and_startup_parsing_use_fast_identity(tmp_path,monkeypatch):
    trace=tmp_path/'a.ftrace';trace.write_text(TRACE)
    identity=immutable_identity(trace,['mount',1,'target'],fingerprint(trace.stat()))
    config=load_configuration();config['_workspace']=str(tmp_path/'windows')
    config['source_contexts']={str(trace.resolve()):dict(file_identity=identity)}
    original_digest=__import__('perfsage.vnext.importer',fromlist=['digest']).digest
    def forbidden(path,*args,**kwargs):
        if Path(path).resolve()==trace.resolve():pytest.fail('Trace was fully hashed')
        return original_digest(path,*args,**kwargs)
    for module,name in [('perfsage.vnext.importer','digest'),('perfsage.vnext.engine','file_digest'),
                        ('perfsage.trace_pipeline_vnext','file_digest')]:
        monkeypatch.setattr(module+'.'+name,forbidden)
    from perfsage.vnext.window_analysis import _load_window_trace
    _load_window_trace(trace,config)
    from perfsage.startup_pipeline import _parse_cached
    first,hit=_parse_cached(trace,tmp_path/'startup',immutable_identity=identity)
    second,warm=_parse_cached(trace,tmp_path/'startup',immutable_identity=identity)
    assert not hit and warm
    assert first['_trace_snapshot']['functions']==second['_trace_snapshot']['functions']


def test_changed_during_parse_is_not_cached(tmp_path,monkeypatch):
    trace=tmp_path/'a.ftrace';trace.write_text(TRACE)
    identity=immutable_identity(trace,['mount',1,'target'],fingerprint(trace.stat()))
    from perfsage import trace_pipeline_vnext as pipeline
    original=pipeline.native_trace.TextTraceSession
    def changing(path,**limits):
        session=original(path,**limits)
        trace.write_text(TRACE+'changed')
        return session
    monkeypatch.setattr(pipeline.native_trace,'TextTraceSession',changing)
    with pytest.raises(ValueError,match='attributes changed'):
        pipeline.snapshot(trace,identity['key'],immutable_identity=identity)
