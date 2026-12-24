"""Complete report counts use saved target observations, without reanalysis."""
from copy import deepcopy

import pytest

from perfsage.vnext.problem_overview import aggregate
from perfsage.vnext.report_issue_projection import issues_from_core


def population(kinds,weight=1):
    frames=[];by_id={}
    for index,kind in enumerate(kinds):
        key=str(index)
        by_id[key]=dict(observation_id=key,source_id='s',trace_id='t',thread_id=1,
            start_ns=0,end_ns=100,count=weight,side='target',metric_kind='jank')
        cause=dict(key=kind,label=kind,mechanism='function_load',
            impact_ns=10 if kind=='measured' else 0 if kind=='zero' else None,
            spans=[],exact_attribution=False,evidence='saved')
        frames.append(dict(frame_key=key,app_name='app',target=dict(
            analysis_results=[],problem_causes=[] if kind=='unresolved' else [cause],
            displayed_primary_problem=None if kind=='unresolved' else cause)))
    return frames,by_id


@pytest.mark.parametrize('displayed_first',[False,True])
def test_hundred_cards_keep_unresolved_unmeasured_and_zero_counts(displayed_first):
    frames,by_id=population(['measured']*50+['unmeasured']*20+['zero']*10+['unresolved']*20)
    before=deepcopy((frames,by_id))
    core,distribution=aggregate(frames,by_id,100,displayed_first=displayed_first,complete_counts=True)
    assert sum(row['affected_frames'] for row in core)==100
    assert sum(row['affected_frames'] for row in distribution)==100
    assert sum(row['affected_frames'] for row in issues_from_core(core))==100
    assert next(row for row in core if row['root_cause']=='原因待确认')['affected_frames']==20
    assert (frames,by_id)==before


def test_weighted_records_and_duplicate_projection_use_observation_identity():
    frames,by_id=population(['measured']*50,weight=2)
    core,distribution=aggregate(frames+[deepcopy(frames[0])],by_id,100,complete_counts=True)
    assert core[0]['affected_frames']==distribution[0]['affected_frames']==100
    assert sum(row['affected_frames'] for row in core[0]['main_atom_operations'])==100


def test_mismatch_is_logged_without_blocking_report(caplog):
    frames,by_id=population(['measured'])
    core,distribution=aggregate(frames,by_id,100,complete_counts=True)
    assert core[0]['affected_frames']==distribution[0]['affected_frames']==1
    assert 'expected=100' in caplog.text and 'actual=1' in caplog.text


def test_unavailable_count_projection_keeps_report_and_diagnostic(monkeypatch,caplog):
    monkeypatch.setattr('perfsage.analysis.decision_kernel.project_counts',lambda *a:None)
    frames,by_id=population(['measured'])
    core,distribution=aggregate(frames,by_id,100,complete_counts=True)
    assert core and distribution
    assert 'native_count_projection=unavailable' in caplog.text and 'expected=100' in caplog.text


def guard_saved_frame_projection(monkeypatch):
    """Allow projections of saved causes and operation profiles, never Trace analysis or reduction."""
    from perfsage import native_unit
    execute=native_unit.execute
    def index_only(request,**kwargs):
        assert request['schema'] in ('native-frame-problem-index-request/1','native-operation-screen-request/1')
        assert 'input_assets' not in request
        return execute(request,**kwargs)
    def forbidden(*args,**kwargs):raise AssertionError('publication must not reanalyse Trace')
    monkeypatch.setattr(native_unit,'execute',index_only)
    monkeypatch.setattr(native_unit,'execute_owned',forbidden)
    monkeypatch.setattr(native_unit,'reduce_streamed',forbidden)


def test_hundred_saved_cards_compose_and_render_without_analysis(tmp_path,monkeypatch):
    from contextlib import nullcontext
    import json
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_records import SCHEMA
    from perfsage.vnext.frame_card_report import compose,render_chunks
    from perfsage.vnext.result_store import write_result
    from perfsage.analysis.decision_kernel import supports
    assert supports('perfsage_project_counts'), 'publication regression requires the actual native count projection'
    frames,by_id=population(['measured']*50+['unmeasured']*20+['zero']*10+['unresolved']*20)
    for index,page in enumerate(frames):
        page.update(baseline_match=dict(matched=False))
        page['target']['function_name']='doFrame '+page['frame_key']
        title='原因待确认' if 80<=index<86 else '可见的具体结论'
        page['target']['analysis_results']=[dict(root_cause=title,root_cause_id='unknown',status='insufficient')]
        by_id[page['frame_key']].update(frame_card=page,frame_result_complete=True)
    sources=[dict(source_id='s',side='target',sha256='frozen',status='observed')]
    baseline_page=deepcopy(frames[0]);baseline_page['frame_key']='baseline-unpaired'
    frames[0].update(baseline_match=dict(matched=True),conclusion_mode='difference',
                     difference_results=[dict(root_cause='双帧负载增量',rank=1)])
    frames[1].update(baseline_match=dict(matched=True),conclusion_mode='target',
                     difference_investigation=dict(attribution=dict(primary=dict(label='整窗执行增加'))))
    baseline_page['target']['analysis_results']=[dict(root_cause='基线独有结论',root_cause_id='unknown',status='insufficient')]
    baseline=dict(by_id['0'],observation_id='baseline-unpaired',source_id='baseline',side='baseline',
        count=7,frame_card=baseline_page)
    by_id[baseline['observation_id']]=baseline
    sources.append(dict(source_id='baseline',side='baseline',sha256='baseline-frozen',status='observed'))
    manifest=dict(run_id='counts',sources=sources,config={})
    request=dict(unit_identity='unit',analysis_fingerprint='fp',implementation={},manifest=manifest)
    outcome=dict(unit_identity='unit',analysis_fingerprint='fp',analysis=dict(status='succeeded',
        frame_result_schema='completed-frame-results/1',frame_card_schema=SCHEMA,sources=sources,
        findings=list(by_id.values()),frame_count_summary=[dict(side='target',source_id='s',application='app',count=100),
            dict(side='baseline',source_id='baseline',application='app',count=7)]),
        receipt=dict(source_identities=sources))
    before=deepcopy(outcome)
    ref=completed_frames.save(tmp_path,request,outcome,nullcontext,lambda:False)
    guard_saved_frame_projection(monkeypatch)
    report=compose(manifest,[ref],'fp',{},cancelled=lambda:False)
    try:
        overview=report['overview']
        assert overview['version_comparison']['target_frame_count']==100
        assert sum(row['target_count'] for row in overview['application_distribution'])==100
        for section in ('core_issues','issue_list','root_cause_distribution'):
            assert sum(row['affected_frames'] for row in overview[section])==100
        assert len([row for row in report['findings'] if row['side']=='target'])==100
        path=tmp_path/'analysis.json';write_result(path,report)
        rendered,_=json.JSONDecoder().raw_decode(''.join(render_chunks(path)).split('const REPORT_DATA = ',1)[1])
        assert len(rendered['frame']['items'])==100
        assert sum(row['affected_frames'] for row in rendered['overview']['root_cause_distribution'])==100
        roots={row['root_cause']:row for row in rendered['overview']['root_cause_distribution']}
        assert roots['基线独有结论']['baseline_count']==7
        assert roots['基线独有结论']['affected_frames']==0
        assert roots['可见的具体结论']['baseline_count']==0
        assert roots['可见的具体结论']['affected_frames']==94
        assert not {'双帧负载增量','整窗执行增加'} & roots.keys()
        for section in ('core_issues','issue_list'):
            assert {r['root_cause']:r['affected_frames'] for r in rendered['overview'][section]} == {
                '可见的具体结论':94, '原因待确认':6}
        assert roots['原因待确认']['baseline_count']==0
        assert rendered['overview']['problem_aggregation_basis']=='displayed_first_conclusion'
        assert next(row for row in rendered['overview']['core_issues'] if row['root_cause']=='原因待确认')['affected_frames']==6
        assert sum(page['target']['analysis_results'][0]['root_cause']=='原因待确认'
                   for page in rendered['frame']['items'])==6
        import subprocess
        from pathlib import Path
        checked=subprocess.run(['node',str(Path(__file__).with_name('overview_frame_counts.test.cjs'))],
            input=json.dumps(rendered),capture_output=True,text=True)
        assert checked.returncode==0,checked.stdout+checked.stderr
        assert outcome==before
    finally:report['findings'].close()


def test_baseline_root_counts_include_unpaired_weighted_janks_once():
    from perfsage.vnext.problem_overview import with_baseline_counts
    frames,by_id=population(['measured','other','unresolved'])
    for frame in frames:
        row=by_id[frame['frame_key']];row.update(side='baseline',frame_card=frame,count=3)
    normal=deepcopy(by_id['0']);normal.update(observation_id='normal',count=0)
    normal['frame_card']['frame_key']='normal';by_id['normal']=normal
    reference=deepcopy(by_id['0']);reference.update(observation_id='reference',metric_kind='jank_reference')
    reference['frame_card']['frame_key']='reference';by_id['reference']=reference
    before=deepcopy(by_id)
    distribution=[dict(root_cause='measured',affected_frames=8),dict(root_cause='原因待确认',affected_frames=2),
                  dict(root_cause='target only',affected_frames=1)]
    result=with_baseline_counts(distribution,by_id,frames+[deepcopy(frames[0]),normal['frame_card'],reference['frame_card']])
    assert [row['baseline_count'] for row in result]==[3,3,0,3]
    assert [row['affected_frames'] for row in result]==[8,2,1,0]
    assert result[-1]['root_cause']=='other'
    assert by_id==before and all('baseline_count' not in row for row in distribution)


@pytest.mark.parametrize('has_target',[True,False])
def test_baseline_root_distribution_preserves_baseline_only_and_unknown_roots(has_target):
    from perfsage.vnext.problem_overview import with_baseline_counts
    distribution=[dict(root_cause='shared',affected_frames=50,total_frame_ratio=100,
        aggregation_basis='displayed_first_conclusion')] if has_target else []
    by_id={}
    for index,label in enumerate(['shared']*110+['baseline only']*20+[None]*10):
        identity=str(index)
        by_id[identity]=dict(observation_id=identity,side='baseline',metric_kind='jank',count=1,
            frame_card=dict(frame_key=identity,target=dict(analysis_results=
                [dict(root_cause=label)] if label else [])))
    before=deepcopy((distribution,by_id))
    result=with_baseline_counts(distribution,by_id)
    assert sum(row['baseline_count'] for row in result)==140
    roots={row['root_cause']:row for row in result}
    assert {label:row['baseline_count'] for label,row in roots.items()}=={
        'shared':110,'baseline only':20,'原因待确认':10}
    assert sum(row['affected_frames'] for row in result)==(50 if has_target else 0)
    assert roots['baseline only']['affected_frames']==roots['原因待确认']['affected_frames']==0
    assert (distribution,by_id)==before


def test_legacy_adapter_counts_unpaired_baseline_same_visible_root():
    from test_paired_frame_report import _finding
    from perfsage.vnext.legacy_report_adapter import adapt
    findings=[]
    for identity,side,count in (('target','target',5),('baseline','baseline',3)):
        row=_finding(10,100_000_000)
        row.update(observation_id=identity,source_id=side,metric_id=identity,metric_kind='jank',side=side,
            count=count,scope=dict(application='test.app',platform='aosp',do_frame_vsync_id=10),
            hypotheses=[dict(status='supported',mechanism='function_load',function='work',
                function_detail=dict(name='work',calls=1,exclusive_running_ns=90_000_000))])
        findings.append(row)
    before=deepcopy(findings)
    report=adapt(dict(findings=findings,metrics=[dict(metric_id=row['metric_id'],metric_kind='jank',
        side=row['side'],count=row['count'],scope=row['scope']) for row in findings],
        groups=[dict(id='g',status='supported',mechanism='function_load',members=['target'],
            root_cause='work高负载',metrics=['target'])]))
    roots=report['overview']['root_cause_distribution']
    assert len(roots)==1 and roots[0]['affected_frames']==5 and roots[0]['baseline_count']==3
    assert findings==before
