from copy import deepcopy
import pytest
from perfsage.vnext.prepared_report_frames import PreparedReportFrames
from perfsage.vnext.frame_explanation_assets import prepare
from perfsage.vnext.external_report import project_report
from perfsage.vnext.result_store import ResultReader,write_result
from test_report_adapter_contracts import input_cases


def materialized(data):
    if isinstance(data,dict):return {key:materialized(value) for key,value in data.items()}
    if isinstance(data,(list,tuple)):return [materialized(value) for value in data]
    return data


@pytest.mark.parametrize('case',list(input_cases()))
def test_prepared_display_handoff_matches_complete_report_and_does_not_reproject(tmp_path,monkeypatch,case):
    from perfsage.vnext import legacy_report_adapter
    value=deepcopy(input_cases()[case]);path=tmp_path/'analysis.json'
    write_result(path,value);original=path.read_bytes()
    with PreparedReportFrames(tmp_path) as frames:
        prepare(path,frame_rows=frames)
        with project_report(path) as (data,_):expected=materialized(data)
        def forbidden(*args,**kwargs):raise AssertionError('prepared frames reprojected')
        monkeypatch.setattr(legacy_report_adapter,'_project_frames',forbidden)
        with project_report(path,frame_rows=frames) as (data,_):assert materialized(data)==expected
    assert path.read_bytes()==original


def test_duplicate_identity_keeps_physical_frame_order(tmp_path,monkeypatch):
    from perfsage.vnext import legacy_report_adapter
    value=deepcopy(input_cases()['chart/aosp']);first=value['findings'][0]
    second=deepcopy(first);second['thread_id']=77;value['findings'].append(second)
    def projected(findings,*args):
        return [dict(frame_key=row['observation_id'],target={'analysis_results':[]},
            trace_evidence={'target':{'tracks':[dict(thread_key=str(row['thread_id']),thread_name='t'+str(row['thread_id']))]}})
            for row in findings]
    monkeypatch.setattr(legacy_report_adapter,'_project_frames',projected)
    path=tmp_path/'analysis.json';write_result(path,value)
    with PreparedReportFrames(tmp_path) as frames:
        prepare(path,frame_rows=frames)
        with project_report(path) as (data,_):expected=materialized(data)
        with project_report(path,frame_rows=frames) as (data,_):assert materialized(data)==expected
        assert len(frames.positions)==2


def test_sealing_generation_validation_and_close(tmp_path):
    with PreparedReportFrames(tmp_path) as frames:
        frames.add(1,[{'value':3}])
        with pytest.raises(ValueError,match='duplicate'):frames.add(1,[])
        frames.bind((1,2,3))
        assert frames.get(1,(1,2,3))==[{'value':3}] and frames.get(2,(1,2,3)) is None
        with pytest.raises(ValueError,match='changed'):frames.get(1,(1,2,4))
        with pytest.raises(ValueError,match='sealed'):frames.add(2,[])
        with pytest.raises(ValueError,match='already bound'):frames.bind((1,2,4))
    assert frames.rows._file.closed


def test_cached_asset_does_not_recompute_to_fill_handoff(tmp_path,monkeypatch):
    from perfsage.vnext import legacy_report_adapter
    path=tmp_path/'analysis.json';write_result(path,input_cases()['chart/aosp']);prepare(path)
    def forbidden(*args,**kwargs):raise AssertionError('cached preparation projected again')
    monkeypatch.setattr(legacy_report_adapter,'_project_frames',forbidden)
    with PreparedReportFrames(tmp_path) as frames:
        prepare(path,frame_rows=frames)
        assert frames.identity is None and not frames.positions


@pytest.mark.parametrize('basis',[None,'displayed_first_conclusion'])
def test_prepared_native_problem_overview_keeps_saved_names_counts_and_order(tmp_path,monkeypatch,basis):
    from perfsage.vnext import legacy_report_adapter
    from test_vnext_single_dataset_report import _result
    value=_result()
    value['problem_aggregation_version']='supported-mechanism-overview/1'
    if basis is not None:value['overview_conclusion_basis']=basis
    value['analysis_mode']='comparison'
    value['comparison_contract']={'method':'raw_counts_only','matched_pairs':[],
        'reasons':['trusted_pairing_unavailable']}
    for index,row in enumerate(value['findings']):
        row['thread_id']=10;row['source_id']='source-'+str(index)
        row['scope'].update(test_case='case-'+str(index),operation='scroll')
        row['hypotheses']=[dict(status='supported',mechanism='function_load',
            function='Work'+str(index),impact_duration_ns=(20+index*10)*1_000_000)]
    value['groups']=[dict(id='saved',status='supported',mechanism='function_load',
        members=[row['observation_id'] for row in value['findings']],affected_metric_count=2)]
    original=deepcopy(value);path=tmp_path/'analysis.json';write_result(path,value)
    serialized=path.read_bytes()
    with PreparedReportFrames(tmp_path) as frames:
        prepare(path,frame_rows=frames)
        assert frames.identity is not None
        with project_report(path) as (report,_):expected=materialized(report)
        def forbidden(*args,**kwargs):raise AssertionError('prepared frames reprojected')
        monkeypatch.setattr(legacy_report_adapter,'_project_frames',forbidden)
        with project_report(path,frame_rows=frames) as (report,_):actual=materialized(report)
    assert actual==expected
    issues=actual['overview']['core_issues']
    assert [row['root_cause'] for row in issues]==['Work0高负载','Work1高负载']
    assert [row['affected_frames'] for row in issues]==[1,1]
    assert [row['measured_impact_ms'] for row in issues]==[20,30]
    assert actual['comparison_audit']['method']=='raw_counts_only'
    assert [f['target']['analysis_results'][0]['root_cause'] for f in actual['frame']['items']]==[
        'Work0高负载','Work1高负载']
    assert path.read_bytes()==serialized and value==original
