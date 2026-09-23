from copy import deepcopy
import json
import pytest

from perfsage.problem_history import ProblemHistory, snapshot_id
from perfsage.analysis_state import fingerprint, AnalysisState
from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
from perfsage.case_batch_report import render_batch_report


SIG=['call','main',['draw','measure']]


class Reader:
    def __init__(self, value=3000, count=3, complete=True):
        self.value,self.count,self.complete=value,count,complete
        self.calls=[]
    def _query(self, side, key, fact_type, data):
        self.calls.append((side,key,fact_type))
        return dict(status='available',complete=self.complete)
    def _features(self, fact):
        return {('call','main',('draw','measure')):(self.value,self.count)} if self.value else {}


def inputs():
    row=dict(app_name='app',test_scene_name='case',operation_ordinal=1,
             atom_scene_operation='open',operation_type='click',trace_path_id='t',function_name='f',
             test_scene_trial_id='one',function_cost=120)
    context={'target':dict(frames=[row],jank_frames=[row],operations=[],events=[])}
    data=dict(scope={'app_name':'app','test_scene_name':'case'},target_by_key={'t::f':row},
              target_jank_keys={'t::f'},matches={})
    problem=dict(problem_id='p',title='Repeated measure',result_type='phenomenon',scope=data['scope'],
                 evidence=[dict(frame_key='t::f',signature=SIG,value_us=3000)],impact={'affected_frames':1})
    return context,data,dict(mode='optimization',problems=[problem])


def seed(tmp_path):
    context,data,result=inputs()
    history=ProblemHistory(tmp_path/'history.db')
    archive=history.finish(history.prepare(context),context,data,Reader(),result)
    return context,data,result,archive['archive_id']


@pytest.mark.parametrize('value,complete,status',[(4000,True,'present'),(0,True,'not_observed'),(0,False,'unknown')])
def test_replay_not_dependent_on_current_discovery(tmp_path,value,complete,status):
    context,data,result,key=seed(tmp_path)
    history=ProblemHistory(tmp_path/'history.db',[key])
    result['problems']=[]  # historical issue is outside current TOP/discovery
    reader=Reader(value=value,complete=complete)
    output=history.finish(history.prepare(context),context,data,reader,result)
    row=output['tracking'][0]
    assert row['status']==status
    assert reader.calls==[('target','t::f','frame_call_tree')]
    assert row['impact']['expected_benefit_frames'] is None
    assert row['historical_affected_frames']==1


def test_deferred_feature_is_not_archived_as_an_executable_problem(tmp_path):
    context,data,result=inputs()
    result['problems'][0]['analysis_deferred']=True
    reader=Reader()
    history=ProblemHistory(tmp_path/'history.db')
    item=history._archive_problem(result['problems'][0],data,reader,'difference')
    assert item['predicate'] is None
    assert '暂未深入' in item['unavailable_reason']
    assert not reader.calls


def test_absent_operation_or_only_normal_frames_is_unknown(tmp_path):
    context,data,result,key=seed(tmp_path)
    history=ProblemHistory(tmp_path/'history.db',[key])
    data['target_jank_keys']=set()
    result['problems']=[]
    reader=Reader()
    row=history.finish(history.prepare(context),context,data,reader,result)['tracking'][0]
    assert row['status']=='unknown' and row['light_only_frame_count']==1
    assert reader.calls==[]


def test_selected_history_outside_current_scope_remains_visible(tmp_path):
    context,data,result,key=seed(tmp_path)
    h=ProblemHistory(tmp_path/'history.db',[key])
    assert h.unvisited([data['scope']])==[]
    pending=h.unvisited([dict(app_name='other',test_scene_name='case')])
    assert len(pending)==1 and pending[0]['status']=='unknown'


def test_distinct_path_cannot_match_by_title(tmp_path):
    context,data,result,key=seed(tmp_path)
    h=ProblemHistory(tmp_path/'history.db',[key])
    class OtherReader(Reader):
        def _features(self,fact):
            return {('call','main',('other','measure')):(9000,4)}
    row=h.finish(h.prepare(context),context,data,OtherReader(),dict(mode='optimization',problems=[]))['tracking'][0]
    assert row['status']=='not_observed'


def test_wait_predicate_replays_dependency_pair(tmp_path):
    context,data,result=inputs()
    result['problems'][0]['evidence'][0]['signature']=['wait','main','worker']
    class WaitReader(Reader):
        def _features(self,fact): return {('wait','main','worker'):(self.value,1)}
    h=ProblemHistory(tmp_path/'history.db')
    key=h.finish(h.prepare(context),context,data,WaitReader(),result)['archive_id']
    h=ProblemHistory(tmp_path/'history.db',[key])
    r=WaitReader()
    row=h.finish(h.prepare(context),context,data,r,dict(mode='optimization',problems=[]))['tracking'][0]
    assert row['status']=='present' and r.calls[0][2]=='frame_wakeup_tree'


def test_unsupported_history_is_not_dropped_or_made_resolved(tmp_path):
    context,data,result=inputs()
    result['problems'][0]['evidence']=[]
    h=ProblemHistory(tmp_path/'history.db')
    key=h.finish(h.prepare(context),context,data,Reader(),result)['archive_id']
    h=ProblemHistory(tmp_path/'history.db',[key])
    row=h.finish(h.prepare(context),context,data,Reader(),dict(mode='optimization',problems=[]))['tracking'][0]
    assert row['status']=='unknown' and row['reason']


def test_exact_baseline_cache_identity_and_manual_selection(tmp_path):
    context,data,result,key=seed(tmp_path)
    h=ProblemHistory(tmp_path/'history.db')
    current=deepcopy(context)
    current['baseline']=deepcopy(context['target'])
    assert h.prepare(current)['archives'][0]['archive_id']==key
    current['baseline']['frames'][0]['function_cost']=121
    assert not h.prepare(current)['archives']
    with pytest.raises(ValueError,match='not found'):
        ProblemHistory(tmp_path/'history.db',['missing'])
    assert snapshot_id(context['target'])==snapshot_id(deepcopy(context['target']))


def test_difference_replay_uses_old_reference_not_new_difference(tmp_path):
    context,data,result=inputs()
    data['matches']={'t::f':{'baseline_frame_key':'b::f'}}
    result['mode']='difference'
    h=ProblemHistory(tmp_path/'history.db')
    key=h.finish(h.prepare(context),context,data,Reader(value=500),result)['archive_id']
    h=ProblemHistory(tmp_path/'history.db',[key])
    # Even without a new match or a new difference finding, old +100us predicate is checked.
    data['matches']={}
    row=h.finish(h.prepare(context),context,data,Reader(value=700),dict(mode='difference',problems=[]))['tracking'][0]
    assert row['status']=='present' and row['predicate']['reference_max_us']==500


def test_real_analyzer_history_replay_and_report(tmp_path):
    from test_unified_case_analysis import workload_context
    from examples.progressive_trace_provider import DemoProgressiveTraceProvider
    context=workload_context()
    h=ProblemHistory(tmp_path/'history.db')
    first=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'state.db','old'),
        DemoProgressiveTraceProvider(context),problem_history=h,focus_policy={'enabled':False}).run(context)
    key=first['problem_history']['archive_id']
    assert first['problems']
    second=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'state.db','new'),
        DemoProgressiveTraceProvider(context),problem_history=ProblemHistory(tmp_path/'history.db',[key])).run(context)
    assert len(second['problem_history']['tracking'])==len(first['problems'])
    assert any(r['status']=='present' for r in second['problem_history']['tracking'])
    html=render_batch_report({'total_cases':1},[('case',second)])
    assert '历史问题跟踪' in html and '仍存在（同一特征）' in html
    assert '历史问题核查结果（条）' in html
