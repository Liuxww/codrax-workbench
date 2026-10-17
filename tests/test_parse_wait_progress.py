"""A slow parser stays observable without pretending another source completed."""
from concurrent.futures import Future
from time import perf_counter
import json

from perfsage.vnext import engine, tasks
from perfsage.vnext.run_pipeline import AnalysisContext




def test_sys_worker_reports_cache_admission_snapshot_and_store_without_cache_key_change(tmp_path,monkeypatch):
    steps=[]
    class Progress:
        def __init__(self,stage,**fields):
            assert stage=='sys_parse' and fields['current_file']=='trace.sys'
            assert fields['worker_pid']>0
            self.step=fields['step'];steps.append(self.step)
        def __enter__(self):return self
        def update(self,**fields):self.step=fields['step'];steps.append(self.step)
        def __exit__(self,*args):return False
    monkeypatch.setattr(engine,'PhaseProgress',Progress)
    path=tmp_path/'trace.sys';path.write_bytes(b'test')
    source=dict(source_id='test',status='observed',format='openharmony_sys',
                path=str(path),sha256='fixture')
    def snapshot(*args):
        assert steps[-1]=='snapshot'
        return dict(event_count=1)
    monkeypatch.setattr(engine,'_snapshot_source',snapshot)
    limits=dict(max_bytes=100,max_events=100,lexer_backend='python')
    cold=engine._parse_source((source,str(tmp_path/'cache.sqlite'),limits))
    assert cold[2]['status']=='succeeded'
    assert steps==['cache_lookup_or_lease','snapshot','cache_store']
    steps.clear()
    warm=engine._parse_source((source,str(tmp_path/'cache.sqlite'),limits))
    assert warm[2]['cache_hit'] and warm[0]==cold[0] and warm[1]==cold[1]
    assert steps==['cache_lookup_or_lease']
