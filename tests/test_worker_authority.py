"""Deployment capacity reaches acquisition without a second fixed ceiling."""
import json
from threading import Barrier
import pytest

from test_workbench_scheduler import store
from perfsage.workbench.contracts import runtime_limits
from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle


@pytest.mark.parametrize('workers',[1,16,32])
def test_version_acquisition_reaches_allocated_capacity_and_returns_source_order(store,monkeypatch,workers):
    rendezvous=Barrier(workers);admitted=[]
    monkeypatch.setattr(VersionSourceLifecycle,'_plan',lambda self:None)
    monkeypatch.setattr(VersionSourceLifecycle,'validate',lambda *args:None)
    # This acquisition-capacity fixture bypasses provider planning; isolate its
    # paired admission dependency too, while asserting the full batch reaches it.
    monkeypatch.setattr(VersionSourceLifecycle,'_admit_batch',lambda self,rows:admitted.append(list(rows)))
    def acquire(self,source,provider,check):
        rendezvous.wait(timeout=10)
        return source
    monkeypatch.setattr(VersionSourceLifecycle,'_acquire',acquire)
    owner={'projection':json.dumps({'allocated_workers':workers})}
    request={'configuration':{'workers':workers}}
    lifecycle=VersionSourceLifecycle(store,owner,request,lambda:False,lambda *args,**values:None)
    sources=[{'source_id':str(i),'acquisition_ref':str(i)} for i in range(workers)]
    try:
        assert lifecycle.download_workers==workers
        assert lifecycle.acquire(sources,lambda:None)==sources
        assert admitted==[sources]
    finally:lifecycle.close()


def test_legacy_parser_limit_cannot_reduce_deployment_worker_capacity():
    assert runtime_limits({'workers':32,'max_parse_workers':4})['max_parse_workers']==32
