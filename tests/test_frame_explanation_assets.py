from copy import deepcopy
import shutil
import pytest
from perfsage.vnext.frame_explanation_assets import prepare,asset_path,open_asset
from perfsage.vnext.result_store import ResultReader,write_result
from perfsage.vnext.external_report import project_report
from test_report_adapter_contracts import input_cases


def test_prepared_report_does_not_call_analysis_or_history(tmp_path,monkeypatch):
    from perfsage.analysis import pipeline,mechanisms
    from perfsage.frame_marker_statistics import FrameMarkerStatistics
    value=deepcopy(input_cases()['chart/aosp']);path=tmp_path/'analysis.json'
    write_result(path,value);original=path.read_bytes();prepare(path)
    def forbidden(*args,**kwargs):raise AssertionError('rendering invoked analysis')
    monkeypatch.setattr(pipeline,'frame_mechanism_results',forbidden)
    monkeypatch.setattr(mechanisms,'build_frame_mechanism_context',forbidden)
    monkeypatch.setattr(FrameMarkerStatistics,'snapshot_applications',forbidden)
    prepare(path) # Same generation must also avoid analysis.
    for _ in range(2):
        with project_report(path) as (data,_):assert list(data['frame']['items'])
    assert path.read_bytes()==original


def test_changed_results_are_rejected_until_application_prepares(tmp_path):
    value=deepcopy(input_cases()['chart/aosp']);path=tmp_path/'analysis.json'
    write_result(path,value);prepare(path)
    value['findings'][0]['top_function']='new generation'
    write_result(path,value)
    assert open_asset(ResultReader(path)) is None
    with pytest.raises(ValueError,match='must be prepared'):
        with project_report(path):pass
    prepare(path)
    assert open_asset(ResultReader(path)) is not None


def test_content_bound_snapshot_can_be_relocated_without_investigation(tmp_path,monkeypatch):
    from perfsage.analysis import pipeline
    path=tmp_path/'analysis.json';write_result(path,input_cases()['comparison']);prepare(path)
    destination=tmp_path/'archive';destination.mkdir()
    shutil.copyfile(path,destination/path.name)
    shutil.copyfile(asset_path(path),asset_path(destination/path.name))
    def forbidden(*args,**kwargs):raise AssertionError('relocated result was investigated again')
    monkeypatch.setattr(pipeline,'frame_mechanism_results',forbidden)
    assert open_asset(ResultReader(destination/path.name)) is not None
    prepare(destination/path.name)


def test_atomic_failure_preserves_previous_snapshot(tmp_path,monkeypatch):
    from perfsage.analysis import pipeline
    path=tmp_path/'analysis.json';value=deepcopy(input_cases()['chart/aosp'])
    write_result(path,value);prepare(path);original=asset_path(path).read_bytes()
    value['findings'][0]['top_function']='replacement';write_result(path,value)
    def broken(*args,**kwargs):raise RuntimeError('investigation failure')
    monkeypatch.setattr(pipeline,'frame_mechanism_results',broken)
    with pytest.raises(RuntimeError,match='investigation failure'):prepare(path)
    assert asset_path(path).read_bytes()==original
    assert not asset_path(path).with_suffix('.json.tmp').exists()


def test_prepared_names_survive_unavailable_raw_trace(tmp_path,monkeypatch):
    from perfsage.vnext import trace_display_names
    from perfsage import trace_thread_names
    value=deepcopy(input_cases()['chart/aosp'])
    for row in value['findings']:
        row['scope']={'application':'<...>'}
        facts=row.get('result') or {};facts['process_name']=facts['thread_name']='<...>'
        for track in (facts.get('frame_trace_window') or {}).get('tracks') or []:track['thread_name']='<...>'
    def names(path,tids,*args):return {tid:'com.example.thread'+str(tid) for tid in tids}
    monkeypatch.setattr(trace_display_names,'recover_thread_names',names)
    monkeypatch.setattr(trace_thread_names,'recover_thread_names',names)
    path=tmp_path/'analysis.json';write_result(path,value);prepare(path)
    def forbidden(*args,**kwargs):raise AssertionError('report reopened original Trace for names')
    monkeypatch.setattr(trace_display_names,'recover_thread_names',forbidden)
    monkeypatch.setattr(trace_thread_names,'recover_thread_names',forbidden)
    with project_report(path) as (data,_):
        items=list(data['frame']['items'])
        assert items and items[0]['app_name'].startswith('com.example.thread')


def test_v1_snapshot_upgrade_preserves_decisions_without_analysis(tmp_path,monkeypatch):
    from perfsage.analysis import pipeline,mechanisms
    from perfsage.frame_marker_statistics import FrameMarkerStatistics
    path=tmp_path/'analysis.json';write_result(path,input_cases()['chart/aosp']);prepare(path)
    current=ResultReader(asset_path(path));header=current.read_metadata();rows=list(current.iter_findings())
    write_result(asset_path(path),dict(schema='codrax-frame-explanations/1',source_identity=header['source_identity'],
        source_sha256=header['source_sha256'],findings=rows))
    def forbidden(*args,**kwargs):raise AssertionError('name upgrade repeated analysis or history query')
    monkeypatch.setattr(pipeline,'frame_mechanism_results',forbidden)
    monkeypatch.setattr(mechanisms,'build_frame_mechanism_context',forbidden)
    monkeypatch.setattr(FrameMarkerStatistics,'snapshot_applications',forbidden)
    prepare(path)
    upgraded=ResultReader(asset_path(path))
    assert list(upgraded.iter_findings())==rows
    assert upgraded.read_metadata()['schema']=='codrax-frame-explanations/2'


def test_pending_names_cannot_redirect_snapshot_to_trace_directory(tmp_path,monkeypatch):
    from perfsage.vnext import trace_display_names
    from perfsage import trace_thread_names
    trace=tmp_path/'input.sys';trace.write_bytes(b'unchanged input')
    monkeypatch.setattr(trace_display_names,'pending_name_refs',lambda *args:{str(trace):[(7,{})]})
    monkeypatch.setattr(trace_thread_names,'recover_thread_names',lambda path,tids,*args:{tid:'worker' for tid in tids})
    path=tmp_path/'analysis.json';write_result(path,input_cases()['chart/aosp'])
    assert prepare(path)==asset_path(path)
    assert asset_path(path).is_file() and not asset_path(trace).exists()
    assert trace.read_bytes()==b'unchanged input'


def test_duplicate_identity_collects_names_from_each_physical_record(tmp_path,monkeypatch):
    from perfsage.vnext import legacy_report_adapter
    from perfsage import trace_thread_names
    value=deepcopy(input_cases()['chart/aosp']);first=value['findings'][0]
    second=deepcopy(first);second['thread_id']=77;value['findings'].append(second)
    def frames(findings,*args):
        return [dict(frame_key=row['observation_id'],target={'analysis_results':[]},
            trace_evidence={'target':{'tracks':[dict(thread_key=str(row['thread_id']),thread_name='<...>')]}})
            for row in findings]
    monkeypatch.setattr(legacy_report_adapter,'_project_frames',frames)
    monkeypatch.setattr(trace_thread_names,'recover_thread_names',lambda path,tids,*args:{tid:'t'+str(tid) for tid in tids})
    path=tmp_path/'analysis.json';write_result(path,value);prepare(path)
    names=ResultReader(asset_path(path)).read_metadata()['thread_names']
    assert {tid for _,rows in names for tid,_ in rows}=={first['thread_id'],77}


@pytest.mark.parametrize('case',['chart/aosp','comparison'])
def test_name_preparation_reuses_decision_batch_facts(tmp_path,monkeypatch,case):
    from collections import Counter
    value=deepcopy(input_cases()[case]);path=tmp_path/'analysis.json'
    write_result(path,value);reads=[];original=ResultReader.finding_at
    def tracked(reader,position,*args,**kwargs):
        if reader.path==path:reads.append(position)
        return original(reader,position,*args,**kwargs)
    monkeypatch.setattr(ResultReader,'finding_at',tracked)
    prepare(path)
    members={identity for group in value.get('groups') or [] for identity in group.get('members') or []}
    positions={row['observation_id']:position for position,row in enumerate(value['findings'])}
    expected=Counter()
    for position,row in enumerate(value['findings']):
        if row.get('side')!='target' or row.get('metric_kind')!='jank' or row['observation_id'] not in members:continue
        expected[position]+=1
        baseline=(row.get('comparison') or {}).get('baseline_observation_id')
        if baseline in positions:expected[positions[baseline]]+=1
    assert expected and Counter(reads)==expected


def test_name_projection_failure_preserves_previous_asset_and_cleans_scratch(tmp_path,monkeypatch):
    from perfsage.vnext import legacy_report_adapter
    path=tmp_path/'analysis.json';value=deepcopy(input_cases()['chart/aosp'])
    write_result(path,value);prepare(path);original=asset_path(path).read_bytes()
    value['findings'][0]['top_function']='new generation';write_result(path,value)
    before={row.name for row in tmp_path.iterdir()}
    def broken(*args,**kwargs):raise RuntimeError('name projection failed')
    monkeypatch.setattr(legacy_report_adapter,'_project_frames',broken)
    with pytest.raises(RuntimeError,match='name projection failed'):prepare(path)
    assert asset_path(path).read_bytes()==original
    assert {row.name for row in tmp_path.iterdir()}==before


@pytest.mark.parametrize('case',['chart/aosp','comparison'])
def test_cohort_projection_retains_mechanisms_without_hydrating_unused_facts(tmp_path,monkeypatch,case):
    from perfsage.analysis import mechanisms
    from perfsage.vnext import frame_explanation_assets as module
    value=deepcopy(input_cases()[case]);path=tmp_path/'analysis.json'
    for row in value['findings']:
        row.setdefault('result',{})['unused_large_fact']=[{'padding':'x'*1000} for _ in range(100)]
    write_result(path,value)
    seen=[];hydrate=ResultReader._hydrate
    def tracked(reader,result,paths):
        if reader.path==path:seen.extend(paths)
        return hydrate(reader,result,paths)
    monkeypatch.setattr(ResultReader,'_hydrate',tracked)
    candidates={}
    expected=mechanisms.build_frame_mechanism_context(value['findings'],candidates)
    original=mechanisms.build_frame_mechanism_context;contexts=[]
    def context(rows,cache):
        rows=list(rows)
        assert all(set((row.get('result') or {}))<=set(module._COHORT_FIELDS) for row in rows)
        actual=original(rows,cache);assert actual==expected and cache==candidates
        contexts.append(actual)
        # This invocation must never decode an excluded pooled fact. Later
        # detailed batches still need all evidence and remain unrestricted.
        assert not any('unused_large_fact' in location for location in seen)
        return actual
    monkeypatch.setattr(mechanisms,'build_frame_mechanism_context',context)
    prepare(path)
    assert contexts
