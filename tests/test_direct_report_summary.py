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
            verification='复测相同操作的等待与帧耗时。',evidence_refs=[ref])],other_issues='',limitations='仅已分析范围。')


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
    assert 'frame-0' in html and 'source' in html and '99' in html
    assert 'PRIVATE_KEY' not in ''.join(p.read_text('utf-8') for p in tmp_path.glob('*.json'))
    assert len(seen)==1
    llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name='test')
    assert len(seen)==1  # Completed part receipt is reused.


def test_large_input_keeps_middle_and_tail_and_reduces(tmp_path,monkeypatch):
    p=packet(tmp_path,count=30,detail=1400);seen=[];phases=[]
    monkeypatch.setattr(llm,'INPUT_BYTES',8500)
    async def request(endpoint,messages,*args):
        value=json.loads(messages[1]['content']);phases.append(value['stage'])
        ids=[r['observation_id'] for r in value['records'] if 'observation_id' in r];seen.extend(ids)
        ref=ids[0] if ids else value['records'][0]['answer']['issues'][0]['evidence_refs'][0]
        return answer(ref),{}
    monkeypatch.setattr(llm,'_request',request)
    llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name='large')
    assert seen==['frame-%d'%i for i in range(30)] and 'merge' in phases
    assert json.loads((tmp_path/'response.json').read_text('utf-8'))['model_calls']>1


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


@pytest.mark.parametrize('problem',['hash','oversized','bad_ref','truncated'])
def test_invalid_or_incomplete_input_never_publishes_success(tmp_path,monkeypatch,problem):
    p=packet(tmp_path,detail=200000 if problem=='oversized' else 100);calls=[]
    if problem=='hash':p['input_sha256']='0'*64
    async def request(*args):
        calls.append(1)
        if problem=='truncated':raise ValueError('finish_reason=length')
        return answer('invented' if problem=='bad_ref' else 'frame-0'),{}
    monkeypatch.setattr(llm,'_request',request)
    with pytest.raises(ValueError):llm.invoke_summary(settings(),tmp_path,p,10,lambda:False,task_name='bad')
    assert not (tmp_path/'report.html').exists()
    if problem in ('hash','oversized'):assert not calls


def test_cancel_slow_request_closes_async_transport(tmp_path,monkeypatch):
    import httpx
    state={'closed':False};started=time.monotonic()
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
            await asyncio.sleep(60)
            yield 'data: [DONE]'
    monkeypatch.setattr(httpx,'AsyncClient',Client)
    with pytest.raises(native_unit.NativeUnitCancelled):
        asyncio.run(llm._request(settings()['endpoints'][0],[],started+10,lambda:time.monotonic()-started>.3))
    assert state['closed'] and time.monotonic()-started<2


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


@pytest.mark.parametrize('status,failures,expected',[(503,3,4),(429,8,4),(401,8,1)])
def test_transient_failure_retries_at_most_three_times(monkeypatch,status,failures,expected):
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
        with pytest.raises(llm.RetryableSummaryError if status==429 else ValueError):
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
