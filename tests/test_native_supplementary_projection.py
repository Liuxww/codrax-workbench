from copy import deepcopy
import hashlib

import pytest

from perfsage.vnext.native_supplementary_projection import append_native_supplementary


def finding():
    return dict(observation_id='frame-1',thread_id=100,start_ns=0,end_ns=100_000_000,
        hypotheses=[dict(mechanism='cpu_supply',status='supported'),
            dict(id='decision-json',mechanism='json_parse',status='supported',supplementary=True,
                 impact_ns=20_000_000,evidence=dict(markers=[dict(name='JSON.parse',thread_id=100,
                    start_ns=10_000_000,end_ns=30_000_000)])),
            dict(id='decision-gc',mechanism='gc_execution',status='supported',supplementary=True,
                 impact_ns=8_000_000,evidence={})])


def primary():
    return dict(root_cause='供给不足',root_cause_id='cpu_supply',rank=1,evidence='原始依据')


def test_saved_verdicts_append_without_reinvestigation_or_primary_mutation(monkeypatch):
    from perfsage import native_unit
    def forbidden(*args,**kwargs):raise AssertionError('projection must not investigate')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    monkeypatch.setattr(native_unit,'reduce',forbidden)
    raw=finding();before=deepcopy(raw);first=primary()
    rows=append_native_supplementary([first],raw)
    assert rows[0] is first and raw==before
    assert [row['root_cause_id'] for row in rows]==['cpu_supply','json_parse','gc_execution']
    assert rows[1]['root_cause']=='JSON解析耗时'
    assert rows[1]['impact_duration_ns']==20_000_000
    assert rows[1]['trace_markers']==raw['hypotheses'][1]['evidence']['markers']
    assert rows[1]['native_decision_id']=='decision-json'
    assert append_native_supplementary(rows,raw)==rows


@pytest.mark.parametrize('status',['insufficient','not_checked','counterevidence','not_applicable','candidate'])
def test_non_supported_verdict_does_not_become_confirmed(status):
    raw=finding();raw['hypotheses'][1]['status']=status;raw['hypotheses'][2]['status']=status
    first=dict(primary(),root_cause='原因未明确',root_cause_id='unknown')
    assert append_native_supplementary([first],raw)==[first]


def test_supplementary_identities_use_one_native_batch(monkeypatch):
    from perfsage.analysis import report_kernel
    identify=report_kernel.identify_conclusions
    sizes=[]
    def record(rows,context):
        sizes.append(len(rows))
        return identify(rows,context)
    monkeypatch.setattr(report_kernel,'identify_conclusions',record)
    raw=finding()
    raw['hypotheses'].append(deepcopy(raw['hypotheses'][1]))
    rows=append_native_supplementary([primary()],raw)
    assert sizes==[4]
    assert [r['rank'] for r in rows]==[1,2,3]
    assert [r['root_cause_id'] for r in rows]==['cpu_supply','json_parse','gc_execution']


def test_public_registry_labels_duplicates_and_llm_candidates():
    raw=finding()
    raw['hypotheses']+=[deepcopy(raw['hypotheses'][1]),
        dict(mechanism='oh_ui_layout_execution',status='supported',supplementary=True,
             impact_ns=5_000_000),
        dict(mechanism='shader_compile',status='supported',source='llm',supplementary=True,
             impact_ns=30_000_000)]
    rows=append_native_supplementary([primary()],raw)
    assert [row['root_cause_id'] for row in rows].count('json_parse')==1
    assert not any(row['root_cause_id']=='shader_compile' for row in rows)
    assert next(row for row in rows if row['root_cause_id']=='oh_ui_layout_execution')['root_cause']!='原因待确认'


def test_native_abi_supplement_reaches_direct_and_saved_reports(tmp_path,monkeypatch):
    from test_native_frame_report_parity import execute
    from test_native_parallel_1_sources_scopes import _source
    from perfsage.vnext.legacy_report_adapter import adapt
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.external_report import project_report
    from perfsage import native_unit
    trace=tmp_path/'supplement.ftrace'
    trace.write_text(''.join('com.example.app-100 (100) [000] .... %.9f: %s\n'%(stamp,event) for stamp,event in [
        (.99,'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120'),
        (.999,'print: B|100|Choreographer#doFrame 41'),(1,'print: E'),
        (1,'print: B|100|Choreographer#doFrame 42'),
        (1.001,'print: B|100|JSON.parse'),(1.07,'print: E'),(1.1,'print: E'),
        (1.11,'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')]),encoding='utf-8')
    result=execute(tmp_path,[_source('supplement',trace,platform='aosp')],'guest')
    verdicts=[h for row in result['findings'] for h in row['hypotheses']
              if h.get('supplementary') and h.get('status')=='supported' and h.get('mechanism')=='json_parse']
    assert verdicts, 'actual C++ ABI must supply the supplementary verdict'
    before=deepcopy(result)
    report=adapt(result,explanation_source=lambda *args,**kwargs:{})
    frame=report['frame']['items'][0]
    assert any(row.get('native_decision_id')==verdicts[0]['id'] for row in frame['target']['analysis_results'])
    # Existing overview accounting is independent of appended display rows.
    stripped=deepcopy(result)
    for row in stripped['findings']:row['hypotheses']=[h for h in row['hypotheses'] if not h.get('supplementary')]
    old=adapt(stripped,explanation_source=lambda *args,**kwargs:{})
    assert old['overview']==report['overview']
    assert old['frame']['items'][0]['target']['analysis_results'][0]==frame['target']['analysis_results'][0]
    assert result==before
    path=tmp_path/'analysis.json';write_result(path,result)
    checksum=hashlib.sha256(path.read_bytes()).hexdigest()
    def reject_analysis(*args,**kwargs):
        raise AssertionError('saved report executed analysis')
    monkeypatch.setattr(native_unit,'execute',reject_analysis)
    prepare(path)
    for _ in range(2):
        with project_report(path) as (saved,_):
            rows=list(saved['frame']['items'])[0]['target']['analysis_results']
            assert sum(row.get('native_decision_id')==verdicts[0]['id'] for row in rows)==1
    assert hashlib.sha256(path.read_bytes()).hexdigest()==checksum
