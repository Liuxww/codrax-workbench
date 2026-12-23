"""One native query, memory-only results and reuse of validated operation summaries."""
import hashlib
import json
from pathlib import Path

import pytest
from perfsage import native_unit
from perfsage.vnext.summary_scan import SummaryFrameScans
from perfsage.vnext import summary_agent as agent
from perfsage.vnext.summary_evidence import SummaryEvidence
from test_summary_investigation import facts,answer


def source(path):
    return dict(source_id='s',path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        format='text_ftrace',side='target',status='observed',platform='aosp')


@pytest.mark.parametrize('incomplete_tid',[None,100,200])
def test_native_scan_reuses_detector_and_writes_no_files(tmp_path,incomplete_tid):
    from test_native_parallel_1_sources_scopes import _config
    lines=['com.example.app-100 (100) [000] .... 0.900000000: print: B|100|setup',
        'com.example.app-100 (100) [000] .... 0.901000000: print: E']
    for i,duration in enumerate((.01,.05,.05,.01,.05)):
        start=1+i*.15
        lines.extend([f'com.example.app-100 (100) [000] .... {start:.9f}: print: B|100|Choreographer#doFrame {i+1}',
            f'com.example.app-100 (100) [000] .... {start+duration:.9f}: print: E'])
    lines.extend(['com.example.app-100 (100) [000] .... 1.800000000: print: B|100|DispatchTouchEvent type:1',
                  'com.example.app-100 (100) [000] .... 1.810000000: print: E'])
    if incomplete_tid:
        # Closed marker with missing frame identity is retained by the catalogue.
        lines.extend([f'com.other.app-{incomplete_tid} ({incomplete_tid}) [000] .... 1.900000000: print: B|{incomplete_tid}|Choreographer#doFrame',
            f'com.other.app-{incomplete_tid} ({incomplete_tid}) [000] .... 1.910000000: print: E'])
    path=tmp_path/'frames.ftrace';path.write_text('\n'.join(lines)+'\n','utf-8')
    config=_config();config['frame_platform']='guest'
    before=set(tmp_path.rglob('*'))
    result=native_unit.execute(dict(schema='native-summary-frame-scan-request/1',source=dict(source(path),
        cache_directory=str(tmp_path/'forbidden-cache')),configuration=config,
        thread_id=100,start_ns=1000000000,end_ns=2000000000))
    assert [row['detection_state'] for row in result['frames']]==[0,1,1,0,1]
    assert result['counts']==dict(normal=2,jank=3,unknown=0,longest_observed_jank_run=2)
    assert result['distribution']['observed_frame_count']==5
    samples=result['distribution']['jank_samples']
    assert [row['frame_id'] for row in samples]==[2,3,5]
    assert [row['normal_records_since_previous_jank'] for row in samples]==[None,0,1]
    assert result['selected_thread_coverage']==dict(thread_id=100,catalogue_scan_complete=True,
        incomplete_frame_markers=incomplete_tid==100)
    assert not result['truncated'] and set(tmp_path.rglob('*'))==before
    if incomplete_tid is None:
        registered = dict(config, source_contexts={str(path): {'test_case_name': 'case'}},
                          prepared_local_tools={'source_kind': 'version', 'scopes': []})
        repeated = native_unit.execute(dict(schema='native-summary-frame-scan-request/1', source=dict(source(path),
            cache_directory=str(tmp_path/'forbidden-cache')), configuration=registered,
            thread_id=100, start_ns=1000000000, end_ns=2000000000))
        assert repeated == result
        assert registered['source_contexts'] and registered['prepared_local_tools']
    assert all(a['start_ns']<b['start_ns'] for a,b in zip(result['frames'],result['frames'][1:]))
    from perfsage.vnext.summary_scan import scan_operation_clip
    compact=scan_operation_clip(dict(path=str(path),thread_id=100,start_ns=1_000_000_000,end_ns=40_000_000_000),
        source(path),config,lambda:False)
    assert compact['frames']==[] and compact['counts']==result['counts']
    assert compact['distribution']==result['distribution'] and set(tmp_path.rglob('*'))==before
    touch,=compact['operation_events']
    assert touch['kind']=='touch' and touch['first_ns']==touch['last_ns']==1_800_000_000


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_native_operation_timing_buckets_use_complete_normal_frames(tmp_path,platform):
    from test_native_parallel_1_sources_scopes import _config
    from perfsage.vnext.summary_scan import scan_operation_clip
    rows=[]
    for i,duration in enumerate((.005,.006,.007,.05,.01,.01)):
        start=1+i*.10
        name=(f'H:OnVsyncEvent now:{round(start*1e9)} vsyncId:{i+1}' if platform=='harmony'
            else f'Choreographer#doFrame {i+1}')
        rows+= [f'com.example.app-100 (100) [000] .... {start:.9f}: print: B|100|{name}',
                f'com.example.app-100 (100) [000] .... {start+duration:.9f}: print: E']
    path=tmp_path/'timing.ftrace'
    path.write_text('\n'.join(rows)+'\n','utf-8')
    clip=dict(path=str(path),thread_id=100,start_ns=1_000_000_000,end_ns=2_000_000_000,
        timing_segment=dict(start_ns=1_000_000_000,end_ns=1_800_000_000,bins=2))
    config=_config()
    config['frame_platform']=platform
    measured=scan_operation_clip(clip,dict(source(path),platform=platform),config,lambda:False)
    assert measured['timing_buckets']==[
        dict(start_ns=1_000_000_000,end_ns=1_400_000_000,count=3,median_ns=6_000_000,p90_ns=6_000_000),None]
    assert measured['frames']==[] and measured['counts']['jank']==1

    # An odd number of microseconds cannot be split into two equal buckets.
    clip['timing_segment']['end_ns']=1_800_001_000
    measured=scan_operation_clip(clip,dict(source(path),platform=platform),config,lambda:False)
    assert measured['timing_buckets'][0]['end_ns']==1_400_000_000


@pytest.mark.parametrize('has_format',[True,False])
def test_scan_cache_is_turn_local_and_shared_without_files(tmp_path,monkeypatch,has_format):
    path=tmp_path/'trace.ftrace';path.write_bytes(b'trace')
    calls=[]
    def execute(request,**kwargs):calls.append(request);return dict(frames=[],counts={})
    monkeypatch.setattr(native_unit,'execute',execute)
    frozen=source(path)
    if not has_format:frozen.pop('format')
    scans=SummaryFrameScans([frozen],{})
    frame=dict(source_id='s',thread_id=100,scope=dict(operation_start_us=1000,operation_end_us=2000))
    before=set(tmp_path.rglob('*'))
    assert scans.scan(frame,lambda:False)==scans.scan(dict(frame,observation_id='other'),lambda:False)
    assert len(calls)==1 and set(tmp_path.rglob('*'))==before
    def cancelled():raise native_unit.NativeUnitCancelled('stop')
    with pytest.raises(native_unit.NativeUnitCancelled):scans.scan(frame,cancelled)
    path.write_bytes(b'changed')
    assert scans.scan(frame,lambda:False)==dict(frames=[],counts={})
    assert len(calls)==1
    scans.close();assert not scans.cache


def test_scan_reuses_immutable_source_identity(tmp_path,monkeypatch):
    from perfsage.source_identity import immutable_identity,fingerprint
    path=tmp_path/'trace.ftrace';path.write_bytes(b'trace')
    frozen=source(path);identity=immutable_identity(path,'test',fingerprint(path.stat()))
    frozen.update(file_identity=identity,sha256=identity['key'])
    monkeypatch.setattr(native_unit,'execute',lambda *args,**kwargs:dict(frames=[],counts={}))
    scans=SummaryFrameScans([frozen],{})
    frame=dict(source_id='s',thread_id=100,scope=dict(operation_start_us=1000,operation_end_us=2000))
    assert scans.scan(frame,lambda:False)==dict(frames=[],counts={})


def test_summary_allows_only_two_scan_windows_and_reuses_failures(tmp_path):
    rows,packet=facts(tmp_path)
    class Scans:
        def __init__(self):self.calls=[]
        def scan(self,frame,check,offset,duration):
            self.calls.append((offset,duration))
            if offset==10:raise ValueError('unavailable input')
            return dict(frames=[],counts={})
    scans=Scans();evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False,scans=scans)
    try:
        evidence.read('f0')
        assert evidence.scan_frames('f0',0,10)['frames']==[]
        assert evidence.scan_frames('f0',10,10)['status']=='unavailable'
        assert evidence.scan_frames('f0',10,10)['status']=='unavailable'
        assert evidence.scan_frames('f0',20,10)['status']=='budget_exhausted'
        assert scans.calls==[(0,10),(10,10)]
    finally:evidence.close()


def model(monkeypatch,messages,observed=None):
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.outputs import ChatGeneration,ChatResult
    import langchain_openai
    class Model(BaseChatModel):
        @property
        def _llm_type(self):return 'summary-scan-test'
        def bind_tools(self,*args,**kwargs):return self
        def _generate(self,*args,**kwargs):
            if observed is not None:observed.append(str(args[0][-1].content))
            return ChatResult(generations=[ChatGeneration(message=messages.pop(0))])
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:Model())
    return dict(endpoints=[dict(id='fixture',url='https://model.invalid/v1/chat/completions',model='fixture',api_key='private')])


def test_version_reuses_operation_summary_without_requerying_frames(tmp_path,monkeypatch):
    from langchain_core.messages import AIMessage
    rows,packet=facts(tmp_path);valid=answer(rows)
    packet.update(analysis_task='version_investigation_summary',has_baseline=False,
        operation_summaries=[dict(operation_id='op',status='succeeded',synthesis=valid)])
    settings=model(monkeypatch,[AIMessage(content='',tool_calls=[dict(name='read_operation_summary',
        args=dict(operation_id='op'),id='read')]),AIMessage(content=json.dumps(valid)),AIMessage(content=json.dumps(valid))])
    result=agent.invoke_summary(settings,tmp_path,packet,30,lambda:False,task_name='reuse')
    assert result['answer']==valid
    receipt=json.loads((tmp_path/'response.json').read_text('utf-8'))
    assert [call['tool'] for call in receipt['tools']]==['read_operation_summary']


def test_operation_repairs_baseline_only_issue_with_specific_feedback(tmp_path,monkeypatch):
    from langchain_core.messages import AIMessage
    import copy
    rows,packet=facts(tmp_path);rows[2]['side']='baseline'
    path=Path(packet['evidence_path'])
    path.write_text('\n'.join(json.dumps(row,ensure_ascii=False) for row in [dict(record_kind='header'),*rows])+'\n','utf-8')
    packet.update(input_bytes=path.stat().st_size,input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        operation=dict(has_baseline=True,target_count=2,baseline_count=1))
    valid=answer(rows);wrong=copy.deepcopy(valid)
    wrong['issues'].append(dict(wrong['issues'][0],root_cause_refs=[rows[2]['conclusions'][0]['root_cause_ref']],evidence_refs=['f2']))
    messages=[AIMessage(content='',tool_calls=[dict(name='read_evidence',args=dict(observation_id=ref),id=ref) for ref in ('f0','f1','f2')]),
        AIMessage(content=json.dumps(wrong)),AIMessage(content=json.dumps(valid)),AIMessage(content=json.dumps(valid))]
    observed=[];settings=model(monkeypatch,messages,observed)
    result=agent.invoke_summary(settings,tmp_path,packet,30,lambda:False,task_name='repair')
    assert result['answer']==valid
    assert any('move baseline-only comparison facts to other_issues' in text and 'GC执行' in text for text in observed)


def test_scan_result_is_returned_to_model_but_never_saved(tmp_path,monkeypatch):
    from langchain_core.messages import AIMessage
    rows,packet=facts(tmp_path);valid=answer(rows)
    class Scans:
        def scan(self,*args):return dict(frames=[],counts=dict(normal=2,jank=2,longest_observed_jank_run=1),
            distribution=dict(observed_frame_count=4,jank_samples=[]),payload='SCAN_RESULT_MUST_STAY_IN_MEMORY')
    messages=[AIMessage(content='',tool_calls=[dict(name='read_evidence',args=dict(observation_id=ref),id=ref) for ref in ('f0','f1')]),
        AIMessage(content='',tool_calls=[dict(name='scan_operation_frames',args=dict(observation_id='f0'),id='scan')]),
        AIMessage(content=json.dumps(valid)),AIMessage(content=json.dumps(valid))]
    observed=[];settings=model(monkeypatch,messages,observed)
    result=agent.invoke_summary(settings,tmp_path,packet,30,lambda:False,task_name='scan',scans=Scans())
    assert result['answer']==valid
    assert any('SCAN_RESULT_MUST_STAY_IN_MEMORY' in text for text in observed)
    assert 'scan_observations' in observed[-1] and 'longest_observed_jank_run' in observed[-1]
    assert not (tmp_path/'review-candidate.json').exists()
    for file in tmp_path.glob('*.json'):assert 'SCAN_RESULT_MUST_STAY_IN_MEMORY' not in file.read_text('utf-8')
    receipt=json.loads((tmp_path/'response.json').read_text('utf-8'))
    assert receipt['tools'][-1]['result']==dict(result_storage='memory_only')


def test_scope_catalogue_separates_captures_execution_windows_and_application_groups(tmp_path):
    rows,packet=facts(tmp_path)
    rows=rows[:2]
    for index,row in enumerate(rows):
        row.update(application='App' if index==0 else 'Splash',operation='cold start',thread_id=10+index)
        row['scope']=dict(test_case_execution_id='capture-1',operation_index=1,operation_start_us=0,operation_end_us=2000000)
    baseline=__import__('copy').deepcopy(rows)
    for index,row in enumerate(baseline):
        row.update(observation_id='base'+str(index),source_id='b',side='baseline')
        row['scope']['test_case_execution_id']='capture-2'
    rows+=baseline
    path=Path(packet['evidence_path'])
    path.write_text('\n'.join(json.dumps(row,ensure_ascii=False) for row in [dict(record_kind='header'),*rows])+'\n','utf-8')
    packet.update(input_bytes=path.stat().st_size,input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),input_record_count=5)
    evidence=SummaryEvidence(path,packet,lambda:False)
    try:
        scope=evidence.scope_overview()
        assert (scope['capture_count'],scope['saved_execution_window_count'],scope['application_thread_view_count'],scope['report_group_count'])==(2,2,4,2)
        assert {row['side'] for row in scope['captures']}=={'target','baseline'}
        metadata=evidence.metadata()['metadata']
        assert metadata['header']['scope_catalogue']['execution_windows'][0]['test_case_execution_id']=='capture-1'
    finally:evidence.close()


def test_operation_header_is_available_as_one_report_group(tmp_path):
    rows,packet=facts(tmp_path)
    path=Path(packet['evidence_path'])
    operation=dict(operation_id='one',app_name='App',atom_scene_operation='cold start')
    path.write_text('\n'.join(json.dumps(row,ensure_ascii=False) for row in [dict(record_kind='header',operation=operation),*rows])+'\n','utf-8')
    packet.update(input_bytes=path.stat().st_size,input_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    evidence=SummaryEvidence(path,packet,lambda:False)
    try:
        assert evidence.operations()['operations']==[operation]
        assert evidence.operations()['identity_kind']=='application_operation_report_group'
        assert evidence.scope_overview()['identity_incomplete'] is True
        assert evidence.scope_overview()['saved_execution_window_count']==0
    finally:evidence.close()
