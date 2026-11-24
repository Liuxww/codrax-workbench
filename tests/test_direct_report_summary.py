"""Direct API summaries: complete input, bounded batches, cancellation and rendering."""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import asyncio
import hashlib
import json
import time

import pytest

from perfsage import native_unit
from perfsage.vnext import summary_llm as llm


def settings():
    return dict(enabled=True,timeout_seconds=20,endpoints=[dict(id='console',
        url='https://model.invalid/v1/chat/completions',model='console-model',api_key='PRIVATE_KEY',thinking='disabled')])


def answer(ref='frame-0'):
    return dict(summary='目标增加两帧；匹配一帧，未匹配不直接认定新增。',highlights=['重点锁等待'],
        issues=[dict(priority='P1',title='锁等待',detail='原生首根因保持。',recommendation='确认持锁路径后缩短临界区。',
            evidence_refs=[ref])],other_issues='',limitations='仅已分析范围。')


def test_only_paired_difference_prompt_changes_and_html_matches_previous_contract():
    import ast,subprocess
    from jinja2 import Template
    source=subprocess.check_output(['git','show','HEAD:src/perfsage/vnext/summary_llm.py']).decode('utf-8')
    values={}
    def template_text(node):
        if isinstance(node,ast.Constant) and isinstance(node.value,str):return node.value
        if isinstance(node,ast.Name):return values[node.id]
        if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Add):return template_text(node.left)+template_text(node.right)
        raise ValueError('unsupported template expression')
    for node in ast.parse(source).body:
        if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name):
            if node.targets[0].id=='PROMPT':values['PROMPT']=ast.literal_eval(node.value)
            if node.targets[0].id=='ISSUE_IMPACT_TABLE_STYLE':values['ISSUE_IMPACT_TABLE_STYLE']=ast.literal_eval(node.value)
            if node.targets[0].id=='REPORT':values['REPORT']=template_text(node.value.args[0])
    # Intentional behavior change: only the paired-difference rule is replaced.
    def other_rules(prompt):
        return [line for line in prompt.splitlines() if not line.startswith('只有comparison.matched=true')]
    assert other_rules(llm.PROMPT)==other_rules(values['PROMPT'])
    for prompt in (llm.PROMPT,llm.operation_prompt()):
        rule=next(line for line in prompt.splitlines() if line.startswith('只有comparison.matched=true'))
        assert '只能使用difference_results中已保存的差异分析根因' in rule
        assert '为空时明确差异原因尚未确认' in rule
        assert 'difference_investigation中的未解释部分' in rule
        assert 'comparison_measurements' not in rule
    arguments=dict(answer=answer(),evidence={'frame-0':dict(source_id='source',start_ns=0,end_ns=99)},operation=False)
    # Optional investigation patterns add only whitespace to the unchanged Fence view.
    import re
    normalize=lambda text:re.sub(r'>\s+<','><',text).strip()
    assert normalize(llm.REPORT.render(**arguments))==normalize(Template(values['REPORT'],autoescape=True).render(**arguments))


def packet(tmp_path,count=3,detail=100):
    rows=[dict(record_kind='header',overview=dict(version_comparison=dict(target_frame_count=count,baseline_frame_count=1)))]
    rows += [dict(record_kind='frame',observation_id='frame-%d'%i,source_id='source',start_ns=i*100,end_ns=i*100+99,
                  side='target',evidence='X'*detail) for i in range(count)]
    path=tmp_path/'input.jsonl';path.write_text(''.join(json.dumps(r)+'\n' for r in rows),'utf-8')
    return dict(evidence_path=str(path),input_bytes=path.stat().st_size,input_record_count=len(rows),
        input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),run_id='test')


def test_inline_saved_facts_and_safe_prominent_answer(tmp_path,monkeypatch):
    p=packet(tmp_path);seen=[]
    async def request(endpoint,messages,deadline,cancelled):
        seen.append((endpoint,messages));payload=json.loads(messages[1]['content'])
        assert len(payload['records'])==3 and payload['records'][-1]['observation_id']=='frame-2'
        value=answer();value['highlights']=['<script>unsafe()</script>关键锁等待'];return value,{'total_tokens':100}
    monkeypatch.setattr(llm,'_request',request)
    report=llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name='test')
    assert report['model']=='console-model' and report['transport']=='direct_llm'
    html=Path(report['html_path']).read_text('utf-8')
    assert '<strong>&lt;script&gt;' in html and '<script>unsafe()' not in html
    assert 'class="summary"' in html and 'class="highlights"' in html
    assert '验证：' not in html and '验证：' not in Path(report['markdown_path']).read_text('utf-8')
    assert 'frame-0' in html and 'source' in html and '99' in html
    assert 'PRIVATE_KEY' not in ''.join(p.read_text('utf-8') for p in tmp_path.glob('*.json'))
    assert len(seen)==1
    llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name='test')
    assert len(seen)==1  # Completed part receipt is reused.


def test_large_input_keeps_middle_and_tail_and_reduces(tmp_path,monkeypatch):
    monkeypatch.setattr(llm,'monotonic',lambda:0)  # Mocked transport: test batching, not filesystem wall time.
    p=packet(tmp_path,count=30,detail=1400);seen=[];phases=[]
    monkeypatch.setattr(llm,'INPUT_BYTES',12000)
    async def request(endpoint,messages,*args):
        value=json.loads(messages[1]['content']);phases.append(value['stage'])
        ids=[r['observation_id'] for r in value['records'] if 'observation_id' in r];seen.extend(ids)
        ref=ids[0] if ids else value['records'][0]['answer']['issues'][0]['evidence_refs'][0]
        return answer(ref),{}
    monkeypatch.setattr(llm,'_request',request)
    llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name='large')
    assert seen==['frame-%d'%i for i in range(30)] and 'merge' in phases
    assert json.loads((tmp_path/'response.json').read_text('utf-8'))['model_calls']>1


def test_operation_top10_survives_map_merge_render_and_replay(tmp_path,monkeypatch):
    monkeypatch.setattr(llm,'monotonic',lambda:0)
    p=packet(tmp_path,count=8,detail=6000)
    p['analysis_task']='operation_degradation_comparison'
    from perfsage.vnext.summary_statistics import cause_ref,root_group_ref
    rows=[json.loads(line) for line in Path(p['evidence_path']).read_text('utf-8').splitlines()]
    causes=[dict(root_cause_id='type-%d'%i,root_cause='原生根因%d'%i,impact_duration_ns=1_000_000) for i in range(10)]
    for cause in causes:cause.update(root_cause_ref=cause_ref(cause),root_group_ref=root_group_ref(cause))
    for row in rows[1:]:row.update(metric_kind='jank',count=1,conclusions=causes)
    Path(p['evidence_path']).write_text(''.join(llm._json(row)+'\n' for row in rows),'utf-8')
    p.update(input_bytes=Path(p['evidence_path']).stat().st_size,input_sha256=hashlib.sha256(Path(p['evidence_path']).read_bytes()).hexdigest())
    monkeypatch.setattr(llm,'INPUT_BYTES',40000)
    phases=[]
    async def request(endpoint,messages,*args):
        prompt=messages[0]['content'];payload=json.loads(messages[1]['content'])
        assert '最多10项' in prompt and '最多3个重点' in prompt and '正文约2400字以内' in prompt
        assert len((prompt+messages[1]['content']).encode('utf-8'))<llm.INPUT_BYTES
        phases.append(payload['stage'])
        ref=next((row['observation_id'] for row in payload['records'] if 'observation_id' in row),None)
        if ref is None:ref=payload['records'][0]['answer']['issues'][0]['evidence_refs'][0]
        value=answer(ref);issue=value['issues'][0]
        value['issues']=[dict(issue,title='模型另起的名字%d'%i,root_cause_refs=[causes[i]['root_cause_ref']]) for i in range(10)]
        return value,{}
    monkeypatch.setattr(llm,'_request',request)
    report=llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name='operation')
    assert len(report['answer']['issues'])==10
    assert 'facts' in phases and 'merge' in phases
    assert Path(report['html_path']).read_text('utf-8').count('<section>')==10
    assert '模型另起的名字' not in Path(report['html_path']).read_text('utf-8')
    assert '原生根因9' in Path(report['html_path']).read_text('utf-8')
    assert Path(report['markdown_path']).read_text('utf-8').count('## P1 ')==10
    calls=len(phases)
    llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name='operation')
    assert len(phases)==calls


@pytest.mark.parametrize('task,count',[
    ('operation_degradation_comparison',11),('version_jank_summary',4),('fence_gap_summary',4)])
def test_issue_limits_reject_excess_without_publishing(tmp_path,monkeypatch,task,count):
    p=packet(tmp_path);p['analysis_task']=task
    async def request(endpoint,messages,*args):
        if task!='operation_degradation_comparison':
            assert '最多3项' in messages[0]['content'] and '正文约900字以内' in messages[0]['content']
        value=answer();value['issues']*=count
        return value,{}
    monkeypatch.setattr(llm,'_request',request)
    with pytest.raises(ValueError,match='invalid summary issues'):
        llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name=task)
    assert not (tmp_path/'report.html').exists()


def test_large_header_source_list_is_preserved_as_bounded_records(tmp_path,monkeypatch):
    p=packet(tmp_path,count=2);path=Path(p['evidence_path'])
    rows=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
    rows[0]['sources']=[dict(source_id='source-%d'%i,side='target') for i in range(500)]
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows),'utf-8')
    header={};known={};monkeypatch.setattr(llm,'INPUT_BYTES',8500)
    batches=list(llm._batches(llm._records(path,known,header),header))
    sources=[row['value']['source_id'] for batch in batches for row in batch if row.get('section')=='sources']
    assert sources==['source-%d'%i for i in range(500)]
    assert 'sources' not in header and len(batches)>1
    assert set(known)=={'frame-0','frame-1'}


@pytest.mark.parametrize('problem',['hash','bad_ref','truncated'])
def test_invalid_or_incomplete_input_never_publishes_success(tmp_path,monkeypatch,problem):
    p=packet(tmp_path);calls=[]
    if problem=='hash':p['input_sha256']='0'*64
    async def request(*args):
        calls.append(1)
        if problem=='truncated':raise ValueError('finish_reason=length')
        return answer('invented' if problem=='bad_ref' else 'frame-0'),{}
    monkeypatch.setattr(llm,'_request',request)
    with pytest.raises(ValueError):llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name='bad')
    assert not (tmp_path/'report.html').exists()
    if problem=='hash':assert not calls


def test_oversized_single_record_delivers_complete_unicode_text_and_identity(tmp_path,monkeypatch):
    p=packet(tmp_path,count=1);path=Path(p['evidence_path'])
    header,row=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
    text='开头证据'+('中文🙂"\\\n'*12000)+'末尾原文'
    row['evidence']=text
    before=json.dumps(row,ensure_ascii=False)
    batches=list(llm._batches(iter([row]),header));parts=[r for batch in batches for r in batch]
    assert len(parts)>1
    strings=[r for r in parts if r.get('path')==['evidence']]
    assert ''.join(r['value'] for r in strings)==text
    assert strings[0]['string_span']['start_char']==0
    assert strings[-1]['string_span']['end_char']==len(text)
    assert all(r['source_record']['observation_id']=='frame-0' and
        r['source_record']['source_id']=='source' for r in parts)
    assert len({r['record_sha256'] for r in parts})==1
    assert parts[0]['record_sha256']==hashlib.sha256(llm._json(row).encode('utf-8')).hexdigest()
    assert json.dumps(row,ensure_ascii=False)==before
    assert all(len(llm._json(dict(header=header,records=b,stage='facts')).encode('utf-8'))+
        len(llm.PROMPT.encode('utf-8'))<llm.INPUT_BYTES for b in batches)


def test_oversized_nested_record_reaches_summary_and_replays_without_new_requests(tmp_path,monkeypatch):
    monkeypatch.setattr(llm,'monotonic',lambda:0)
    p=packet(tmp_path,count=1);path=Path(p['evidence_path'])
    rows=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
    evidence='起点'+('超长解释\\"🙂\n'*18000)+'最终证据'
    rows[1].update(comparison={'matched':False},conclusions=[{'rank':1,'evidence':evidence,
        'empty':{},'missing':None,'confirmed':False}],details=[[],{'rank':2}])
    path.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows),'utf-8')
    p.update(input_bytes=path.stat().st_size,input_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    seen=[];phases=[]
    async def request(endpoint,messages,*args):
        payload=json.loads(messages[1]['content']);phases.append(payload['stage'])
        assert payload['header']['overview']['version_comparison']['target_frame_count']==1
        if payload['stage']=='facts':seen.extend(payload['records'])
        return answer(),{}
    monkeypatch.setattr(llm,'_request',request)
    report=llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name='oversized')
    assert Path(report['html_path']).is_file() and 'merge' in phases
    strings=[r for r in seen if r.get('path')==['conclusions',0,'evidence']]
    assert ''.join(r['value'] for r in strings)==evidence
    assert all(r['source_record']['comparison']=={'matched':False} for r in strings)
    values={tuple(r['path']):r['value'] for r in seen if 'path' in r and 'string_span' not in r}
    assert values[('conclusions',0,'rank')]==1
    assert values[('conclusions',0,'empty')]=={} and values[('conclusions',0,'missing')] is None
    assert values[('conclusions',0,'confirmed')] is False
    assert values[('details',)]==[[],{'rank':2}]
    calls=len(phases)
    llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name='oversized')
    assert len(phases)==calls and hashlib.sha256(path.read_bytes()).hexdigest()==p['input_sha256']


def test_large_nested_header_keeps_full_remainder_and_global_counters(tmp_path):
    p=packet(tmp_path,count=1);path=Path(p['evidence_path'])
    rows=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
    text='范围说明'*60000;rows[0]['coverage']={'detail':text,'failed':1}
    path.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows),'utf-8')
    header={};known={};parts=[r for b in llm._batches(llm._records(path,known,header),header) for r in b]
    assert header['header_fragmented'] is True
    assert header['overview']['version_comparison']['target_frame_count']==1
    assert header['coverage']['failed']==1
    chunks=[r for r in parts if r.get('path')==['value','coverage','detail']]
    assert ''.join(r['value'] for r in chunks)==text


def test_cancel_during_large_record_fragmentation_stops_before_delivery():
    stopped=[False];record={'observation_id':'frame-0','evidence':'中文'*300000}
    batches=llm._batches(iter([record]),{},lambda:stopped[0])
    assert next(batches)
    stopped[0]=True
    with pytest.raises(native_unit.NativeUnitCancelled):list(batches)


def test_cancel_slow_request_closes_async_transport(tmp_path,monkeypatch):
    import httpx
    state={'closed':False,'reading_started':None};started=time.monotonic()
    class Client:
        def __init__(self,**kwargs):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):state['closed']=True
        def stream(self,*args,**kwargs):return Response()
    class Response:
        status_code=200
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def aiter_lines(self):
            state['reading_started']=time.monotonic()
            await asyncio.sleep(60)
            yield 'data: [DONE]'
    monkeypatch.setattr(httpx,'AsyncClient',Client)
    with pytest.raises(native_unit.NativeUnitCancelled):
        asyncio.run(llm._request(settings()['endpoints'][0],[],started+30,
            lambda:state['reading_started'] is not None and time.monotonic()-state['reading_started']>.3))
    assert state['closed'] and time.monotonic()-state['reading_started']<2


def test_deployment_model_is_runtime_only_and_no_profile_fallback():
    context=SimpleNamespace(summary_model=settings(),manifest={'config':{'llm':{'enabled':False}}})
    assert llm.model_settings(context)['endpoints'][0]['id']=='console'
    context.summary_model=None
    with pytest.raises(ValueError,match='deployment.assistant_model'):llm.model_settings(context)


def test_runtime_model_not_forwarded_to_native_input():
    from perfsage.vnext.run_pipeline import AnalysisContext
    context=AnalysisContext(Path('.'),dict(config={}),{},1,'native','fingerprint',None,0,summary_model=settings())
    assert not hasattr(context.execution_input(),'summary_model')
    assert 'PRIVATE_KEY' not in repr(context.execution_input())
    assert 'PRIVATE_KEY' not in repr(context)


@pytest.mark.parametrize('status,failures,expected',[(503,2,3),(503,3,3),(429,8,3),(401,8,1)])
def test_transient_failure_retries_at_most_twice(monkeypatch,status,failures,expected):
    import httpx,tenacity
    original=httpx.AsyncClient;calls=[]
    def handler(request):
        calls.append(request)
        if len(calls)<=failures:return httpx.Response(status)
        payload={'choices':[{'delta':{'content':'{"ok":true}'},'finish_reason':'stop'}]}
        return httpx.Response(200,content=('data: '+json.dumps(payload)+'\n\ndata: [DONE]\n\n').encode())
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:original(transport=httpx.MockTransport(handler),**kwargs))
    monkeypatch.setattr(tenacity,'wait_exponential',lambda **kwargs:tenacity.wait_none())
    if failures<expected:
        result,_=asyncio.run(llm._request(settings()['endpoints'][0],[],time.monotonic()+5,lambda:False))
        assert result=={'ok':True}
    else:
        with pytest.raises(llm.RetryableSummaryError if status in (429,503) else ValueError):
            asyncio.run(llm._request(settings()['endpoints'][0],[],time.monotonic()+5,lambda:False))
    assert len(calls)==expected


def test_real_worker_gate_passes_model_without_command_line_or_log(tmp_path):
    import sys
    from perfsage.workbench.processes import ProcessTree
    output=tmp_path/'gate.json';log=tmp_path/'worker.log'
    code="import sys,json;from pathlib import Path;d=json.loads(sys.stdin.readline());assert d['summary_model']['endpoints'][0]['api_key'];Path(sys.argv[1]).write_text(json.dumps({'gate':d['gate'],'model':d['summary_model']['endpoints'][0]['model']}))"
    tree=ProcessTree([sys.executable,'-B','-c',code,str(output)],log_path=log,cwd=tmp_path)
    try:
        tree.release('token',summary_model=settings());tree.process.wait(timeout=10)
        assert tree.process.returncode==0
        assert json.loads(output.read_text())=={'gate':'token','model':'console-model'}
        assert 'PRIVATE_KEY' not in log.read_text()
        assert 'PRIVATE_KEY' not in repr(tree.process.args)
    finally:tree.terminate();tree.close()
