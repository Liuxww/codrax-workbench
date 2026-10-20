from threading import Event
from perfsage.runtime.cluster_monitor import NodeHeartbeat


def test_liveness_survives_missing_optional_metrics(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules,'psutil',None)
    received=Event();calls=[]
    class Repository:
        def heartbeat_node(self,node,metrics):calls.append((node,metrics));received.set()
    with NodeHeartbeat(Repository(),'node-a',interval=.01):assert received.wait(2)
    assert calls[0]==('node-a',{})
