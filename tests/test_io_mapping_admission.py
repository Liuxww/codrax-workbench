"""Directory maps belong to one run, independently of ordered model admission."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import pytest

from perfsage.vnext import io_converter


def test_directory_map_read_once_before_parallel_queries(tmp_path, monkeypatch):
    mapping = tmp_path / 'inode.json'
    mapping.write_text(json.dumps({'8:0': {'42': '/data/cache.db'}}), encoding='utf-8')
    source = dict(path=str(tmp_path / 'trace'), data_directory=str(tmp_path), io_map_file=str(mapping), io_map_prepared=True)
    reads = []
    original = type(mapping).read_text
    def read(path, *args, **kwargs):
        if path == mapping:
            reads.append(path)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(type(mapping), 'read_text', read)
    def forbidden(*args, **kwargs):
        raise AssertionError('prepared directory map invoked a converter')
    monkeypatch.setattr(io_converter, '_execute', forbidden)
    maps = io_converter.DirectoryMaps(tmp_path / 'run', [source] * 400,
        dict(semantic_version='prepared-directory-map/1'), cancelled=lambda: False)
    assert reads == [mapping]
    def lookup(index):
        records = [dict(conversion_id=str(index), data_directory=str(tmp_path),
                        raw_identity=dict(dev='8:0', ino='0x2a'))]
        return maps.resolve(dict(records=records))[str(index)]
    with ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(lookup, range(400)))
    assert all(row['status'] == 'mapped' and row['mapped']['path'] == '/data/cache.db' for row in results)
    assert reads == [mapping]


def io_outcome(tmp_path, enabled=False):
    from test_native_tool_boundary import unresolved
    outcome = unresolved(tmp_path)
    outcome['receipt']['configuration']['codrax']['enabled'] = enabled
    outcome['receipt']['configuration']['io_conversion'] = dict(enabled=True, mode='directory_map',
        semantic_version='prepared-directory-map/1')
    mapping = tmp_path / 'inode.json'
    mapping.write_text(json.dumps({'8:0': {'42': '/data/cache.db'}}), encoding='utf-8')
    for source in outcome['analysis']['sources']:
        source.update(data_directory=str(tmp_path), io_map_file=str(mapping), io_map_prepared=True)
    for finding in outcome['analysis']['findings']:
        finding.setdefault('kernel_wait_context', {})['io_requests'] = [
            dict(dev='8:0', ino=42, issuer_tid=10, timestamp_ns=1000000000)]
    return outcome


def test_io_only_finishes_without_index_zero_or_budget_journal(tmp_path, monkeypatch):
    from perfsage.vnext import native_tools
    outcome = io_outcome(tmp_path)
    config = dict(enabled=True, mode='directory_map', semantic_version='prepared-directory-map/1')
    maps = io_converter.DirectoryMaps(tmp_path / 'run', outcome['analysis']['sources'], config,
                                      cancelled=lambda: False)
    expected_plan = native_tools._native('plan', outcome, lambda: False, state={})['plan']
    expected = native_tools._native('apply', outcome, lambda: False, plan=expected_plan,
        replies=dict(plan_identity=expected_plan['plan_identity'], codrax=[],
                     io=list(maps.resolve(expected_plan['io']).values())))
    from perfsage.vnext.native_io_mapping import resolve
    original = deepcopy(outcome)
    plan, replies = resolve(outcome, maps, lambda: False)
    assert outcome == original
    assert plan == expected_plan
    actual = native_tools._native('apply', outcome, lambda: False, plan=plan,
        replies=dict(plan_identity=plan['plan_identity'], codrax=[], io=replies))
    assert actual == expected
    assert not (tmp_path / 'run' / 'native-tool-admission.json').exists()


@pytest.mark.parametrize('mixed',[False,True])
@pytest.mark.parametrize('mode',[None,'batch_requests','directory_map'])
def test_missing_prepared_inode_keeps_native_io_root_and_identity(tmp_path,monkeypatch,mixed,mode):
    from test_native_io_identity_scope import run_trace,TRACE,tools
    from perfsage.vnext.native_io_mapping import resolve
    outcome=run_trace(tmp_path,TRACE)
    sources=outcome['analysis']['sources']
    for source in sources:source.update(data_directory=str(tmp_path),io_map_files=[],prepared_source_id=source['source_id'])
    if mixed:
        mapping=tmp_path/'other.json';mapping.write_text('{"511:0":{"42":"/other/file"}}')
        sources=sources+[dict(source_id='other',path=str(tmp_path/'other.ftrace'),
            data_directory=str(tmp_path/'other'),io_map_file=str(mapping),io_map_prepared=True)]
    original=deepcopy(outcome['analysis']['findings'])
    previous=dict(enabled=True,mode=mode,semantic_version='legacy') if mode else None
    config=io_converter.prepared_directory_config(previous,sources,enable=True)
    assert config['enabled'] and config['mode']=='directory_map'
    monkeypatch.setattr(io_converter,'_execute',lambda *a,**k:pytest.fail('missing inode invoked converter'))
    maps=io_converter.DirectoryMaps(tmp_path/'run',sources,config,cancelled=lambda:False)
    plan,replies=resolve(outcome,maps,lambda:False)
    assert replies and all(row['status']=='unresolved' for row in replies)
    updated=tools('apply',outcome,plan=plan,replies=dict(plan_identity=plan['plan_identity'],codrax=[],io=replies))
    for before,after in zip(original,updated['analysis']['findings']):
        assert after['primary_conclusion']==before['primary_conclusion']
        assert after['states_ns']==before['states_ns']
        assert after['states_ns']['io']==60_000_000
        request=after['kernel_wait_context']['io_requests'][0]
        assert request['dev']=='511:0' and request['ino_text']=='0x2a'
        assert '/other/file' not in json.dumps(after)
    assert updated['analysis']['status']==outcome['analysis']['status']
    assert maps.errors=={}


def test_empty_inode_inventory_does_not_enable_explicitly_disabled_low_level_conversion():
    disabled=dict(enabled=False)
    source=dict(io_map_files=[],prepared_source_id='prepared')
    assert io_converter.prepared_directory_config(disabled,[source]) is disabled
    legacy=dict(enabled=True,mode='batch_requests')
    assert io_converter.prepared_directory_config(legacy,[dict(io_map_files=[])]) is legacy


@pytest.mark.parametrize('payload,expected', [({'8:0': {'1': '/other'}}, 'unresolved'),
                                             ({'8:0': {'42': ''}}, 'failed')])
def test_missing_and_invalid_mapping_keep_visible_quality_gap(tmp_path, payload, expected):
    path=tmp_path/'map.json';path.write_text(json.dumps(payload),encoding='utf8')
    source=dict(path='trace',data_directory=str(tmp_path),io_map_file=str(path),io_map_prepared=True)
    config=dict(semantic_version='prepared-directory-map/1')
    maps=io_converter.DirectoryMaps(tmp_path,[source],config,cancelled=lambda:False)
    request=dict(records=[dict(conversion_id='id',data_directory=str(tmp_path),raw_identity=dict(dev='8:0',ino=42))])
    expected_reply,_=io_converter._directory_map_records(tmp_path,request | dict(records=[dict(request['records'][0],**source)]),config)
    actual=maps.resolve(request)
    assert actual==expected_reply and actual['id']['status']==expected


def test_shared_map_cancel_and_run_lifetime(tmp_path):
    from perfsage import native_unit
    path=tmp_path/'map.json';path.write_text('{"8:0":{"42":"first"}}',encoding='utf8')
    source=dict(path='trace',data_directory=str(tmp_path),io_map_file=str(path),io_map_prepared=True)
    cancelled=[False];config=dict(semantic_version='prepared-directory-map/1')
    maps=io_converter.DirectoryMaps(tmp_path,[source],config,cancelled=lambda:cancelled[0])
    query=dict(records=[dict(conversion_id='id',data_directory=str(tmp_path),raw_identity=dict(dev='8:0',ino=42))])
    path.write_text('{"8:0":{"42":"second"}}',encoding='utf8')
    assert maps.resolve(query)['id']['mapped']['path']=='first'
    assert io_converter.DirectoryMaps(tmp_path,[source],config,cancelled=lambda:False).resolve(query)['id']['mapped']['path']=='second'
    cancelled[0]=True
    with pytest.raises(native_unit.NativeUnitCancelled):maps.resolve(query)
    with pytest.raises(native_unit.NativeUnitCancelled):
        io_converter.DirectoryMaps(tmp_path,[source],config,cancelled=lambda:True)


def test_mixed_model_keeps_original_preanalysis_and_budget(tmp_path,monkeypatch):
    from perfsage.vnext import native_tools,codrax_runner
    from perfsage.vnext.native_io_mapping import resolve
    outcome=io_outcome(tmp_path,enabled=True)
    maps=io_converter.DirectoryMaps(tmp_path,outcome['analysis']['sources'],
        outcome['receipt']['configuration']['io_conversion'],cancelled=lambda:False)
    plan,replies=resolve(outcome,maps,lambda:False)
    original=deepcopy(outcome)
    expected=native_tools._native('plan',outcome,lambda:False,state={})
    def execute(endpoint,folder,request,timeout,cancelled):
        assert request['preanalysis']==expected['plan']['codrax'][0]['request']['preanalysis']
        return dict(result=dict(status='unknown',conclusions=[]))
    monkeypatch.setattr(codrax_runner,'_execute',execute)
    session=native_tools.ToolSession(tmp_path/'run',codrax=dict(enabled=True,executables=[{}],timeout_seconds=1),
        io_conversion=outcome['receipt']['configuration']['io_conversion'],cancelled=lambda:False)
    actual=session.run(0,outcome,[],io_replies=replies)
    assert outcome==original
    expected_replies=dict(plan_identity=expected['plan']['plan_identity'],io=replies,codrax=[dict(
        observation_id=expected['plan']['codrax'][0]['id'],status='succeeded',
        result=dict(status='unknown',conclusions=[]))])
    assert actual==native_tools._native('apply',outcome,lambda:False,plan=expected['plan'],replies=expected_replies)
    assert session.state==expected['state']


def test_mapping_capability_rejects_old_runtime(monkeypatch):
    from perfsage import native_unit
    monkeypatch.setattr(native_unit,'available_library',lambda:object())
    with pytest.raises(native_unit.NativeUnitUnavailable,match='独立 IO 映射'):
        native_unit.require_io_mapping()


@pytest.mark.parametrize('mode',['directory_map','batch_requests',None])
def test_production_batch_defers_paths_without_blocking_later_unit(tmp_path,monkeypatch,mode):
    from contextlib import nullcontext
    from threading import Event
    from perfsage import native_unit
    from perfsage.vnext import native_execution as execution
    from test_native_execution_n01 import _job
    base=io_outcome(tmp_path)
    if mode is None:base['receipt']['configuration']['io_conversion'].pop('mode')
    else:base['receipt']['configuration']['io_conversion']['mode']=mode
    jobs=[]
    for index in range(2):
        job=_job();job['request']['unit_identity']='unit-'+str(index)
        job['request']['manifest']['sources']=deepcopy(base['analysis']['sources'])
        job['request']['manifest']['config']=deepcopy(base['receipt']['configuration'])
        job['request']['manifest']['run_id']=base['receipt']['run_id']
        job['batch']['sources']=job['request']['manifest']['sources']
        jobs.append(job)
    later=Event()
    def execute(request,**kwargs):
        unit=request['unit_identity']
        if unit=='unit-0':
            assert later.wait(5), 'IO-only completion was waiting for native unit zero'
        outcome=deepcopy(base)
        outcome['unit_identity']=outcome['receipt']['unit_identity']=unit
        outcome['attempt']=request['attempt']
        outcome['receipt']['analysis_unit_identity']=unit
        return outcome
    monkeypatch.setattr(native_unit,'execute',execute)
    monkeypatch.setattr(execution,'prepare_sources',lambda *args,**kwargs:([],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *args:None)
    monkeypatch.setattr(execution,'_source_snapshot_error',lambda source:None)
    monkeypatch.setattr(io_converter,'DirectoryMaps',lambda *a,**k:pytest.fail('eager inode load'))
    save=execution._save_outcome
    def save_outcome(*args,**kwargs):
        try:return save(*args,**kwargs)
        except BaseException:
            later.set()  # Always release the slow fixture before surfacing a writer failure.
            raise
    monkeypatch.setattr(execution,'_save_outcome',save_outcome)
    callbacks=[]
    def completed(job,outcome):
        callbacks.append(job['request']['unit_identity'])
        if job['request']['unit_identity']=='unit-1':
            assert 'conversion' not in outcome['analysis']['findings'][0]['kernel_wait_context']['io_requests'][0]
            later.set()
    config=dict(budgets=dict(max_trace_bytes=1024),io_conversion=base['receipt']['configuration']['io_conversion'])
    refs=execution._execute_jobs(tmp_path/'run',jobs,config,2,nullcontext,lambda:False,
        resume=False,on_unit=completed)
    assert callbacks==['unit-1','unit-0']
    assert [row['unit_identity'] for row in refs]==['unit-0','unit-1']
    assert not (tmp_path/'run'/'native-tool-admission.json').exists()


def test_prepared_maps_override_enabled_legacy_mode_without_enabling_disabled_direct_io():
    sources=[dict(io_map_prepared=True)]
    legacy=dict(enabled=True,mode='batch_requests',semantic_version='legacy',executable='old-tool')
    result=io_converter.prepared_directory_config(legacy,sources)
    assert result['enabled'] and result['mode']=='directory_map'
    assert legacy['mode']=='batch_requests'
    disabled=dict(enabled=False,mode='batch_requests')
    assert io_converter.prepared_directory_config(disabled,sources) is disabled
    assert io_converter.prepared_directory_config(disabled,sources,enable=True)['mode']=='directory_map'
    assert io_converter.prepared_directory_config(legacy,[{}]) is legacy
    ready=dict(enabled=True,mode='directory_map',semantic_version='custom-prepared')
    assert io_converter.prepared_directory_config(ready,sources,enable=True) is ready


def test_owned_io_mapping_and_streamed_checkpoint_match_legacy(tmp_path):
    import hashlib
    from contextlib import nullcontext
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.native_tools import _native
    from perfsage.vnext.native_io_mapping import resolve
    from perfsage.vnext.native_checkpoints import _save_native_checkpoint,_load_outcome,durable_outcome
    def line(t,event,body,tid=10):
        return 'com.demo.app-%d ( 10) [000] .... %s: %s: %s\n'%(tid,t,event,body)
    text=(line('0.999000','sched_switch','prev_pid=20 prev_state=R ==> next_pid=10',20)+
        line('1.000000','tracing_mark_write','B|10|Choreographer#doFrame 42')+
        line('1.001000','sched_switch','prev_pid=10 prev_state=D ==> next_pid=20')+
        line('1.001100','sched_blocked_reason','pid=10 io_wait=1 caller=io_schedule_timeout',20)+
        line('1.002000','mm_filemap_add_to_page_cache','dev 8:0 ino 42 page=abc pfn=1 ofs=0')+
        line('1.021000','sched_wakeup','pid=10 success=1',20)+
        line('1.022000','sched_switch','prev_pid=20 prev_state=R ==> next_pid=10',20)+
        line('1.030000','tracing_mark_write','E|10')+
        line('1.031000','sched_switch','prev_pid=10 prev_state=R ==> next_pid=20'))
    trace=tmp_path/'io.ftrace';trace.write_text(text,encoding='utf8')
    path=tmp_path/'map.json';path.write_text('{"8:0":{"42":"/data/cache.db"}}',encoding='utf8')
    config=load_configuration();config['jank_detection']['mode']='frame_duration'
    config['jank_detection']['frame_duration_ms']=16
    config['codrax']['enabled']=False;config['trace_streamer']={'enabled':False}
    config['io_conversion'].update(enabled=True,mode='directory_map',semantic_version='prepared-directory-map/1')
    source=dict(source_id='s',path=str(trace),format='text_ftrace',side='target',status='observed',
        sha256=hashlib.sha256(trace.read_bytes()).hexdigest(),data_directory=str(tmp_path),
        io_map_file=str(path),io_map_prepared=True)
    manifest=dict(run_id='test',config=config,sources=[source],metrics=[],local_scopes=[])
    request=_request(manifest,'unit','fp',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    original=native_unit.execute(request)
    legacy=_native('plan',original,lambda:False,state={})['plan']
    assert legacy['io']['records']
    maps=io_converter.DirectoryMaps(tmp_path,[source],config['io_conversion'],cancelled=lambda:False)
    expected=_native('apply',original,lambda:False,plan=legacy,replies=dict(
        plan_identity=legacy['plan_identity'],codrax=[],io=list(maps.resolve(legacy['io']).values())))
    with native_unit.execute_owned(request) as owned:
        plan,replies=resolve(owned,maps,lambda:False)
        assert plan==legacy
        _native('apply',owned,lambda:False,plan=plan,replies=dict(plan_identity=plan['plan_identity'],codrax=[],io=replies))
        ref,_=_save_native_checkpoint(tmp_path/'saved',request,nullcontext,lambda:False,producer=owned.write_checkpoint)
        assert _load_outcome(ref)==durable_outcome(expected)
