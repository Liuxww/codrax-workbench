from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest

from perfsage.dependency_scheduler import DependencyTask, run_dependencies
from perfsage.case_scope_scan import scoped_scan
from perfsage.active_diagnosis import ActiveDiagnosisOrchestrator
from test_case_scope_scan import prepared


def test_independent_branches_overlap_and_join_waits():
    barrier=Barrier(2)
    def branch(inputs):
        barrier.wait(timeout=5)
        return 1
    tasks=[DependencyTask('a',branch),DependencyTask('b',branch),
           DependencyTask('join',lambda values:sum(values.values()),('a','b'))]
    with ThreadPoolExecutor(max_workers=2) as pool:
        result=run_dependencies(tasks,pool)
    assert result['join']=={'status':'completed','result':2}


def test_failure_only_blocks_dependents():
    def fail(inputs): raise ValueError('bad facts')
    def forbidden(inputs): raise AssertionError('must not execute')
    tasks=[DependencyTask('bad',fail),DependencyTask('dependent',forbidden,('bad',)),
           DependencyTask('independent',lambda inputs:7)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        result=run_dependencies(tasks,pool)
    assert result['bad']['status']=='failed'
    assert result['dependent']['status']=='blocked'
    assert result['independent']['result']==7


def test_cycle_rejected_before_any_execution():
    tasks=[DependencyTask('a',lambda _:pytest.fail(),('b',)),DependencyTask('b',lambda _:pytest.fail(),('a',))]
    with ThreadPoolExecutor(max_workers=2) as pool,pytest.raises(ValueError,match='cyclic'):
        run_dependencies(tasks,pool)


def test_parallel_scan_matches_serial_and_does_not_mutate_input():
    from copy import deepcopy
    data=prepared()
    before=deepcopy(data)
    reader=ActiveDiagnosisOrchestrator(analysis_mode='optimization')
    serial=scoped_scan(reader,data)
    with ThreadPoolExecutor(max_workers=3) as pool:
        parallel=scoped_scan(reader,data,executor=pool)
    assert serial==parallel
    assert data==before


def test_completed_scopes_reused_after_one_failure(tmp_path):
    from perfsage.analysis_state import AnalysisState
    class Reader(ActiveDiagnosisOrchestrator):
        broken=True
        def __init__(self):
            super().__init__(analysis_mode='optimization')
            self.state=AnalysisState(tmp_path/'state.db','test')
            self.visits=[]
        def _observe(self,data):
            row=data['target_frames'][0]
            identity=(str(row['test_scene_trial_id']),str(row['operation_ordinal']))
            self.visits.append(identity)
            if self.broken and identity==('2','2'):
                raise ValueError('repairable scope failure')
            return super()._observe(data)
    reader=Reader()
    data=prepared()
    data['target_jank']=list(data['target_frames'])
    data['target_jank_keys']={r['trace_path_id']+'::'+r['function_name'] for r in data['target_frames']}
    with ThreadPoolExecutor(max_workers=3) as pool:
        with pytest.raises(RuntimeError,match='incomplete'):
            scoped_scan(reader,data,executor=pool)
        assert len(reader.visits)==4
        reader.visits=[]
        reader.broken=False
        result=scoped_scan(reader,data,executor=pool)
    assert len(result['scopes'])==4
    assert reader.visits==[('2','2')]
