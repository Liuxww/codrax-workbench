"""Deferred input enrichment must scale with requested identities."""
import json

import pytest

from test_workbench_inputs import environment


def test_inode_scan_throttles_database_cancellation_checks(tmp_path,monkeypatch):
    from contextlib import closing
    import sqlite3
    from perfsage.vnext import inode_paths
    path=tmp_path/'large-map.json'
    path.write_text(json.dumps({'8:1':{str(i):'/data/%s'%i for i in range(20000)}}))
    database=tmp_path/'catalog.sqlite'
    with closing(sqlite3.connect(database)) as db,db:
        db.execute('CREATE TABLE cancellation (requested INTEGER)')
        db.execute('INSERT INTO cancellation VALUES (0)')
    checks=[]
    def cancelled():
        checks.append(1)
        with closing(sqlite3.connect(database)) as db:
            return bool(db.execute('SELECT requested FROM cancellation').fetchone()[0])
    # Freeze elapsed time so this tests the event-count boundary alone.
    monkeypatch.setattr(inode_paths,'perf_counter',lambda:0.)
    assert list(inode_paths._entries(path,{('8:1','42')},cancelled))==[(('8:1','42'),'/data/42')]
    assert 2<=len(checks)<=7  # 40005 events, plus entry/exit checks.


@pytest.mark.parametrize('at_end',[False,True])
def test_inode_scan_cancels_on_elapsed_time_and_at_eof(tmp_path,monkeypatch,at_end):
    import ijson
    from perfsage.native_unit import NativeUnitCancelled
    from perfsage.vnext import inode_paths
    path=tmp_path/'map.json';path.write_text('{}')
    now=[0.];requested=[False];checks=[]
    def events(stream):
        yield 'start_map',None
        requested[0]=True
        now[0]=0.1 if at_end else 0.5
        yield 'end_map',None
        if not at_end:pytest.fail('time-bound cancellation was deferred until EOF')
    def cancelled():
        checks.append(now[0])
        return requested[0]
    monkeypatch.setattr(ijson,'basic_parse',events)
    monkeypatch.setattr(inode_paths,'perf_counter',lambda:now[0])
    with pytest.raises(NativeUnitCancelled):
        list(inode_paths._entries(path,set(),cancelled))
    assert checks==[0.,now[0]]


def test_inode_scan_cancels_inside_large_selected_value(tmp_path,monkeypatch):
    from perfsage.native_unit import NativeUnitCancelled
    from perfsage.vnext import inode_paths
    path=tmp_path/'nested.json'
    path.write_text(json.dumps({'8:1':{'42':{'path':'/data/42','extra':list(range(20000))}}}))
    checks=[]
    def cancelled():
        checks.append(1)
        return len(checks)==2
    monkeypatch.setattr(inode_paths,'perf_counter',lambda:0.)
    with pytest.raises(NativeUnitCancelled):
        list(inode_paths._entries(path,{('8:1','42')},cancelled))
    assert len(checks)==2


def test_four_capture_maps_remain_isolated_and_filter_paths(tmp_path):
    from perfsage.vnext.inode_paths import InodePaths
    sources=[]
    for i in range(4):
        path=tmp_path/('%s.json'%i)
        path.write_text(json.dumps({'8:1':{'42':'/data/%s'%i,'43':'/mnt/private',
            '44':'/mntfoo/keep'},'0:0':{'42':'/invalid'}}))
        sources.append(dict(source_id=str(i),io_map_files=[str(path)],io_map_deferred=True))
    paths=InodePaths(sources,lambda:False)
    requests=[dict(source_id=str(i),raw_identity=dict(dev=dev,ino=ino))
              for i in range(4) for dev,ino in [('8:1','0x2a'),('8:1','43'),('8:1','44'),('0:0','42')]]
    paths.collect(requests)
    paths.load()
    for i in range(4):
        assert paths.lookup(str(i),'8:1','42')=='/data/%s'%i
        assert paths.lookup(str(i),'8:1','43') is None
        assert paths.lookup(str(i),'8:1','44')=='/mntfoo/keep'
        assert paths.lookup(str(i),'0:0','42') is None
    assert paths.summary['files_scanned']==4
    assert paths.summary['matched']==8


def test_shared_file_scanned_once_without_read_text_or_full_device_dict(tmp_path,monkeypatch):
    from pathlib import Path
    from perfsage.vnext.inode_paths import InodePaths
    path=tmp_path/'map.json'
    path.write_text(json.dumps({'8:1':{str(i):'/data/%s'%i for i in range(20000)}}))
    monkeypatch.setattr(Path,'read_text',lambda *a,**k:pytest.fail('whole file read'))
    paths=InodePaths([dict(source_id=str(i),io_map_files=[str(path)]) for i in range(4)],lambda:False)
    paths.collect([dict(source_id=str(i),raw_identity=dict(dev='8:1',ino=42)) for i in range(4)])
    paths.load()
    assert paths.summary['files_scanned']==1
    assert paths.summary['matched']==1
    assert paths.lookup('3','8:1','42')=='/data/42'


def test_preparation_registers_inode_without_converter(environment,monkeypatch):
    from test_prepared_metadata import install_tools,shared
    from perfsage.workbench.inputs import prepare_dataset
    from perfsage.vnext import io_converter
    store,root=environment
    tools=install_tools(store,root.parent/'tools')
    dataset=shared(store,root)
    monkeypatch.setattr(io_converter,'_execute',lambda *a,**k:pytest.fail('inode converter invoked'))
    manifest=prepare_dataset(store,dataset)
    trace=next(row for row in manifest['entries'] if row['kind']=='trace')
    assert trace['prepared_context']['io_map_deferred']
    assert not trace['prepared_context'].get('io_map_prepared')
    assert not (tools/'io_file_map.calls').exists()


@pytest.mark.parametrize('envelope',[False,True])
def test_nested_entries_large_integer_and_conflict(tmp_path,envelope):
    from perfsage.vnext.inode_paths import InodePaths
    path=tmp_path/'map.json'
    payload={'8:1':{'18446744073709551615':dict(path='/data/large',extra=[1,2]),'42':'/data/ok'}}
    if envelope:payload=dict(schema='perfsage-io-map-result/1',files=payload)
    path.write_text(json.dumps(payload))
    paths=InodePaths([dict(source_id='s',io_map_files=[str(path)])],lambda:False)
    paths.collect([dict(source_id='s',raw_identity=dict(dev='8:1',ino='18446744073709551615'))])
    paths.load()
    assert paths.lookup('s','8:1','18446744073709551615')=='/data/large'
    assert paths.summary['matched']==1


def test_corrupt_input_discards_partial_matches_and_cancel_propagates(tmp_path):
    from perfsage.vnext.inode_paths import InodePaths
    from perfsage.native_unit import NativeUnitCancelled
    path=tmp_path/'map.json';path.write_text('{"8:1":{"42":"/data/ok"},')
    cancelled=[False]
    paths=InodePaths([dict(source_id='s',io_map_files=[str(path)])],lambda:cancelled[0])
    paths.collect([dict(source_id='s',raw_identity=dict(dev='8:1',ino=42))])
    paths.load()
    assert paths.errors and paths.lookup('s','8:1',42) is None
    cancelled[0]=True
    with pytest.raises(NativeUnitCancelled):paths.load()


def test_baseline_uses_its_source_and_missing_inventory_does_not_scan(tmp_path):
    from perfsage.vnext.inode_paths import InodePaths
    sources=[]
    for side in ('target','baseline'):
        path=tmp_path/(side+'.json')
        path.write_text(json.dumps({'8:1':{'42':'/data/'+side}}),encoding='utf-8-sig')
        sources.append(dict(source_id=side,io_map_files=[str(path)]))
    paths=InodePaths(sources,lambda:False)
    raw=dict(io_detail=dict(file='dev 8:1 ino 42',dev='8:1',ino_text='42',count=2))
    row=dict(source_id='target',frame_card=dict(target=dict(analysis_results=[raw]),
        baseline=dict(source_id='baseline',analysis_results=[raw])))
    before=json.dumps(row)
    paths.collect_row(row);paths.load()
    projected=paths.project(row)
    assert json.dumps(row)==before
    for side in ('target','baseline'):
        detail=projected['frame_card'][side]['analysis_results'][0]['io_detail']
        assert detail['file']=='/data/'+side and detail['count']==2
    empty=InodePaths([dict(source_id='unused',io_map_files=['missing'])],lambda:False)
    empty.load()
    assert empty.summary['files_scanned']==0 and not empty.errors


def test_native_batch_checkpoint_resume_and_final_publication(tmp_path,monkeypatch):
    from contextlib import nullcontext
    import hashlib
    from perfsage import native_unit
    from perfsage.vnext import native_execution,io_converter,frame_card_records,inode_paths
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.frame_card_report import compose
    from test_native_io_identity_scope import TRACE
    trace=tmp_path/'actual.ftrace'
    text=TRACE.replace('Choreographer#doFrame 42','IOFrame')
    trace.write_text('\n'.join(sorted(text.splitlines(),key=lambda r:r.split(' .... ')[1].split(': ')[0]))+'\n')
    mapping=tmp_path/'inode.json'
    mapping.write_text(json.dumps({'511:0':{'42':'/data/native-hit','43':'/data/key-evidence',
        '44':'/data/chain','45':'/data/chart-only','46':'/data/unselected'}}))
    config=load_configuration()
    config.update(jank_detection=dict(mode='external'),trace_streamer=dict(enabled=False),
                  llm=dict(enabled=False),codrax=dict(enabled=False),io_conversion=dict(enabled=True))
    source=dict(source_id='s',path=str(trace),format='text_ftrace',
        sha256=hashlib.sha256(trace.read_bytes()).hexdigest(),side='target',status='observed',
        io_map_files=[str(mapping)],io_map_deferred=True,data_directory=str(tmp_path))
    metric=dict(source_id='s',metric_id='io-scope',record_id='io-record',side='target',metric_kind='jank',
        metric_definition_id='external',definition_revision='1',count=1,scope={},
        locations=[dict(trace_id='actual.ftrace',unit='ns',start=1001000000,end=1121000000,thread_id=10)])
    manifest=dict(run_id='test',config=config,sources=[source],metrics=[metric],local_scopes=[])
    request=native_execution._request(manifest,'unit','fp',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True)
    job=dict(batch=dict(sources=[source]),request=request)
    monkeypatch.setattr(io_converter,'DirectoryMaps',lambda *a,**k:pytest.fail('eager full map load'))
    prepare=frame_card_records.prepare
    def with_saved_display_evidence(outcome,manifest):
        saved=prepare(outcome,manifest)
        for row in saved['analysis']['findings']:
            card=row.get('frame_card')
            if not card:continue
            card['key_evidence']=[dict(rank=1,io_file=[dict(path='dev 511:0 ino 43',count=2,
                impact_duration_ms=3),dict(path='dev 511:0 ino 99',count=1)])]
            cause=card['target']['analysis_results'][0]
            cause['evidence']='IO file: dev 511:0 ino 42'
            cause['io_detail']=dict(file='dev 511:0 ino 42',count=1,
                impact_duration_ns=2000000,intervals=[dict(start_ns=0,end_ns=2000000)])
            cause['io_objects']=[dict(file='dev 511:0 ino 42',count=1,impact_duration_ns=2000000)]
            cause['merged_explanations']=[dict(blocking_chain=[dict(thread_id=20,thread_name='worker',
                result=dict(primary_conclusion=dict(status='supported',
                    io_detail=dict(file='dev 511:0 ino 0x2c',count=4,impact_duration_ns=5000000)),
                    hypotheses=[dict(status='supported',io_detail=dict(file='dev 511:0 ino 46'))]))])]
            card['trace_evidence']['target'].setdefault('evidence_events',[]).append(
                dict(id='saved-annotation',label='dev 511:0 ino 45 waiting'))
        return saved
    monkeypatch.setattr(frame_card_records,'prepare',with_saved_display_evidence)
    refs=native_execution._execute_jobs(tmp_path,[job],config,1,nullcontext,lambda:False,resume=False)
    # Recovery must reuse persisted identities. Publication still runs native grouping.
    with monkeypatch.context() as recovery:
        recovery.setattr(native_unit,'execute',lambda *a,**k:pytest.fail('native rerun'))
        restored=native_execution._execute_jobs(tmp_path,[job],config,1,nullcontext,lambda:False,resume=True)
    assert refs==restored
    scans=[];entries=inode_paths._entries
    def scan(path,wanted,cancelled,**kwargs):
        scans.append((path,set(wanted)))
        yield from entries(path,wanted,cancelled,**kwargs)
    monkeypatch.setattr(inode_paths,'_entries',scan)
    result=compose(manifest,refs,'fp',request['implementation'],cancelled=lambda:False)
    try:
        rows=list(result['findings'])
        assert any(row.get('io_path_requests') for row in rows)
        assert '/data/native-hit' in json.dumps(rows,ensure_ascii=False)
        assert len(scans)==1 and str(scans[0][0])==str(mapping)
        assert {('511:0',ino) for ino in ('42','43','44','45','99')} <= scans[0][1]
        assert ('511:0','46') not in scans[0][1]
        from perfsage.vnext.result_store import write_result,ResultReader
        from perfsage.vnext.frame_card_report import render_chunks
        from perfsage.vnext.external_report import _frame_summary
        card=next(row['frame_card'] for row in rows if row.get('frame_card'))
        assert card['key_evidence'][0]['io_file']==[
            dict(path='/data/key-evidence',count=2,impact_duration_ms=3),dict(path='dev 511:0 ino 99',count=1)]
        head=_frame_summary(card)['target']['analysis_results'][0]
        assert head['io_detail']['file']=='/data/native-hit'
        assert head['io_objects'][0]['file']=='/data/native-hit'
        assert 'intervals' not in head['io_detail']
        chain=card['target']['analysis_results'][0]['merged_explanations'][0]
        worker=chain['blocking_chain'][0]['result']
        assert worker['primary_conclusion']['io_detail']['file']=='/data/chain'
        assert worker['hypotheses'][0]['io_detail']['file']=='dev 511:0 ino 46'
        assert chain['io_objects']==[dict(file='/data/chain',count=4,impact_duration_ns=5000000,
                                        thread_id=20,thread_name='worker')]
        write_result(tmp_path/'analysis.json',result)
        mapping.unlink()
        reader=ResultReader(tmp_path/'analysis.json')
        assert '/data/native-hit' in json.dumps(list(reader.iter_findings()),ensure_ascii=False)
        html=''.join(render_chunks(tmp_path/'analysis.json'))
        assert all(path in html for path in ('/data/key-evidence','/data/chain','/data/chart-only'))
        assert any('/data/native-hit' in row['evidence_summary'] for row in result['overview']['issue_list'])
        assert len(scans)==1
    finally:result['findings'].close()
