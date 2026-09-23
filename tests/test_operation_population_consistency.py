from copy import deepcopy
import json
import pytest

from test_operation_first import dataset, prepared
from perfsage.case_scope_scan import scope_indexes, frame_presence_findings
from perfsage.operation_investigation import resource_steps, resource_findings
from perfsage.diagnosis_orchestrator import _frame_key
from perfsage.finding_links import organize_findings


def resource_data():
    data=prepared(dataset(count=20,janks=3))
    for row in data['baseline_frames']:
        row['operation_ordinal']=4
    observations=[]
    for side,value in [('target',50),('baseline',10)]:
        row=data[side+'_frames'][0]
        observations.append(dict(side=side,frame_key=_frame_key(row),available=['load'],
            values=[dict(kind='load',name='worker',value=value)]))
    return data,observations


def test_resource_and_frame_comparison_share_same_name_despite_ordinal_shift():
    data,obs=resource_data()
    groups=scope_indexes(data)
    key=next(iter(groups['target_frames']))
    assert len(groups['baseline_frames'][key])==20
    plans,audit=resource_steps(obs,data)
    assert len(plans)==1 and audit[0]['status']=='observed'
    assert plans[0]['evidence_plan']['fact_type']=='frame_call_tree'
    assert audit[0]['baseline']==10
    assert all(p['resource_evidence'][0]['target']==50 for p in plans)
    findings=resource_findings(audit)
    assert len(findings)==1 and organize_findings(findings)['problems']
    assert 'worker 等效大核负载增加 40.00 ms'==findings[0]['title']
    assert not findings[0]['root_causes'] and not findings[0]['resource_comparison']['causal_claim']


@pytest.mark.parametrize('field',['app_name','test_scene_name','test_scene_trial_id'])
def test_resources_do_not_borrow_other_scope(field):
    data,obs=resource_data()
    for row in data['baseline_frames']: row[field]='different'
    plans,audit=resource_steps(obs,data)
    assert not plans and audit[0]['baseline'] is None
    assert not resource_findings(audit)


@pytest.mark.parametrize('kind,target,baseline',[('io',6,2),('caller',50,10),('priority',0,80)])
def test_other_resources_reach_focus_with_target_baseline_values(kind,target,baseline):
    data,observations=resource_data()
    for row,value in zip(observations,(target,baseline)):
        row['available']=[kind]
        row['values']=[dict(kind=kind,name='object',value=value)]
    _,audit=resource_steps(observations,data)
    findings=resource_findings(audit)
    assert len(findings)==1 and organize_findings(findings)['problems']
    assert findings[0]['resource_comparison']['target']==target
    assert findings[0]['resource_comparison']['baseline']==baseline


def test_resource_impact_does_not_include_measured_target_below_baseline():
    data,observations=resource_data()
    for index,value in [(1,50),(2,1)]:
        observations.append(dict(side='target',frame_key=_frame_key(data['target_frames'][index]),
            available=['load'],values=[dict(kind='load',name='worker',value=value)]))
    _,audit=resource_steps(observations,data)
    item=resource_findings(audit)[0]
    assert item['impact']['affected_frames']==2
    assert _frame_key(data['target_frames'][2]) not in item['impact']['affected_frame_keys']


def test_resource_difference_reaches_analysis_findings_without_fabricating_a_root_cause(tmp_path):
    from perfsage.analysis_state import AnalysisState
    from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
    data,observations=resource_data()
    raw=dataset(count=20,janks=3)
    for table in raw['baseline'].values():
        for row in table: row['operation_ordinal']=4
    raw['system_observations']=observations
    result=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'state.db','test'),None).run(raw)
    item=next(p for p in organize_findings(result['problems'])['problems'] if p.get('resource_comparison'))
    assert item['resource_comparison']['baseline']==10
    assert item['result_type']=='phenomenon' and item['impact']['expected_benefit_frames'] is None


def test_single_operation_without_baseline_detected_even_if_other_operation_has_frames():
    data=prepared(dataset(count=20,janks=3))
    for row in data['baseline_frames']: row['atom_scene_operation']='other'
    findings=frame_presence_findings(data)
    assert len(findings)==1
    item=findings[0]
    assert item['observation_kind']=='baseline_no_frames'
    assert item['frame_presence_evidence']['target']==20
    assert item['frame_presence_evidence']['baseline']==0
    assert item['impact']['affected_frames']==3
    assert set(item['impact']['affected_frame_keys'])==data['target_jank_keys']
    assert organize_findings(findings)['problems']
    assert not item['root_causes'] and item['impact']['expected_benefit_frames'] is None


def test_target_catalog_without_frames_retains_absence_not_fake_target_frames():
    data=prepared(dataset(count=20,janks=3))
    data['target_operations']=[dict(data['target_frames'][0])]
    data['target_frames']=[]; data['target_jank']=[]; data['target_jank_keys']=set()
    item=frame_presence_findings(data)[0]
    assert item['observation_kind']=='target_no_frames'
    assert item['frame_presence_evidence']['target']==0
    assert item['frame_presence_evidence']['baseline']==20
    assert item['impact']['affected_frames']==0
    assert organize_findings([item])['problems']


def test_report_combines_same_named_operations_and_resources_with_different_indices(tmp_path,monkeypatch):
    from test_provider_v2 import Provider
    import perfsage.scoped_preview as preview
    p=Provider()
    rows=p.frames.iloc[:1].to_dict('records')
    raw={'target':dict(operations=p.operations.to_dict('records'),frames=rows,
                       jank=deepcopy(rows),events=[])}
    raw['baseline']=deepcopy(raw['target'])
    raw['baseline']['operations'][0]['operation_index']=4
    raw['baseline']['operations'][0]['operation_name']='different prefix&open'
    raw['baseline']['frames'][0]['trace_id']='b'
    raw['baseline']['jank']=[]
    observations=[dict(side=side,app='A',case='case',execution='one',operation=str(ordinal),
                       frame_key=('t' if side=='target' else 'b')+'::f0',values=[],available=[])
                  for side,ordinal in [('target',1),('baseline',4)]]
    captured=[]
    monkeypatch.setattr(preview,'system_tables',lambda observations:captured.append(observations) or '')
    preview.generate_scope_previews(tmp_path,raw_tables=raw,
        analysis_results=[dict(scope={'app_name':'A','test_scene_name':'case'},problems=[],system_observations=observations)])
    html=json.loads((tmp_path/'scope_fragments.json').read_text(encoding='utf-8'))['pages']['operation']
    assert html.count('<h2>open</h2>')==1
    assert 'data-toc-tail="open"' in html
    assert len(captured[-1])==2
    assert '<title>操作时长' in html


def test_whole_operation_timeline_fallback_keeps_baseline_visible():
    from test_operation_timeline import frame,event
    from perfsage.operation_timeline import build_trial,timeline
    t,b=[frame(8100,120,True)],[frame(100)]
    te,be=[event(8000)],[event(50),event(90)]
    window=build_trial(t,b,te,be)['windows'][0]
    assert not window['segment']['aligned']
    assert window['segment']['comparison_basis']=='whole_operation'
    assert len(window['baseline_rows'])==1
    html=timeline({'target':t,'baseline':b},{'target':te,'baseline':be})
    assert '基线整操作参照（非事件对齐）' in html
    assert '无可靠基线对齐' not in html
    assert html.count('class="timeline-frame"')>=2
