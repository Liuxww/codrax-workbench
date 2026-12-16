"""Guest radar janks use the same native supplements and saved frame projection."""
from copy import deepcopy
import hashlib
import json

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_cleanup_matching_sync import frame, write_trace
from test_native_parallel_1_sources_scopes import _config, _source


def radar_request(tmp_path, *, baseline_count=8, frames=1, aligned=False):
    sources=[]; operations=[]
    for side in ('target','baseline'):
        count=8 if side=='target' else baseline_count
        path=tmp_path/(side+'.ftrace')
        records=[frame(42+i,1+i*.3,.128,('jank_event_sync: jank_frames='+str(count),))
                 for i in range(frames)]
        if aligned:
            records.insert(0, frame(41,.95,.001,('ActivityResume',)))
        calls=[(100,'JSON.parse',1.01+i*.3,1.08+i*.3) for i in range(frames)]
        write_trace(path,records,calls)
        source=_source(side,path,side=side,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                       test_case_name='case',test_case_execution_id='A')
        sources.append(source)
        operations.append(dict(source_id=side,side=side,application_name='com.example.app',
            test_case_name='case',test_case_execution_id='A',operation_index=1,operation_name='open',
            start_us=800000,end_us=int((2+frames*.3)*1e6),time_domain='trace'))
    config=_config('jank_event_sync');config['frame_platform']='guest'
    manifest=dict(run_id='baseline-radar-parity',config=config,sources=sources,metrics=[],
                  local_scopes=operations,comparison_context={})
    request=_request(manifest,'parity','parity',native_unit.implementation_identity())
    request['input_assets']=[dict(s,cache_directory=str(tmp_path/'facts'/s['source_id'])) for s in sources]
    return request


def test_native_radar_supplements_and_standalone_root_use_shared_logic(tmp_path):
    request=radar_request(tmp_path)
    outcome=native_unit.execute(request)
    findings=outcome['analysis']['findings']
    sides={s:next(r for r in findings if r['side']==s and r['metric_kind']=='jank')
           for s in ('target','baseline')}
    target,baseline=(sides[s] for s in ('target','baseline'))
    def causes(row):
        return [(c['root_cause_id'],c.get('impact_duration_ms'),c.get('impact_admission'))
                for c in row.get('native_frame_explanations',[])]
    assert causes(target), 'fixture must exercise the actual native supplementary producer'
    assert causes(baseline)==causes(target)
    assert ('json_parse',70.0,'admitted') in causes(baseline)
    # Existing target roots may consume comparison controls. Preserve that
    # primary; compare the baseline's own root with standalone target analysis.
    standalone=deepcopy(request)
    standalone['manifest']['sources']=[dict(request['manifest']['sources'][1],side='target')]
    standalone['manifest']['local_scopes']=[dict(request['manifest']['local_scopes'][1],side='target')]
    standalone['input_assets']=[dict(request['input_assets'][1],side='target')]
    own=native_unit.execute(standalone)['analysis']['findings'][0]
    assert baseline['hypotheses'][0]['mechanism']==own['hypotheses'][0]['mechanism']
    assert baseline['start_ns']==target['start_ns'] and baseline['end_ns']==target['end_ns']
    matching=outcome['analysis']['comparison_contract']['frame_matching']['rows']
    assert any(r['status']=='baseline_jank' for r in matching)
    investigation=target['comparison']['investigation']
    assert investigation['status']=='baseline_jank_not_compared'
    assert not investigation['causes']


def test_baseline_projection_reused_without_sharing_mutable_causes(monkeypatch):
    from perfsage.vnext import legacy_report_adapter as adapter
    from test_report_io_projection import finding
    baseline=dict(finding('/data/base.db'),observation_id='base',side='baseline',count=1)
    targets=[dict(finding(),observation_id=name,comparison=dict(
        baseline_observation_id='base',frame_match_status='baseline_jank')) for name in ('a','b')]
    by_id={row['observation_id']:row for row in [*targets,baseline]}
    calls=[]
    original=adapter.independent_frame_page
    def counted(row,*args):
        calls.append(row['observation_id'])
        return original(row,*args)
    monkeypatch.setattr(adapter,'independent_frame_page',counted)
    pages={}
    pairs=adapter._project_frames(targets,by_id,{'a','b'},dict(has_baseline=True),{},{},{},baseline_pages=pages)
    assert calls==['base']
    causes=pages['base']['target']['analysis_results']
    assert pairs[0]['baseline']['analysis_results']==pairs[1]['baseline']['analysis_results']==causes
    pairs[0]['baseline']['analysis_results'][0]['evidence']='pair edit'
    assert pairs[1]['baseline']['analysis_results']==causes
    assert causes[0]['evidence']!='pair edit'


def test_paired_and_independent_baseline_keep_io_and_same_evidence(tmp_path):
    from perfsage.vnext.frame_card_records import _baseline_page
    from perfsage.vnext.legacy_report_adapter import _project_frames
    from test_report_io_projection import finding
    target=finding('/data/target.db')
    baseline=finding('/data/baseline.db')
    baseline.update(observation_id='base',side='baseline',count=1)
    reference=dict(baseline,observation_id='ref',metric_kind='jank_reference',kernel_wait_context={})
    target['comparison']=dict(baseline_observation_id='ref',frame_match_status='baseline_jank')
    before=deepcopy([target,baseline])
    profile=dict(has_baseline=True)
    pair=_project_frames([target],{'one':target,'base':baseline,'ref':reference},{'one'},profile,{},{},{})[0]
    independent=_baseline_page(baseline,profile,{}, {})
    assert pair['baseline']['analysis_results']==independent['target']['analysis_results']
    cause=pair['baseline']['analysis_results'][0]
    assert cause['io_detail']['file']=='/data/baseline.db'
    assert cause['io_objects']==independent['target']['analysis_results'][0]['io_objects']
    assert pair['target']['analysis_results'][0]['io_detail']['file']=='/data/target.db'
    assert [target,baseline]==before


@pytest.mark.parametrize('partial',[False,True])
def test_radar_cards_survive_completed_frame_resume(tmp_path,partial):
    from contextlib import nullcontext
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_records import prepare
    request=radar_request(tmp_path)
    request.update(output_profile='report',final_frame_results=True,frame_cards_only=True)
    first=prepare(native_unit.execute(request),request['manifest'])
    cards={r['side']:r['frame_card'] for r in first['analysis']['findings'] if r['metric_kind']=='jank'}
    def measured(card):
        return [(r['root_cause_id'],r.get('impact_duration_ns',round(r.get('impact_duration_ms',0)*1e6)))
                for r in card['target']['analysis_results']]
    assert measured(cards['target'])==measured(cards['baseline'])==[('json_parse',70_000_000)]
    assert cards['target']['baseline']['analysis_results']==cards['baseline']['target']['analysis_results']
    assert cards['target']['trace_evidence']['baseline']==cards['baseline']['trace_evidence']['target']
    completed_frames.save(tmp_path,request,first,nullcontext,lambda:False)
    _,tokens=completed_frames.load(tmp_path,request)
    if partial:tokens=[r for r in tokens if r['side']=='baseline']
    replay=prepare(native_unit.execute(dict(request,completed_frame_results=tokens)),request['manifest'])
    # SQLite/JSON serializes interval tuples as arrays.
    assert json.loads(json.dumps(replay['analysis']['findings']))==json.loads(json.dumps(first['analysis']['findings']))


def test_deep_reference_only_radar_baseline_has_no_supplements(tmp_path):
    outcome=native_unit.execute(radar_request(tmp_path,baseline_count=2))
    rows=outcome['analysis']['findings']
    assert not any(r['side']=='baseline' and r['metric_kind']=='jank' for r in rows)
    match,=outcome['analysis']['comparison_contract']['frame_matching']['rows']
    assert match['status']=='baseline_normal' and match['correspondence_use']=='reference_only'
    by_id={r['observation_id']:r for r in rows}
    baseline=by_id[match['baseline_observation_id']]
    assert baseline['metric_kind']=='jank_reference' and baseline['count']==0
    assert baseline['analysis_depth']=='deep' and not baseline.get('target_jank_frame')
    assert not baseline.get('native_frame_explanations')
    assert any(c['root_cause_id']=='json_parse'
               for c in by_id[match['target_observation_id']]['native_frame_explanations'])


def test_confirmed_normal_baseline_keeps_its_supplement_in_saved_report(tmp_path):
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.external_report import project_report
    request=radar_request(tmp_path,baseline_count=2,aligned=True)
    analysis=native_unit.execute(request)['analysis']
    match,=analysis['comparison_contract']['frame_matching']['rows']
    assert match['correspondence_use']=='matched' and match['status']=='baseline_normal'
    reference,=[r for r in analysis['findings'] if r['observation_id']==match['baseline_observation_id']]
    assert reference['count']==0 and reference['side']=='baseline'
    cause,=[c for c in reference['native_frame_explanations'] if c['root_cause_id']=='json_parse']
    assert cause['impact_duration_ms']==70
    path=tmp_path/'analysis.json'
    write_result(path,trace_result(analysis,request['manifest']))
    prepare(path)
    with project_report(path) as (report,_):
        baseline=report['frame']['items'][0]['baseline']
        assert baseline['frame_status']=='normal'
        assert any(c.get('root_cause_id')=='json_parse' and c.get('impact_duration_ms')==70
                   for row in baseline['analysis_results'] for c in [row,*row.get('merged_explanations',[])])


def test_exact_baseline_binding_rejects_other_sources_ranges_and_ambiguity():
    from perfsage.vnext.paired_frame_report import baseline_jank_index,saved_baseline_jank
    row=dict(observation_id='detected',side='baseline',metric_kind='jank',count=1,
             source_id='base',thread_id=100,start_ns=10,end_ns=20)
    reference=dict(row,observation_id='ref',metric_kind='jank_reference')
    assert saved_baseline_jank(reference,baseline_jank_index([row])) is row
    for field,value in [('source_id','other'),('thread_id',101),('start_ns',9),('end_ns',21)]:
        wrong=dict(reference,**{field:value})
        assert saved_baseline_jank(wrong,baseline_jank_index([row])) is wrong
    assert saved_baseline_jank(reference,baseline_jank_index([row,dict(row,observation_id='duplicate')])) is reference
    assert saved_baseline_jank(reference,baseline_jank_index([dict(row,count=0)])) is reference


def test_batch_radar_baselines_keep_every_detected_supplement_and_cancel(tmp_path):
    request=radar_request(tmp_path,frames=12)
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request,cancelled=lambda:True)
    outcome=native_unit.execute(request)
    rows=[r for r in outcome['analysis']['findings'] if r['metric_kind']=='jank']
    for side in ('target','baseline'):
        selected=[r for r in rows if r['side']==side]
        assert len(selected)==12
        assert all(any(c['root_cause_id']=='json_parse' and c['impact_duration_ms']==70
                       for c in r['native_frame_explanations']) for r in selected)


def test_saved_radar_report_reuses_detected_baseline_without_trace_reanalysis(tmp_path,monkeypatch):
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.external_report import project_report
    from perfsage.vnext.legacy_report_adapter import adapt
    request=radar_request(tmp_path)
    result=trace_result(native_unit.execute(request)['analysis'],request['manifest'])
    direct=adapt(result)['frame']['items'][0]
    path=tmp_path/'analysis.json';write_result(path,result)
    def forbidden(*args,**kwargs):raise AssertionError('saved report must not analyze Trace again')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    prepare(path)
    with project_report(path) as (report,_):
        saved=report['frame']['items'][0]
        assert saved['baseline']['analysis_results']==direct['baseline']['analysis_results']
        assert saved['trace_evidence']['baseline']==direct['trace_evidence']['baseline']
