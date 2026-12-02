import base64
import json
import re
import time
from threading import Lock
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import summary_codrax as module


def test_delivered_clip_hash_is_created_once_and_backfilled_once_for_legacy_cache(tmp_path, monkeypatch):
    source_path=tmp_path/'original.ftrace';source_path.write_bytes(b'original')
    source=dict(source_id='source',path=str(source_path),format='text_ftrace',sha256='original-identity')
    exports=[];hashes=[];digest=module.digest
    def export(source,path,start,end,**kwargs):
        exports.append(str(path));path.write_bytes(b'delivered clip')
        return dict(start_ns=start,end_ns=end,bytes=14,complete=True)
    def hashed(path, **kwargs):
        hashes.append(str(path));return digest(path, **kwargs)
    monkeypatch.setattr(module,'export_window',export);monkeypatch.setattr(module,'digest',hashed)
    def owner():
        value=object.__new__(module.CodraxSummaryInvestigations)
        value.root=tmp_path/'investigations';value.exports={};value.lock=Lock();value.compute_admission=None
        return value
    first=owner()._text(source,1,20,lambda:None)
    assert first['delivered_sha256']==digest(first['path']) and first['source_identity']=='original-identity'
    assert owner()._text(source,1,20,lambda:None)==first
    assert len(exports)==len(hashes)==1
    marker=Path(first['path']).with_suffix('.json');legacy=dict(first);legacy.pop('delivered_sha256')
    marker.write_text(json.dumps(legacy),'utf8')
    assert owner()._text(source,1,20,lambda:None)==first
    assert owner()._text(source,1,20,lambda:None)==first
    assert len(exports)==1 and len(hashes)==2


def test_clip_hashing_preserves_cancellation_before_cache_receipt(tmp_path, monkeypatch):
    source_path=tmp_path/'original.ftrace';source_path.write_bytes(b'original')
    source=dict(source_id='source',path=str(source_path),format='text_ftrace',sha256='original-identity')
    cancelled=[False]
    def check():
        if cancelled[0]:raise native_unit.NativeUnitCancelled('cancelled while hashing')
    def export(source,path,start,end,**kwargs):
        path.write_bytes(b'delivered clip');cancelled[0]=True
        return dict(start_ns=start,end_ns=end,bytes=14,complete=True)
    monkeypatch.setattr(module,'export_window',export)
    owner=object.__new__(module.CodraxSummaryInvestigations)
    owner.root=tmp_path/'investigations';owner.exports={};owner.lock=Lock();owner.compute_admission=None
    with pytest.raises(native_unit.NativeUnitCancelled,match='hashing'):
        owner._text(source,1,20,check)
    assert not list(owner.root.rglob('*.json'))


def original_document(html):
    document=re.search(r'data-original="([^"]+)"',html)
    return base64.b64decode(document[1]) if document else b''


def test_named_traces_never_flattened_and_prompt_does_not_inline_large_packet(tmp_path):
    packet = dict(investigation_id='one', evidence_path=str(tmp_path/'facts.jsonl'),navigation_path=str(tmp_path/'navigation.jsonl'), question='why?',
        operations=[dict(large='x'*100000)], traces=[dict(source_id=side, side=side,
            full_text_path=str(tmp_path/(side+'.ftrace')), operation_windows=[]) for side in ('target','baseline')])
    endpoint = dict(args=['--request','{request_prompt}','--htrace','{trace_path}',
        '--root-causes-out','{output_json}'])
    args = module._arguments(endpoint,packet,tmp_path/'r.html',tmp_path/'r.md',tmp_path/'request.json')
    assert '--htrace' not in args and '--root-causes-out' not in args
    assert args.count('--log') == 3
    assert 'target.ftrace' in args[1] and 'baseline.ftrace' in args[1]
    assert len(args[1]) < 15000


@pytest.mark.parametrize('frame_platform',[None,'guest'])
@pytest.mark.parametrize('first_timeout',[False,True])
def test_shared_view_does_not_repeat_cli_and_keeps_normal_baseline_source(tmp_path, monkeypatch, frame_platform, first_timeout):
    trace = tmp_path/'capture.ftrace'; trace.write_text('trace',encoding='utf8')
    executable = tmp_path/'agent.exe'; executable.write_bytes(b'agent')
    operations=[dict(operation_id=str(n),test_scene_name='case',atom_scene_operation='operation',app_name=str(n)) for n in range(2)]
    sources=[dict(source_id=side,path=str(trace),format='text_ftrace',side=side,sha256=side,
        test_case_name='case',test_case_execution_id='shared') for side in ('target','baseline')]
    facts=tmp_path/'facts.jsonl'
    facts.write_text(json.dumps(dict(record_kind='header'))+'\n'+json.dumps(dict(observation_id='f',
        operation_id='0',source_id='target',side='target',thread_id=1,start_ns=110000,end_ns=120000,count=1,metric_kind='jank',
        scope=dict(operation_index=1,operation_start_us=100,operation_end_us=200)))+'\n',encoding='utf8')
    scopes=[dict(source_id=s['source_id'],side=s['side'],test_case_name='case',test_case_execution_id='shared',
        operation_name='operation',operation_index=1,start_us=100,end_us=200,time_domain='trace') for s in sources]
    programs=[dict(path=str(executable))]
    if first_timeout:
        alternate=tmp_path/'alternate.exe';alternate.write_bytes(b'agent')
        programs.append(dict(path=str(alternate)))
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    manifest=dict(config=dict(codrax=dict(semantic_version='test',executables=programs),prepared_local_tools=dict(scopes=scopes)),sources=sources)
    if frame_platform:
        manifest['config']['frame_platform']=frame_platform
    exports=[];calls=[];endpoints=[]
    def export(source,path,start,end,**kwargs):
        exports.append((source['source_id'],start,end));Path(path).write_text('events',encoding='utf8')
        return dict(start_ns=start,end_ns=end,complete=True)
    def invoke(endpoint,directory,packet,*args,**kwargs):
        time.sleep(.05);calls.append(packet)
        endpoints.append(endpoint['path'])
        if first_timeout and len(calls)==1:
            from perfsage.vnext.agent_report import CodraxStalledError
            (directory/'report.html').write_text('<p>partial</p>',encoding='utf8')
            raise CodraxStalledError('first program made no progress')
        html=directory/'report.html';md=directory/'report.md'
        html.write_text('<p>finding</p>',encoding='utf8');md.write_text('finding',encoding='utf8')
        return dict(html_path=str(html),markdown_path=str(md),html_sha256=module.digest(html),markdown_sha256=module.digest(md))
    monkeypatch.setattr(module,'export_window',export)
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    owner=module.CodraxSummaryInvestigations(tmp_path,manifest,facts,operations,sources,lambda:False)
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda op:owner.investigate(op,'difference',lambda:None,30),('0','1')))
    expected_calls=2 if first_timeout else 1
    assert results[0] == results[1] and results[0]['status']=='succeeded'
    assert len(calls)==len(set(endpoints))==expected_calls
    if first_timeout:
        report=Path(results[0]['report']['html_path'])
        assert report.parent.name=='timeout-retry'
        assert (report.parent.parent/'report.html').read_text('utf8')=='<p>partial</p>'
    assert {t['side'] for t in calls[0]['traces']} == {'target','baseline'}
    metadata=calls[0].get('trace_source_metadata_path')
    if frame_platform=='guest':
        assert metadata and json.loads(Path(metadata).read_text('utf8'))['sources'][0]['platform']=='donghu'
        assert all(t['trace_context']['frame_platform']=='guest' for t in calls[0]['traces'])
        identity=owner.identity()
        owner.configuration=dict(owner.configuration,frame_platform='harmony')
        assert owner.identity()!=identity
        owner.configuration=manifest['config']
    else:
        assert metadata is None
    baseline=next(t for t in calls[0]['traces'] if t['side']=='baseline')
    assert baseline['operation_windows'] and 'full_text_path' not in baseline
    assert set(exports)=={('target',100000,200000),('baseline',100000,200000)}
    target=next(t for t in calls[0]['traces'] if t['side']=='target')
    window=target['operation_windows'][0]
    assert (window['operation_start_ns'],window['operation_end_ns'])==(100000,200000)
    assert window['text']['delivery']=='operation_window_export' and window['text']['path']!=str(trace)
    # A new owner reuses only a byte-verified completed investigation.
    another=module.CodraxSummaryInvestigations(tmp_path,manifest,facts,operations,sources,lambda:False)
    another.investigate('0','difference',lambda:None,30)
    assert len(calls)==expected_calls
    briefing=json.loads(Path(calls[0]['briefing_path']).read_text('utf8'))
    assert briefing['source_counts']==dict(target=1,baseline=1)
    index=[json.loads(line) for line in Path(calls[0]['facts_index_path']).read_text('utf8').splitlines()]
    assert len(index)==2 and {row['side'] for row in index}=={'target','baseline'}
    saved=[json.loads(line) for row in index for line in Path(row['facts_path']).read_text('utf8').splitlines()[1:]]
    assert saved==owner.rows
    empty=next(row for row in index if row['side']=='baseline')
    assert empty['saved_record_count']==0 and empty['trace']['operation_windows'][0]['text']['delivery']=='operation_window_export'
    owner.close();another.close()


def test_shared_wait_is_cancellable(tmp_path):
    from concurrent.futures import Future
    from threading import Lock
    owner=object.__new__(module.CodraxSummaryInvestigations);owner.lock=Lock()
    pending=Future()
    def cancel(): raise native_unit.NativeUnitCancelled('cancel')
    with pytest.raises(native_unit.NativeUnitCancelled):
        owner._shared({'key':pending},'key',lambda:None,cancel)


def test_original_report_escaped_and_preserved(tmp_path):
    raw=tmp_path/'raw.md';raw.write_text('<script>unsafe</script> original',encoding='utf8')
    path=tmp_path/'summary.html';path.write_text('<p>validated</p>',encoding='utf8')
    report=dict(html_path=str(path));result=dict(investigation_id='a',status='succeeded',report=dict(markdown_path=str(raw)))
    module.append_original_reports(report,[result,result])
    html=path.read_text('utf8')
    assert html.count('查看 codrax agent 原始补充分析')==1
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert raw.read_text('utf8')=='<script>unsafe</script> original'
    assert report['html_sha256']==module.digest(path)


def test_autonomous_theme_preserves_title_and_independent_native_statistics(tmp_path):
    from test_summary_investigation import facts, answer
    from perfsage.vnext.summary_evidence import SummaryEvidence
    from perfsage.vnext import summary_agent
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        for ref in ('f0','f1','f2'): evidence.read(ref)
        value=answer(rows);issue=value['issues'][0]
        issue['root_cause_refs'].append(rows[2]['conclusions'][0]['root_cause_ref'])
        issue['evidence_refs'].append('f2')
        checked=summary_agent.validate_answer(value,evidence,themes=True)
        assert len(checked['issues'])==1
        display=summary_agent.project_answer(checked,evidence,packet,themes=True)
        assert display['issues'][0]['title']==issue['title']
        assert len(display['issues'][0]['root_statistics'])==2
        assert 'statistics' not in display['issues'][0]  # No invented theme sum.
        issue['evidence_refs'].remove('f2')
        with pytest.raises(ValueError,match='does not belong'):
            summary_agent.validate_answer(value,evidence,themes=True)
    finally: evidence.close()


@pytest.mark.parametrize('failed',[False,True])
def test_original_summary_bypasses_langchain_and_preserves_statistics(tmp_path,monkeypatch,failed):
    from test_summary_investigation import facts
    from perfsage.vnext import summary_agent
    rows,packet=facts(tmp_path);packet['operation']['operation_id']='op'
    calls=[]
    raw=tmp_path/'original.html'
    original='<section data-original="yes">原文 & <b>冷热构成</b>\r\n点位、时序</section>'
    raw.write_bytes(original.encode('utf8'))
    result=dict(status='succeeded',investigation_id='one',operation_ids=['op'],source_errors=[],
        report=dict(html_path=str(raw),markdown_path=None))
    class Investigations:
        def investigate(self,op,question,check,timeout,followup=False):
            calls.append(op);check()
            if failed:raise RuntimeError('CLI unavailable')
            return result
    async def forbidden(*args,**kwargs):raise AssertionError('secondary LangChain called')
    monkeypatch.setattr(summary_agent,'run_agent',forbidden)
    report=summary_agent.invoke_summary(None,tmp_path,packet,30,lambda:False,task_name='local',investigations=Investigations())
    html=Path(report['html_path']).read_bytes().decode('utf8')
    assert calls==['op'] and '<th>目标影响帧数</th>' in html and '布局高负载' in html
    assert report['display_answer']['totals']['target_frames']==3
    assert raw.read_bytes()==original.encode('utf8')
    if failed:
        assert report['synthesis_status']=='unavailable' and report['agent_status']=='failed'
        assert 'agent 未完成' in html
    else:
        assert report['synthesis_status']=='complete' and html.count(original)==1
        assert report['answer']=={}  # No invented agent comparison JSON.


def test_timeout_keeps_only_current_validated_candidate_and_cancel_wins(tmp_path,monkeypatch):
    from test_summary_investigation import facts,answer
    from perfsage.vnext import summary_agent
    rows,packet=facts(tmp_path);valid=answer(rows)
    async def timeout(settings,evidence,packet,*args):
        evidence.read('f0');evidence.read('f1')
        summary_agent.atomic_json(tmp_path/'validated-answer.json',dict(answer=valid,model_calls=1))
        raise TimeoutError('deadline')
    monkeypatch.setattr(summary_agent,'run_agent',timeout)
    settings=dict(endpoints=[dict(id='fixture',url='https://model.invalid/v1/chat/completions',model='fixture')])
    report=summary_agent.invoke_summary(settings,tmp_path,packet,30,lambda:False,task_name='timeout')
    assert report['synthesis_status']=='partial' and report['answer']['issues']==valid['issues']
    async def cancel(*args):raise native_unit.NativeUnitCancelled('cancel')
    monkeypatch.setattr(summary_agent,'run_agent',cancel)
    with pytest.raises(native_unit.NativeUnitCancelled):
        summary_agent.invoke_summary(settings,tmp_path,packet,30,lambda:False,task_name='cancel')


def test_real_process_transport_writes_reports_and_surfaces_nonzero_exit(tmp_path):
    import sys
    from perfsage.vnext.agent_report import invoke_report
    script=tmp_path/'local_agent.py'
    script.write_text('''import sys,json
from pathlib import Path
a=sys.argv[1:]
def value(flag):return a[a.index(flag)+1]
assert a.count('--log')==3
request=json.loads(Path(value('--log')).read_text('utf8'))
assert len(request['traces'])==2
Path(value('--report-html')).write_text('<p>local investigation</p>',encoding='utf8')
Path(value('--report-md')).write_text('local investigation',encoding='utf8')
sys.exit(7 if request.get('fail') else 0)
''',encoding='utf8')
    facts=tmp_path/'facts.jsonl';facts.write_text('{}\n',encoding='utf8')
    packet=dict(investigation_id='local',evidence_path=str(facts),navigation_path=str(facts),question='difference',
        traces=[dict(source_id=side,side=side,full_text_path=str(tmp_path/(side+'.ftrace')),operation_windows=[])
            for side in ('target','baseline')])
    endpoint=dict(id='local-cli',path=sys.executable,args=[str(script),'--request','{request_prompt}',
        '--root-causes-out','{output_json}'])
    report=invoke_report(endpoint,tmp_path,packet,10,lambda:False,argument_builder=module._arguments,task_name='local-test')
    assert Path(report['markdown_path']).read_text('utf8')=='local investigation'
    with pytest.raises(RuntimeError,match='exited with code 7'):
        invoke_report(endpoint,tmp_path,dict(packet,fail=True),10,lambda:False,
            argument_builder=module._arguments,task_name='local-test')


def test_execution_projection_deduplicates_references_and_distinguishes_missing_execution():
    from perfsage.vnext.summary_statistics import execution_coverage
    sources=[dict(source_id=s,side=side,test_case_name='case',test_case_execution_id=e)
        for s,side,e in [('t','target','shared'),('b','baseline','shared'),('x','target','extra')]]
    def row(identity,source,side,count=1):
        return dict(observation_id=identity,source_id=source,side=side,thread_id=1,start_ns=100,end_ns=200,
            metric_kind='jank',count=count,conclusions=[])
    rows=[row('t','t','target'),row('b','b','baseline'),row('duplicate-reference','b','baseline'),row('x','x','target',2)]
    result=execution_coverage(rows,sources,lambda:None)
    assert result['totals']==dict(target_frames=3,baseline_frames=1,frame_delta=2)
    assert result['summary']['common']==dict(executions=1,target_frames=1,baseline_frames=1,frame_delta=0)
    assert 'additional_executions_explain_net_count' not in result
    extra=next(e for e in result['executions'] if e['execution_id']=='extra')
    assert not extra['baseline_execution_present']
    sources[2].pop('test_case_execution_id')
    assert not execution_coverage(rows,sources,lambda:None)['declared_execution_identity_complete']



def test_version_summary_uses_agent_original_and_preserves_template(tmp_path,monkeypatch):
    from test_summary_investigation import facts
    from perfsage.vnext import summary_agent
    _,packet=facts(tmp_path)
    packet.update(analysis_task='version_investigation_summary',has_baseline=True,
        version_overview=dict(version_comparison=dict(target_frame_count=3,baseline_frame_count=1,frame_count_delta=2)),
        operation_summaries=[dict(codrax_investigations=[])])
    raw=tmp_path/'version-original.html';raw.write_bytes(b'<p>original & <strong>version</strong></p>')
    class Investigations:
        def investigate_version(self,summaries,question,check,timeout):
            assert summaries==packet['operation_summaries']
            return dict(status='succeeded',report=dict(html_path=str(raw)))
    report=summary_agent.invoke_summary(None,tmp_path,packet,30,lambda:False,task_name='version',investigations=Investigations())
    html=Path(report['html_path']).read_bytes()
    assert raw.read_bytes() in html
    assert report['display_answer']['totals']==dict(target_frames=3,baseline_frames=1,frame_delta=2)
    assert '<th>目标影响帧数</th>'.encode() in html


def test_partial_original_keeps_original_failure_and_statistics(tmp_path):
    from test_summary_investigation import facts
    from perfsage.vnext import summary_agent
    _,packet=facts(tmp_path);packet['operation']['operation_id']='op'
    raw=tmp_path/'partial.html';raw.write_bytes(b'<p>partial original</p>')
    class Investigations:
        def investigate(self,*args):
            return dict(status='partial',report=dict(html_path=str(raw)),
                failure=dict(error_type='TimeoutError',error='native query did not finish'))
    report=summary_agent.invoke_summary(None,tmp_path,packet,30,lambda:False,task_name='partial',investigations=Investigations())
    html=Path(report['html_path']).read_bytes().decode('utf8')
    assert raw.read_bytes().decode('utf8') in html and 'native query did not finish' in html
    assert report['synthesis_status']=='partial' and '<th>目标影响帧数</th>' in html


def test_missing_agent_configuration_keeps_statistical_summary(tmp_path):
    from test_summary_investigation import facts
    from perfsage.vnext import summary_agent
    _,packet=facts(tmp_path);packet['operation']['operation_id']='op'
    op=dict(packet['operation'],test_scene_name='Case',atom_scene_operation='click')
    owner=module.CodraxSummaryInvestigations(tmp_path,dict(config={},sources=[]),packet['evidence_path'],[op],[],lambda:False,has_baseline=False)
    try:
        report=summary_agent.invoke_summary(None,tmp_path,packet,30,lambda:False,task_name='unconfigured',investigations=owner)
        html=Path(report['html_path']).read_text('utf8')
        assert report['agent_status']=='failed' and '<th>目标影响帧数</th>' in html
        assert '原生统计与对应范围已保留' in html and '运行详情与失败原因' in html
        assert 'codrax summary configuration' in html and '<h3>分析详情</h3>' not in html
    finally:owner.close()


def test_execution_pair_index_uses_native_counts_and_preserves_each_source(tmp_path):
    from perfsage.vnext.summary_codrax_inputs import write_inputs
    from perfsage.vnext.summary_statistics import execution_coverage
    sources=[dict(source_id=s,side=side,test_case_name='case',test_case_execution_id=e)
        for s,side,e in [('t','target','common'),('b','baseline','common'),('x','target','extra')]]
    rows=[dict(observation_id=s,source_id=s,side=side,operation_id='op',thread_id=1,
        start_ns=100,end_ns=200,count=1,metric_kind='jank',conclusions=[])
        for s,side in [('t','target'),('b','baseline'),('x','target')]]
    coverage=execution_coverage(rows,sources,lambda:None)
    output=write_inputs(tmp_path,[dict(operation_id='op')],sources,[],rows,{'op':coverage},'why',lambda:None)
    pairs=[json.loads(line) for line in Path(output['execution_pairs_path']).read_text('utf8').splitlines()]
    common=next(p for p in pairs if p['category']=='common')
    assert common['target_frames']==common['baseline_frames']==1 and common['frame_delta']==0
    assert {s['source_id'] for s in common['sources']}=={'t','b'}
    assert next(p for p in pairs if p['category']=='target_only')['frame_delta']==1
    briefing=json.loads(Path(output['briefing_path']).read_text('utf8'))
    assert briefing['source_counts']==dict(target=2,baseline=1)
    assert 'additional_executions_explain_net_count' not in json.dumps(briefing)
