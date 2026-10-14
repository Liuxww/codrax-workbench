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
    original_open=Path.open
    def no_trace_read(path,*args,**kwargs):
        if path==trace:pytest.fail('preparation opened Trace content')
        return original_open(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',no_trace_read)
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
    monkeypatch.setattr(Path,'open',original_open)
    from perfsage.vnext.importer import detect as original_detect
    detected=[]
    def record_detect(*args,**kwargs):
        detected.append(args[0]);return original_detect(*args,**kwargs)
    monkeypatch.setattr('perfsage.vnext.importer.detect',record_detect)
    config=load_configuration();config['workers']=1
    config['codrax']={'enabled':False};config['llm']={'enabled':False}
    config['jank_detection']['mode']='frame_duration'
    config['source_contexts']={str(trace.resolve()):dict(file_identity=entry['file_identity'])}
    # Exercise the workbench handoff instead of only passing a handcrafted engine config.
    from perfsage.workbench.worker import submit_analysis
    job=dict(id='job',project_id=mount['project_id'],attempt=1,engine_request_id='request')
    monkeypatch.setattr('perfsage.workbench.worker.frozen_inputs',lambda *args:[entry])
    monkeypatch.setattr('perfsage.workbench.worker.cancellation_requested',lambda *args:False)
    submitted=submit_analysis(store,job,dict(dataset_ids=['data'],configuration=config,kind='trace'))
    assert detected==[]
    from perfsage.workbench.worker import execution_workspace
    workspace=execution_workspace(store,job)
    result=tasks.execute_task(workspace,submitted['run_id'])
    assert result['status'] in ('completed','partial')
    assert tasks.execute_task(workspace,submitted['run_id'],resume=True)['status'] in ('completed','partial')
    imported=json.loads((workspace/'e'/submitted['run_id']/'import.json').read_text())
    assert imported['sources'][0]['file_identity']==entry['file_identity']
    assert imported['sources'][0]['status']=='discovered'
    assert detected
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


def test_two_hundred_registered_inputs_do_not_repeat_directory_queries(tmp_path,monkeypatch):
    from perfsage.vnext.engine import create_run
    mount=tmp_path/'mount';mount.mkdir()
    paths=[];contexts={}
    for index in range(200):
        path=mount/('%03d.ftrace'%index);path.write_text(TRACE)
        path=path.resolve();paths.append(path)
        contexts[str(path)]=dict(file_identity=immutable_identity(path,['mount',1,'target'],fingerprint(path.stat())),
                                 prepared_format='text_ftrace')
    selected=set(paths);queries=[];original=Path.is_dir
    def is_dir(path):
        if path in selected:queries.append(path)
        return original(path)
    monkeypatch.setattr(Path,'is_dir',is_dir)
    monkeypatch.setattr('perfsage.vnext.importer.digest',lambda *args:pytest.fail('content hash'))
    monkeypatch.setattr('perfsage.vnext.importer.detect',lambda *args:pytest.fail('format reread'))
    config=load_configuration();config['source_contexts']=contexts
    run=create_run(paths,tmp_path/'workspace',backend='python',workers=8,analysis_config=config)
    sources=json.loads((run/'import.json').read_text(encoding='utf-8'))['sources']
    assert len(sources)==200 and all(row['status']=='discovered' for row in sources)
    assert len(queries)==200
    assert [row['path'] for row in sources]==list(map(str,paths))
    assert all(row['data_directory']==str(mount) for row in sources)


def test_directory_import_preserves_deepest_selected_root(tmp_path):
    from perfsage.vnext.engine import create_run
    root=tmp_path/'mount';nested=root/'case';nested.mkdir(parents=True)
    trace=nested/'capture.ftrace';trace.write_text(TRACE)
    run=create_run([root,nested],tmp_path/'workspace',backend='python',workers=1)
    sources=json.loads((run/'import.json').read_text(encoding='utf-8'))['sources']
    assert len(sources)==1 and sources[0]['data_directory']==str(nested)


def test_deferred_discovery_does_not_turn_invalid_file_into_analyzed_source(tmp_path,monkeypatch):
    from perfsage.vnext.engine import create_run,analyze_run
    good=tmp_path/'good.ftrace';good.write_text(TRACE)
    bad=tmp_path/'bad.sys';bad.write_bytes(b'not a HiTrace container')
    paths=[good.resolve(),bad.resolve()]
    config=load_configuration();config['workers']=1
    config['codrax']={'enabled':False};config['llm']={'enabled':False}
    config['source_contexts']={str(p):dict(file_identity=immutable_identity(p,['mount',1,'target'],fingerprint(p.stat()))) for p in paths}
    original_open=Path.open
    def forbidden(path,*args,**kwargs):
        if path in paths:pytest.fail('discovery opened Trace content')
        return original_open(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',forbidden)
    run=create_run(paths,tmp_path/'workspace',backend='python',workers=1,analysis_config=config)
    imported=json.loads((run/'import.json').read_text(encoding='utf-8'))
    assert [s['status'] for s in imported['sources']]==['discovered','discovered']
    monkeypatch.setattr(Path,'open',original_open)
    result=analyze_run(run,workers=1)
    assert [s['status'] for s in result['sources']]==['observed','unsupported']
    assert result['coverage']['analyzed']==1 and result['coverage']['unsupported']==1


def test_mixed_directory_skips_unrelated_files_before_path_checks(tmp_path,monkeypatch):
    from time import perf_counter
    from perfsage.workbench.inputs import _discover,_limits
    root=tmp_path/'mount';folder=root/'capture';folder.mkdir(parents=True)
    for index in range(4000):
        suffix=('.sys','.ftrace','.SYSTRACE')[index%3]
        (folder/('%05d'%index+suffix)).write_bytes(b'synthetic discovery input')
    for index in range(6001):(folder/('unrelated-%05d.txt'%index)).write_bytes(b'')
    store=Store(tmp_path/'service').initialize()
    configure(store,[dict(id='lab',label='lab',path=str(root))]);mount=public_roots(store)[0]
    original_stat=Path.stat;original_lstat=Path.lstat;original_open=Path.open
    def stat(path,*args,**kwargs):
        if path.name.startswith('unrelated-'):pytest.fail('unrelated file reached Path.stat')
        return original_stat(path,*args,**kwargs)
    def lstat(path,*args,**kwargs):
        if path.name.startswith('unrelated-'):pytest.fail('unrelated file reached Path.lstat')
        return original_lstat(path,*args,**kwargs)
    def opened(path,*args,**kwargs):
        if folder in path.parents:pytest.fail('discovery read file content')
        return original_open(path,*args,**kwargs)
    monkeypatch.setattr(Path,'stat',stat);monkeypatch.setattr(Path,'lstat',lstat)
    monkeypatch.setattr(Path,'open',opened)
    started=perf_counter()
    result=_discover(store,dict(project_id=mount['project_id']),dict(sources=[dict(root_id=mount['id'],relative_path='capture',kind='trace')]),lambda:False,_limits(None))
    elapsed=perf_counter()-started
    assert not result['errors'] and len(result['candidates'])==4000
    assert [row['name'] for row in result['candidates']]==sorted(row['name'] for row in result['candidates'])
    (tmp_path/'discovery-result.json').write_text(json.dumps(dict(trace_files=4000,unrelated_files=6001,elapsed_seconds=elapsed)),encoding='utf-8')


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
