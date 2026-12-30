"""Real slot arbitration and interval receipts, with a local command transcript."""
from contextlib import nullcontext
import json
import subprocess
from types import SimpleNamespace

import pytest

from perfsage import codrax_runtime
from perfsage.codrax_capacity import endpoint_pool_slot, endpoint_slot, endpoint_key, set_endpoint_dispatch
from perfsage.vnext import agent_report
from perfsage.vnext.trace_frame_analysis import FrameBudget
from perfsage.workbench import processes
from test_summary_framewise import plan, mock_exports


@pytest.mark.parametrize('other', ['idle','alias','busy','paused','foreground','late','recovered'])
def test_interval_switches_only_an_unanswered_request_to_idle_slot(tmp_path,monkeypatch,other):
    _,_,owner=plan(tmp_path)
    mock_exports(monkeypatch)
    root=tmp_path/'slots'
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(root))
    first=owner.endpoints[0]
    alt=dict(first,id='alternate',path=str(tmp_path/'other.exe'))
    owner.endpoints.append(dict(first,id='alias') if other=='alias' else alt)
    notices=[]
    owner.frame_budget=FrameBudget(sample=True,notify=lambda n,**kw:notices.append(n))
    clock=[0.]
    calls=[]
    retry='↻ 正在重新请求模型 (第 1/5 次,等 8s) · 被临时限流'
    class Command:
        stdin=SimpleNamespace(close=lambda:None)
        returncode=None
        def __init__(self,argv,*,log_path,cwd,env):
            self.pid=123
            self.process=self
            self.path=log_path
            self.events=[]
            calls.append((argv[0],json.loads((cwd/'request.json').read_bytes())))
            if len(calls)==1:
                self.events=['→ 正在理解问题',retry,retry]
                if other=='late':self.events.insert(0,'→ 正在撰写最终答案')
                if other=='recovered':self.events.append('→ Investigating')
                self.events.append(retry)
            else:
                with endpoint_pool_slot([alt],blocking=False) as held:assert held is None
                with endpoint_pool_slot([first],blocking=False) as released:assert released==first
        def poll(self):return self.returncode
        def sample(self):pass
        def close(self):pass
        def terminate(self):pass
        def wait(self,timeout):
            clock[0]+=1
            if self.events:
                with self.path.open('a',encoding='utf8') as f:f.write(self.events.pop(0)+'\n')
                raise subprocess.TimeoutExpired('offline',timeout)
            (self.path.parent/'report.md').write_text('complete evidence','utf8')
            (self.path.parent/'report.html').write_text('<p>complete evidence</p>','utf8')
            self.returncode=0
    monkeypatch.setattr(agent_report,'time',SimpleNamespace(monotonic=lambda:clock[0]))
    monkeypatch.setattr(codrax_runtime,'running',lambda *args:nullcontext())
    monkeypatch.setattr(processes,'ProcessTree',Command)
    if other=='paused':set_endpoint_dispatch(root,endpoint_key(alt),False)
    from contextlib import ExitStack
    with ExitStack() as slots:
        if other=='busy':slots.enter_context(endpoint_slot(alt,1))
        if other=='foreground':
            with endpoint_slot(alt,1):
                slots.enter_context(endpoint_slot(alt,2))
        result,=owner.run(None,lambda:False,targets=['f0'])
    if other=='idle':
        assert calls==[(first['path'],calls[0][1]),(alt['path'],calls[0][1])]
        assert [a['endpoint_id'] for a in result['attempts']]==[first['id'],alt['id']]
        assert result['attempts'][0]['failure']['error_type']=='CodraxRateLimited'
        assert not owner.frame_budget.reason and result['status']=='succeeded'
        with endpoint_pool_slot([alt],blocking=False) as released:assert released==alt
    elif other=='recovered':
        assert len(calls)==1 and result['status']=='succeeded'
    else:
        assert len(calls)==1 and owner.frame_budget.reason=='rate_limited'


def test_capacity_refusal_does_not_repeat_identical_command(tmp_path,monkeypatch):
    _,_,owner=plan(tmp_path)
    mock_exports(monkeypatch)
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    calls=[]
    def invoke(endpoint,directory,*args,**kwargs):
        calls.append(endpoint)
        (directory/'root-causes.json').write_text(json.dumps(dict(artifact_schema_version=1,
            status='unavailable',reason_code='final_answer_request_exceeds_capacity')),'utf8')
        raise ValueError('no report')
    monkeypatch.setattr(agent_report,'invoke_report',invoke)
    result,=owner.run(None,lambda:False,targets=['f0'])
    assert len(calls)==1 and result['status']=='failed'
    assert result['investigation_json']['reason_code']=='final_answer_request_exceeds_capacity'
