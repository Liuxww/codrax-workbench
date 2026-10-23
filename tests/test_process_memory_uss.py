"""Shared mappings must not turn tree RSS into a false memory cancellation."""
from types import SimpleNamespace
import json
import psutil
import pytest

from perfsage.process_resources import sample_tree
from test_workbench_scheduler import store,job,get_job
from test_workbench_app import service


class Process:
    def __init__(self,pid,uss,rss=1000):self.pid,self.uss,self.rss=pid,uss,rss
    def is_running(self):return True
    def children(self,recursive):return self.descendants
    def memory_full_info(self):
        if self.uss is None:raise psutil.AccessDenied(self.pid)
        return SimpleNamespace(uss=self.uss,rss=self.rss)
    def memory_info(self):raise AssertionError('RSS fallback must never control admission')
    def cpu_times(self):return SimpleNamespace(user=1,system=2)


def test_tree_uses_private_bytes_and_counts_each_child_once(monkeypatch):
    root=Process(1,10);child=Process(2,20);root.descendants=[child,child]
    monkeypatch.setattr(psutil,'Process',lambda pid:root)
    measured=sample_tree(1)
    assert measured['uss_bytes']==30 and measured['rss_bytes']==2000
    assert measured['process_count']==2 and measured['cpu_seconds']==6
    assert measured['memory_sample_complete'] and measured['memory_metric']=='uss'
    from perfsage.parse_admission import memory_sample
    monkeypatch.setattr(psutil,'virtual_memory',lambda:SimpleNamespace(available=5000))
    assert memory_sample(1)==(30,5000)


def test_unreadable_child_is_explicit_and_keeps_cpu_and_process_limits(monkeypatch):
    root=Process(1,10);root.descendants=[Process(2,None)]
    monkeypatch.setattr(psutil,'Process',lambda pid:root)
    measured=sample_tree(1)
    assert measured['uss_bytes']==10 and measured['process_count']==2
    assert measured['unmeasured_processes']==1 and not measured['memory_sample_complete']
    assert measured['cpu_seconds']==6


def test_missing_uss_is_not_silently_replaced_with_rss(monkeypatch):
    root=Process(1,10);root.descendants=[]
    monkeypatch.setattr(root,'memory_full_info',lambda:SimpleNamespace(rss=10000))
    monkeypatch.setattr(psutil,'Process',lambda pid:root)
    measured=sample_tree(1)
    assert measured['uss_bytes']==0 and measured['unmeasured_processes']==1
    assert not measured['memory_sample_complete']


def test_root_access_denied_returns_unknown_instead_of_stopping_monitoring(monkeypatch):
    def denied(pid):raise psutil.AccessDenied(pid)
    monkeypatch.setattr(psutil,'Process',denied)
    measured=sample_tree(1)
    assert measured['uss_bytes']==0 and not measured['memory_sample_complete']
    assert measured['process_count']==1 and measured['unmeasured_processes']==1


@pytest.mark.parametrize('uss,count,reason',[(2,1,None),(20,1,'memory'),(2,3,'process_count')])
def test_cancellation_uses_uss_and_child_count_not_summed_rss(store,monkeypatch,uss,count,reason):
    from perfsage.workbench.scheduler import Scheduler
    job(store,'owned',status='running',attempt=1)
    class Tree:
        process=SimpleNamespace(poll=lambda:None)
        def sample(self):return dict(uss_bytes=uss,peak_uss_bytes=uss,rss_bytes=1000,
            peak_rss_bytes=1000,cpu_seconds=1,process_count=count,elapsed_seconds=1,memory_metric='uss')
        def terminate(self):pytest.fail('cancellation grace must be preserved')
    scheduler=Scheduler(store,dict(max_tree_rss_bytes=10,max_task_processes=2))
    scheduler.active['owned']=dict(tree=Tree(),kind='analysis',project='p1',user='u1',workers=1)
    scheduler._poll()
    result=get_job(store,'owned');projection=json.loads(result['projection'])
    assert bool(result['cancel_requested'])==bool(reason)
    assert projection.get('resource_limit_kind')==reason
    assert scheduler.observed_memory==uss
    assert projection['stage_resources']['analysis']['peak_uss_bytes']==uss
    if reason=='memory':assert projection['memory_observed_bytes']==uss


def test_actual_owned_tree_shared_mapping_and_uss_sampling_cost(tmp_path):
    import sys
    import time
    from perfsage.workbench.processes import ProcessTree
    source=tmp_path/'shared.bin';source.write_bytes(b'x'*(16*1024*1024))
    script=tmp_path/'mapped_worker.py'
    script.write_text('''import mmap,os,subprocess,sys,time
from pathlib import Path
source=Path(sys.argv[1]);folder=source.parent
stream=source.open('rb');mapped=mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ)
private=bytearray(2*1024*1024)
sum(mapped[::4096])
if len(sys.argv)==2:
    children=[subprocess.Popen([sys.executable,__file__,str(source),'child']) for _ in range(2)]
    while len(list(folder.glob('*.ready')))<2:time.sleep(.02)
    (folder/'parent.ready').write_text('ready')
else:(folder/(str(os.getpid())+'.ready')).write_text('ready')
while True:
    sum(mapped[::4096]);time.sleep(.1)
''')
    tree=ProcessTree([sys.executable,str(script),str(source)],log_path=tmp_path/'owned.log',
                     memory_bytes=256*1024*1024,process_limit=12)
    try:
        # This is interpreter startup, not the USS sampling-cost measurement.
        deadline=time.monotonic()+60
        while not (tmp_path/'parent.ready').exists() and time.monotonic()<deadline:
            assert tree.process.poll() is None
            time.sleep(.05)
        assert (tmp_path/'parent.ready').exists()
        timings=[]
        for _ in range(3):
            started=time.perf_counter();sample=tree.sample()
            timings.append(round((time.perf_counter()-started)*1000,2))
        assert sample['process_count']>=3 and sample['memory_sample_complete']
        assert sample['uss_bytes']>0 and sample['rss_bytes']-sample['uss_bytes']>=source.stat().st_size
        assert sample['peak_uss_bytes']>=sample['uss_bytes']
        print(json.dumps(dict(uss_bytes=sample['uss_bytes'],rss_bytes=sample['rss_bytes'],
                              processes=sample['process_count'],sample_ms=timings)))
    finally:
        if tree.process.poll() is None:tree.terminate()
        assert tree.stopped()
        tree.close()


def test_console_preserves_uss_and_sampling_confidence_without_exposing_private_fields(service):
    from test_workbench_artifacts import registered
    from perfsage.workbench.storage import encode
    store,_=registered(service);app,client,*_=service
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET projection=? WHERE id='job'",(encode(dict(
            resources=dict(uss_bytes=30,rss_bytes=120,peak_uss_bytes=35,memory_metric='uss',
                           memory_sample_complete=False,unmeasured_processes=1,process_count=3,
                           private_command='must not escape'),
            stage_resources={'analysis':{'peak_uss_bytes':35,'peak_rss_bytes':120,'memory_metric':'uss'}},
            resource_limit_kind='memory',memory_metric='uss',memory_observed_bytes=30,
            memory_budget_bytes=20)),))
    response=client.get('/api/workbench/v1/jobs/job')
    assert response.status_code==200
    detail=response.json();resources=detail['progress']['resources']
    assert resources['uss_bytes']==30 and resources['rss_bytes']==120
    assert resources['memory_sample_complete'] is False and resources['unmeasured_processes']==1
    assert detail['analysis_diagnostic']['memory_metric']=='uss'
    assert detail['progress']['stage_resources']['analysis']['peak_uss_bytes']==35
    assert 'must not escape' not in response.text
