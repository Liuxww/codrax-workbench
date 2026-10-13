from copy import deepcopy
import logging

from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from perfsage.analysis_state import AnalysisState
from perfsage.diagnosis_orchestrator import _frame_key
from perfsage.finding_links import organize_findings
from perfsage.scoped_preview import evidence_tables


def dataset(count=240, janks=12, baseline=True):
    data={}
    for side in ('target','baseline'):
        start=100000 if side=='target' else 9000000
        rows=[dict(app_name='Reader',process_name='reader',test_scene_name='Browse',test_scene_trial_id=1,
            operation_ordinal=1,atom_scene_operation='scroll',operation_type='swipe',thread_id=100,
            trace_path_id=side,function_name='frame-'+str(i),kernel_time=start+i*20000,
            function_cost=120+i if side=='target' and i<janks else 8,
            running_time=85 if side=='target' and i<janks else 4,is_display=True) for i in range(count)]
        data[side]=dict(frames=rows,jank_frames=deepcopy(rows[:janks]) if side=='target' else [],
            events=[dict(app_name='Reader',test_scene_name='Browse',test_scene_trial_id=1,operation_ordinal=1,
                timestamp=start-1000,status='input',type='swipe',thread_name='reader')],operations=[])
    if not baseline: data['baseline']={}
    return data


class Recording(DemoProgressiveTraceProvider):
    def __init__(self,data):
        super().__init__(data); self.calls=[]

    def query_batch(self,queries):
        self.calls.extend((q.side,q.frame_key['trace_path_id']+'::'+q.frame_key['function_name'],q.fact_type) for q in queries)
        return super().query_batch(queries)


def prepared(data):
    from perfsage.active_diagnosis import ActiveDiagnosisOrchestrator
    return ActiveDiagnosisOrchestrator()._prepare(data,align=False)


def test_unmatched_reference_is_not_a_manual_review_issue():
    problem=dict(problem_id='missing',observation_kind='unmatched_jank',scope={},title='no pair',
                 impact=dict(affected_frames=1,affected_frame_keys=['t']))
    assert organize_findings([problem])==dict(problems=[],pending=[])


def test_target_wait_rendering_does_not_reintroduce_regression_or_preemption():
    from perfsage.scoped_preview import display_problem
    problem=dict(title='Worker等待CPU较长',evidence_basis='target_feature',
        wait_cause_evidence={'code':'cpu_competition','threads':['Worker'],
            'competitors':[dict(thread='Busy',cpu_load=20)]})
    title=display_problem(problem)['title']
    assert '增加' not in title and '抢占' not in title and 'Busy' in title


