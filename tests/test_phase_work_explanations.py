from copy import deepcopy

from perfsage.analysis.phase_work import build_phase_work_references, phase_work_explanations
from perfsage.analysis.pipeline import frame_mechanism_results
from perfsage.analysis.explanations import append_explanations


def finding(identity, children, *, count=0, app='test.app', operation='scroll'):
    functions=[dict(id=1,name='performTraversals',thread_id=7,start_ns=0,end_ns=50_000_000,
                    complete=True,states_ns={'running':50_000_000})]
    stamp=0
    for index,(name,duration) in enumerate(children,2):
        functions.append(dict(id=index,parent_id=1,name=name,thread_id=7,start_ns=stamp,
            end_ns=stamp+duration,complete=True,marker_complete=True,states_ns={'running':duration}))
        stamp+=duration
    return dict(observation_id=identity,metric_id='metric-'+identity,metric_kind='jank',side='target',count=count,
        start_ns=0,end_ns=60_000_000,thread_id=7,
        scope=dict(platform='aosp',application=app,operation=operation),
        hypotheses=[dict(status='supported',mechanism='function_load',function='performTraversals',
            function_detail=dict(name='performTraversals',exclusive_running_ns=30_000_000,calls=1))],
        result=dict(functions=functions,states_ns={'running':60_000_000}))


def normals(children):
    return [finding('normal-%d' % i,children) for i in range(3)]


def test_weighted_count_and_time_choose_one_unusual_child_not_largest_common_work():
    references=normals([('commonHelper',20_000_000),('specialWork',1_000_000)])
    target=finding('target',[('commonHelper',22_000_000),('specialWork',3_000_000),
        ('specialWork',3_000_000),('specialWork',3_000_000)],count=1)
    before=deepcopy(target)
    causes=phase_work_explanations(target,build_phase_work_references(references))
    assert len(causes)==1
    detail=causes[0]['phase_work_detail']
    assert detail['function']=='specialWork' and detail['calls']==3
    assert detail['reference_mean_calls']==1 and detail['reference_mean_running_ns']==1_000_000
    assert detail['running_ns']==9_000_000 and detail['reference_frames']==3
    assert len(causes[0]['trace_markers'])==3
    assert causes[0]['explanation_of_primary']=='performTraversals'
    assert target==before
    primary=dict(root_cause='performTraversals高负载',root_cause_id='function_load',rank=1,
                 impact_duration_ms=30)
    output=append_explanations([primary],causes)
    assert output[0]==primary and output[1]['root_cause_id']=='phase_function_load'


def test_parent_nested_child_is_not_double_counted_and_outside_sibling_is_excluded():
    target=finding('target',[('wrapper',20_000_000),('specialWork',15_000_000)],count=1)
    child=target['result']['functions'][2]
    child.update(parent_id=2,start_ns=0,end_ns=15_000_000)
    outside=dict(child,id=4,parent_id=None,name='outside',start_ns=0,end_ns=45_000_000,
                 states_ns={'running':45_000_000})
    target['result']['functions'].append(outside)
    causes=phase_work_explanations(target,build_phase_work_references(normals([])))
    assert causes[0]['phase_work_detail']['function']=='specialWork'
    assert causes[0]['impact_duration_ms']==15


def test_reference_zero_means_complete_phase_without_child_and_scope_isolated():
    target=finding('target',[('specialWork',15_000_000)],count=1)
    refs=normals([])+[finding('wrong-app',[('specialWork',40_000_000)],app='other.app')]
    detail=phase_work_explanations(target,build_phase_work_references(refs))[0]['phase_work_detail']
    assert detail['reference_frames']==3 and detail['reference_mean_calls']==0
    refs=[finding('wrong-op%d' % i,[],operation='launch') for i in range(3)]
    assert phase_work_explanations(target,build_phase_work_references(refs))==[]


def test_insufficient_incomplete_duplicate_and_truncated_references_do_not_prove_typical_frames():
    target=finding('target',[('specialWork',15_000_000)],count=1)
    refs=normals([('specialWork',1_000_000)])
    assert phase_work_explanations(target,build_phase_work_references(refs[:2]))==[]
    assert phase_work_explanations(target,build_phase_work_references([refs[0]]*3))==[]
    refs[0]['result']['functions'][1]['complete']=False
    assert phase_work_explanations(target,build_phase_work_references(refs))==[]
    refs=normals([]);refs[0]['result']['functions_truncated']=True
    assert phase_work_explanations(target,build_phase_work_references(refs))==[]


def test_tiny_or_unchanged_work_and_non_common_primary_do_not_add_conclusion():
    refs=normals([('specialWork',15_000_000)])
    target=finding('target',[('specialWork',15_000_000)],count=1)
    assert phase_work_explanations(target,build_phase_work_references(refs))==[]
    target=finding('target',[('specialWork',200_000)],count=1)
    assert phase_work_explanations(target,build_phase_work_references(normals([])))==[]
    target=finding('target',[('specialWork',15_000_000)],count=1)
    target['hypotheses'][0]['function_detail']['name']='specificRoot'
    assert phase_work_explanations(target,build_phase_work_references(normals([])))==[]


def test_shared_pipeline_appends_without_changing_primary_and_uses_all_references():
    target=finding('target',[('specialWork',15_000_000)],count=1)
    first=deepcopy(target['hypotheses'][0])
    output=frame_mechanism_results([target]+normals([]),eligible_ids={'target'})['target']
    assert len([row for row in output if row['root_cause_id']=='phase_function_load'])==1
    assert target['hypotheses'][0]==first


def test_prepared_report_preserves_saved_phase_work_without_reinvestigation(tmp_path,monkeypatch):
    from test_vnext_frame_mechanisms import _result
    from perfsage.vnext.result_store import write_result, ResultReader
    from perfsage.vnext.frame_explanation_assets import prepare, asset_path
    from perfsage.vnext.external_report import project_report
    target=finding('target',[('specialWork',15_000_000)],count=1)
    target['native_frame_explanations']=[dict(root_cause_id='phase_function_load',
        root_cause='specialWork高负载',evidence='已保存的同阶段对照证据',impact_duration_ms=15,
        phase_work_detail=dict(reference_frames=3),supplementary=True)]
    data=_result(target);data['findings'].extend(normals([]))
    path=tmp_path/'analysis.json';write_result(path,data)
    original=path.read_bytes()
    from perfsage.analysis import pipeline
    def forbidden(*args,**kwargs):raise AssertionError('report recomputed phase-work evidence')
    monkeypatch.setattr(pipeline,'frame_mechanism_results',forbidden)
    prepare(path)
    saved=list(ResultReader(asset_path(path)).iter_findings())
    child=next(row for row in saved[0]['causes'] if row['root_cause_id']=='phase_function_load')
    assert child['phase_work_detail']['reference_frames']==3
    with project_report(path) as (report,_):
        roots=list(report['frame']['items'])[0]['target']['analysis_results']
        assert roots[0]['root_cause']=='performTraversals高负载'
        assert any(row['root_cause_id']=='phase_function_load' for row in roots[1:])
    assert path.read_bytes()==original


def test_constraints_and_other_thread_ancestry_do_not_promote_work():
    target=finding('target',[('specialWork',15_000_000)],count=1)
    reference=build_phase_work_references(normals([]))
    target['constraints']={'allowed_thread_ids':[8]}
    assert phase_work_explanations(target,reference)==[]
    target['constraints']={'exclude_mechanisms':['function_load']}
    assert phase_work_explanations(target,reference)==[]
    target['constraints']={};target['result']['functions'][1]['thread_id']=8
    assert phase_work_explanations(target,reference)==[]
