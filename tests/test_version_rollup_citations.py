"""Saved-answer rollups keep references within the delivered frame batch."""
import json
import asyncio
import hashlib
import time

import pytest

from perfsage.vnext import summary_llm as llm
from test_direct_report_summary import answer, packet, settings


@pytest.mark.parametrize('repair_succeeds',[True,False])
def test_rollup_repairs_unavailable_prose_reference_once(tmp_path,monkeypatch,repair_succeeds):
    p=packet(tmp_path,count=1)
    p.update(summary_from_operations_only=True,has_baseline=False)
    calls=[]
    async def request(endpoint,messages,deadline,cancelled):
        calls.append(messages)
        payload=json.loads(messages[1]['content'])
        assert payload['allowed_evidence_refs']==['frame-0']
        ref='frame-0' if len(calls)==2 and repair_succeeds else 'internal-prose-observation'
        return answer(ref),dict(total_tokens=10)
    monkeypatch.setattr(llm,'_request',request)
    if repair_succeeds:
        result=llm.invoke_summary(settings(),tmp_path/'out',p,None,lambda:False,task_name='rollup')
        assert result['answer']['issues'][0]['evidence_refs']==['frame-0']
    else:
        with pytest.raises(ValueError,match='unavailable fact'):
            llm.invoke_summary(settings(),tmp_path/'out',p,None,lambda:False,task_name='rollup')
    assert len(calls)==2
    rejected=list((tmp_path/'out').glob('rejected-*.json'))
    assert len(rejected)==1
    assert json.loads(rejected[0].read_text('utf8'))['allowed_evidence_refs']==['frame-0']


def test_rollup_fragment_admits_outer_frame_only(tmp_path,monkeypatch):
    p=packet(tmp_path,count=1,detail=30000)
    p.update(summary_from_operations_only=True,has_baseline=False)
    monkeypatch.setattr(llm,'INPUT_BYTES',14000)
    seen=[]
    async def request(endpoint,messages,deadline,cancelled):
        payload=json.loads(messages[1]['content']);seen.append(payload)
        assert payload['allowed_evidence_refs']==['frame-0']
        return answer(),dict(total_tokens=1)
    monkeypatch.setattr(llm,'_request',request)
    llm.invoke_summary(settings(),tmp_path/'out',p,None,lambda:False,task_name='fragment')
    assert len(seen)>1
    assert any(row.get('record_kind')=='saved_fact_fragment' for payload in seen for row in payload['records'])


@pytest.mark.parametrize('failures',[1,10])
def test_empty_model_json_uses_existing_bounded_retry(monkeypatch,failures):
    import httpx,tenacity
    original=httpx.AsyncClient;calls=[]
    def handler(request):
        calls.append(request)
        content='' if len(calls)<=failures else '{"ok":true}'
        payload={'choices':[{'delta':{'content':content},'finish_reason':'stop'}]}
        return httpx.Response(200,content=('data: '+json.dumps(payload)+'\n\ndata: [DONE]\n\n').encode())
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:original(transport=httpx.MockTransport(handler),**kwargs))
    monkeypatch.setattr(tenacity,'wait_exponential',lambda **kwargs:tenacity.wait_none())
    if failures==1:
        result,_=asyncio.run(llm._request(settings()['endpoints'][0],[],time.monotonic()+5,lambda:False))
        assert result=={'ok':True}
    else:
        with pytest.raises(llm.RetryableSummaryError,match='malformed answer JSON'):
            asyncio.run(llm._request(settings()['endpoints'][0],[],time.monotonic()+5,lambda:False))
    assert len(calls)==min(failures+1,llm.MODEL_RETRIES+1)


def test_completed_parts_reused_without_accepting_changed_receipts(tmp_path):
    from perfsage.vnext.version_summary import _reuse_saved_rollup_parts
    source=tmp_path/'operation-summaries/version-retry-old/version-investigation-old/reduction'
    source.mkdir(parents=True)
    identity='a'*64;value=answer()
    receipt=dict(identity=identity,answer=value,answer_sha256=hashlib.sha256(llm._json(value).encode()).hexdigest())
    p=source/('p-'+identity[:16]+'.json');p.write_text(json.dumps(receipt),'utf8')
    target=tmp_path/'operation-summaries/version-retry-new/version-investigation-new/reduction'
    _reuse_saved_rollup_parts(tmp_path,target)
    assert json.loads((target/p.name).read_text('utf8'))==receipt
    receipt['answer']['summary']='changed';p.write_text(json.dumps(receipt),'utf8')
    with pytest.raises(ValueError,match='part changed'):_reuse_saved_rollup_parts(tmp_path,target)
