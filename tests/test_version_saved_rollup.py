import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import pytest

from perfsage.vnext import summary_llm,version_summary


def test_large_rollup_uses_saved_answers_and_failure_coverage_only(tmp_path,monkeypatch):
    (tmp_path/'reduction').mkdir()
    frame=dict(observation_id='good',source_id='s',side='target',thread_id=9,start_ns=10,end_ns=20,vsync_id=802)
    body='完整结论，包括末尾限制。'*1000
    packet=dict(run_id='run',has_baseline=False,version_overview={},operation_summaries=[dict(
        operation_id='op',operation=dict(app_name='app',test_scene_name='case',atom_scene_operation='op'),
        auxiliary_statistics=[],execution_coverage={},frame_results=[
            dict(comparison_id='a',target_frame=frame,status='succeeded',answer_markdown=body),
            dict(comparison_id='b',target_frame=dict(frame,observation_id='bad'),status='failed',error='402',answer_markdown='')])])
    def invoke(settings,directory,derived,*args,**kwargs):
        rows=[json.loads(line) for line in Path(derived['evidence_path']).read_text('utf8').splitlines()]
        assert derived['summary_from_operations_only'] and derived['has_baseline'] is False
        assert rows[1]['answer_markdown']==body and rows[1]['observation_id']=='good'
        assert rows[2]['status']=='failed' and 'observation_id' not in rows[2]
        assert rows[0]['operation_coverage'][0]['unavailable_frames']==1
        answer=dict(summary='已保存结论',highlights=[],issues=[dict(priority='P1',title='具体问题',detail='保存的机制',
            recommendation='依据原文',evidence_refs=['good'])],other_issues='',limitations='包含失败帧')
        return dict(answer=answer,display_answer=answer,transport='direct_llm')
    monkeypatch.setattr(summary_llm,'invoke_summary',invoke)
    result=version_summary._large_saved_rollup(SimpleNamespace(run=tmp_path,manifest=dict(sources=[])),tmp_path,packet,{},lambda:False)
    html=Path(result['html_path']).read_text('utf8')
    assert 'VSync' in html or '802' in html
    assert '包含失败帧' in html and 'class="priority"' not in html.split('</style>')[-1]
    assert packet['operation_summaries'][0]['frame_results'][0]['answer_markdown']==body


def test_existing_map_reduce_bounds_parallel_calls_and_preserves_all_records(tmp_path,monkeypatch):
    from test_direct_report_summary import packet,settings,answer
    import threading
    p=packet(tmp_path,count=12,detail=2000);p.update(summary_from_operations_only=True,has_baseline=False)
    monkeypatch.setattr(summary_llm,'INPUT_BYTES',16000)
    active=0;maximum=0;seen=[];guard=threading.Lock()
    async def request(endpoint,messages,*args):
        nonlocal active,maximum
        assert '正文以 frame_results 中 Codrax 的 answer_markdown 为主要调查结论' in messages[0]['content']
        payload=json.loads(messages[1]['content'])
        with guard:active+=1;maximum=max(maximum,active)
        await asyncio.sleep(.02)
        ids=[row['observation_id'] for row in payload['records'] if 'observation_id' in row]
        with guard:seen.extend(ids);active-=1
        ref=ids[0] if ids else payload['records'][0]['answer']['issues'][0]['evidence_refs'][0]
        return answer(ref),{}
    monkeypatch.setattr(summary_llm,'_request',request)
    result=summary_llm.invoke_summary(settings(),tmp_path,p,None,lambda:False,task_name='rollup')
    assert maximum==2 and sorted(seen)==sorted('frame-'+str(i) for i in range(12))
    assert result['display_answer']['has_baseline'] is False


def test_parallel_rollup_cancellation_does_not_dispatch_the_remaining_batches(tmp_path,monkeypatch):
    from test_direct_report_summary import packet,settings
    from perfsage import native_unit
    from threading import Event
    p=packet(tmp_path,count=12,detail=2000);p['summary_from_operations_only']=True
    monkeypatch.setattr(summary_llm,'INPUT_BYTES',16000)
    cancelled=Event();calls=[]
    async def request(*args):
        calls.append(1);cancelled.set()
        raise native_unit.NativeUnitCancelled('cancelled during saved text reduction')
    monkeypatch.setattr(summary_llm,'_request',request)
    with pytest.raises(native_unit.NativeUnitCancelled):
        summary_llm.invoke_summary(settings(),tmp_path,p,None,cancelled.is_set,task_name='cancel')
    assert len(calls)<=2 and not (tmp_path/'report.html').exists()
