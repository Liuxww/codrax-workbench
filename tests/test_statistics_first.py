from copy import deepcopy
import logging

import pytest
from perfsage.analysis_state import AnalysisState
from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
from perfsage.scoped_preview import evidence_tables
from perfsage.scope_evidence import evidence_metrics
from perfsage.finding_links import organize_findings,aggregate_scope_findings
from test_operation_first import dataset,Recording


def data_for_work(janks=6):
    data=dataset(count=20,janks=janks)
    for side in ('target','baseline'):
        for table in ('frames','jank_frames'):
            for row in data[side][table]: row['rt_running_time']=0
    return data


class Statistics:
    def __init__(self, function=None, blocking=None, failed=()):
        self.function=function or [dict(function_name='bindRows',cnt=6,running_time=85,total_time=85)]
        self.blocking=blocking or [dict(thread_name='Loader',cost=100,running_time=100,
            runnable_time=0,sleep_time=0,d_time=0,io_time=0,cnt=1)]
        self.failed=set(failed); self.calls=[]

    def load(self,side,frame_keys,field,rows):
        self.calls.append((field,side,[k['function_name'] for k in frame_keys]))
        return [dict(frame_key=key,status='error' if key['function_name'] in self.failed else 'available',
            **{field:[] if key['function_name'] in self.failed else deepcopy(rows)}) for key in frame_keys]

    def load_frame_function_stats(self,*,side,frame_keys):
        return self.load(side,frame_keys,'frame_func_info',self.function)

    def load_frame_blocking_stats(self,*,side,frame_keys):
        return self.load(side,frame_keys,'blocking_threads',self.blocking)


def run(tmp_path,data,stats):
    provider=Recording(data)
    analyzer=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'state.db','statistics-first'),provider,
        function_statistics_provider=stats,blocking_statistics_provider=stats)
    return analyzer,provider,analyzer.run(data)


def test_existing_function_statistics_suppress_all_tree_queries_and_keep_exact_impact(tmp_path,caplog):
    data=data_for_work(); stats=Statistics()
    with caplog.at_level(logging.INFO,logger='perfsage.pipeline'):
        analyzer,trace,result=run(tmp_path,data,stats)
    assert not trace.calls and result['trace_query_count']==0
    assert stats.calls==[('frame_func_info','target',['frame-'+str(i) for i in range(6)]),
                         ('frame_func_info','baseline',['frame-0','frame-10','frame-19'])]
    findings=organize_findings(result['problems'])['problems']
    assert len(findings)==1 and 'bindRows' in findings[0]['title']
    item=findings[0]
    assert item['impact']['affected_frames']==6 and item['impact']['expected_benefit_frames'] is None
    assert item['result_type']=='phenomenon' and not item['statistics_evidence']['causal_claim']
    assert len(result['frame_plan'])==6
    assert {p['route'] for p in result['frame_plan']}=={'deterministic_check'}
    assert result['reference_comparison']['requested_frames']==0
    assert result['frame_matching']['requested_frames']==6  # lightweight matching, still zero Trace calls
    assert all(plan['matching'] is not None for plan in result['frame_plan'])
    assert len(result['statistics_assessment']['closed_requests'])==6
    assert 'avoided_tree_requests=6' in caplog.text
    nodes=[e['node'] for e in result['analysis_trace'] if e.get('stage')=='analysis_task_graph']
    assert nodes.index('load_existing_statistics')<nodes.index('assess_existing_statistics')<nodes.index('verify_scope')
    assert evidence_metrics(item)[0]['target']==85
    assert '函数调用次数' in evidence_tables(item,'difference')
    assert 'bindRows' in evidence_tables(item,'difference')
    before=deepcopy(result['problems']); stats.calls.clear()
    assert analyzer.run(data)['problems']==before
    assert not stats.calls and not trace.calls


def test_partial_statistics_only_unexplained_frames_request_trees_and_failures_retry(tmp_path):
    data=data_for_work(); stats=Statistics(failed={'frame-2'})
    analyzer,trace,result=run(tmp_path,data,stats)
    assert {key for side,key,_ in trace.calls if side=='target'}=={'target::frame-2'}
    item=next(p for p in result['problems'] if p.get('statistics_evidence'))
    assert item['impact']['affected_frames']==5
    assert item['verification']['unknown_frame_keys']==['target::frame-2']
    assert not item['verification']['complete']
    assert {d['reason'] for d in result['statistics_assessment']['decisions']}=={'statistics_error','function_running_accounts_for_work'}
    stats.failed.clear(); stats.calls.clear(); trace.calls.clear()
    updated=analyzer.run(data)
    assert stats.calls==[('frame_func_info','target',['frame-2'])]
    assert not trace.calls
    assert next(p for p in updated['problems'] if p.get('statistics_evidence'))['impact']['affected_frames']==6


@pytest.mark.parametrize('function,reason',[
    ([dict(function_name='doFrame',total_time=85,running_time=85)],'function_does_not_explain_running'),
    ([dict(function_name='bindRows',total_time=85,running_time=45)],'function_does_not_explain_running'),
    ([dict(function_name='bindRows',total_time=200,running_time=200)],'function_does_not_explain_running'),
    ([dict(function_name=n,total_time=85,running_time=85) for n in ('parent','child')],'function_attribution_ambiguous'),
])
def test_generic_ambiguous_or_unexplained_function_work_still_deepens(tmp_path,function,reason):
    _,trace,result=run(tmp_path,data_for_work(3),Statistics(function=function))
    assert trace.calls and not any(p.get('statistics_evidence') for p in result['problems'])
    assert all(d['reason']==reason for d in result['statistics_assessment']['decisions'])


def wait_data():
    data=data_for_work(3)
    for table in ('frames','jank_frames'):
        for row in data['target'][table]:
            row.update(running_time=0,sleep_time=100,rt_sleep_time=0)
    return data


@pytest.mark.parametrize('io',[False,True])
def test_blocker_statistics_explain_running_or_io_without_inventing_wakeup_edges(tmp_path,io):
    stats=Statistics()
    if io: stats.blocking[0].update(running_time=0,io_time=100,d_time=100)
    _,trace,result=run(tmp_path,wait_data(),stats)
    assert not trace.calls
    item=next(p for p in result['problems'] if p.get('statistics_evidence'))
    assert item['statistics_evidence']['kind']==('blocker_io' if io else 'blocker_running')
    assert 'Loader' in item['title'] and '阻塞统计' in item['title']
    assert item['impact']['affected_frames']==3 and item['impact']['expected_benefit_frames'] is None
    assert '阻塞次数' in evidence_tables(item,'difference')


def test_other_unexplained_directions_on_same_frame_are_not_suppressed(tmp_path):
    data=data_for_work(3)
    for table in ('frames','jank_frames'):
        for row in data['target'][table]: row['runnable_time']=30
    _,trace,result=run(tmp_path,data,Statistics())
    target_calls=[fact for side,_,fact in trace.calls if side=='target']
    assert target_calls and set(target_calls)=={'frame_wakeup_tree'}
    assert any(p.get('statistics_evidence') for p in result['problems'])
    assert any(d['reason']=='relationship_or_timing_evidence_required' for d in result['statistics_assessment']['decisions'])


def test_blocker_runnable_is_not_explained_just_because_other_threads_are_busy(tmp_path):
    stats=Statistics(); stats.blocking[0].update(running_time=0,runnable_time=100)
    data=wait_data()
    data['system_observations']=[dict(side='target',frame_key='target::frame-'+str(i),
        available=['load'],values=[dict(kind='load',name='Other / Busy',value=120)]) for i in range(3)]
    _,trace,result=run(tmp_path,data,stats)
    assert trace.calls
    assert not result['statistics_assessment']['closed_requests']
    assert not any(p.get('statistics_evidence') for p in result['problems'])


def test_unanswered_resource_relationship_keeps_the_same_tree_request_open(tmp_path):
    data=data_for_work(3)
    data['system_observations']=[dict(side=side,frame_key=side+'::frame-'+str(i),
        available=['caller'],values=[dict(kind='caller',name='service.request',value=value)])
        for side,value in [('target',30),('baseline',2)] for i in range(3)]
    _,trace,result=run(tmp_path,data,Statistics())
    assert any(p.get('statistics_evidence') for p in result['problems'])
    assert not result['statistics_assessment']['closed_requests']
    assert {fact for side,_,fact in trace.calls if side=='target'}=={'frame_call_tree','frame_wakeup_tree'}


def test_merged_statistical_findings_recalculate_range(tmp_path):
    _,_,result=run(tmp_path,data_for_work(3),Statistics())
    first=next(p for p in result['problems'] if p.get('statistics_evidence'))
    second=deepcopy(first); second['problem_id']='other'; second['scope']['operation_ordinal']='2'
    for e in second['evidence']:
        e['frame_key']+='-other'; e['statistic']['value_ms']=95
    second['impact']['affected_frame_keys']=[e['frame_key'] for e in second['evidence']]
    merged=aggregate_scope_findings([first,second],'application')
    assert len(merged)==1 and merged[0]['impact']['affected_frames']==6
    assert '85～95 ms' in merged[0]['title']
