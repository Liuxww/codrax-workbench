"""Saved evidence stays scoped, bounded and does not become a new diagnosis."""
from copy import deepcopy
from pathlib import Path

from perfsage.vnext.root_cause_report import project_root_cause_evidence


def fixture():
    findings = [dict(observation_id=key, source_id='source-'+key, side='target',
        metric_kind='jank', count=1, selection={'selected': True},
        scope={'test_case_execution_id': 'run-'+key},
        hypotheses=[dict(status='supported', mechanism='sleep_dependency',
            sleep_detail={'blocker_thread_id': 72, 'blocker_thread_name': 'Worker-'+key})])
        for key in ('one', 'two', 'three')]
    frames = [dict(frame_key=key, app_name='app'+str(index//2), test_scene_name='case'+key,
        atom_scene_operation='tap', operation_ordinal=1, baseline_match={'matched': index==0},
        target=dict(vsync_id=index, frame_duration_ms=100, analysis_results=[
            dict(root_cause='Original', root_cause_id='sleep_dependency', status='supported',
                 evidence='saved wait proof', impact_duration_ns=25000000),
            dict(root_cause='Additional', root_cause_id='function_load', status='supported',
                 evidence='separate native proof', impact_duration_ns=40000000)]))
        for index, key in enumerate(('one','two','three'))]
    result = dict(findings=findings, groups=[dict(id='g1', cause='Original', status='supported',
        mechanism='sleep_dependency', members=['one','two','one'], affected_metric_count=2),
        dict(id='g2', cause='Different', status='supported', mechanism='function_load', members=['one'])],
        hypothesis_validation=dict(schema='hypothesis-validation/1', signature_catalogue_complete=False,
            hypotheses=[{'id':'h', 'title':'Other', 'mechanism':'io_blocking'}],
            matrix=[dict(observation_id='one', side='target', hypothesis_id='h', status=status,
                reason=reason, impact_duration_ns=impact) for status,reason,impact in (
                ('refuted','complete_signature_check',0),('not_applicable','required_state_absent',0),
                ('unassessed','mechanism_not_checked',None),
                ('insufficient','scheduler_coverage_incomplete',None))],
            unkeyed_receipts=[dict(observation_id='one',reason='candidate_signature_missing')]),
        coverage={'analyzed': 3, 'status':'partial'},
        impact_attribution=dict(target_jank_frames=3, explained_union_frames=1,
            unexplained_frames=2, overlap_frames=1, accounting_complete=True))
    return result, frames


def test_same_frame_mechanisms_stay_separate_and_original_order_is_unchanged():
    result, frames = fixture()
    before = deepcopy((result,frames))
    view = project_root_cause_evidence(result, {}, frame_items=frames)
    assert [row['id'] for row in view['cases']] == ['g1','g2']
    assert view['cases'][0]['member_count'] == 2
    assert view['cases'][1]['sample_ids'] == ['one']
    assert [row['title'] for row in view['samples']['one']['causes']] == ['Original','Additional']
    assert [row['impact_duration_ns'] for row in view['samples']['one']['causes']] == [25000000,40000000]
    assert view['summary']['explained_union_frames'] == 1
    assert view['summary']['overlap_frames'] == 1
    assert (result,frames) == before


def test_refuted_inapplicable_unchecked_insufficient_are_not_merged():
    result, frames = fixture()
    sample = project_root_cause_evidence(result, {}, frame_items=frames)['samples']['one']
    assert [row['status'] for row in sample['checks']] == ['refuted','not_applicable','unassessed','insufficient']
    assert [row['status_label'] for row in sample['checks']] == ['有反证','不适用','未检查','证据不足']
    assert sample['checks'][2]['impact_duration_ns'] is None
    assert sample['checks'][3]['impact_duration_ns'] is None
    assert sample['gaps'][0]['reason_code'] == 'candidate_signature_missing'
    assert 'vmscan' not in str(sample)


def test_absent_checks_unknown_status_and_totals_do_not_default_to_success_or_zero():
    result, frames = fixture()
    result.pop('coverage'); result.pop('impact_attribution');result.pop('hypothesis_validation')
    frames[0]['target']['analysis_results'][0].pop('status')
    view = project_root_cause_evidence(result, {}, frame_items=frames)
    assert view['samples']['one']['checks'] == []
    assert view['samples']['one']['causes'][0]['status'] == 'not_recorded'
    assert view['summary']['analyzed'] is None
    assert view['summary']['overlap_frames'] is None
    assert view['summary']['explained_union_frames'] is None


def test_unknown_native_reason_is_retained_without_inventing_missing_events():
    result, frames = fixture()
    result['hypothesis_validation']['matrix'][0].update(reason='future_new_reason',status='future_state')
    view = project_root_cause_evidence(result, {}, frame_items=frames)
    row = view['samples']['one']['checks'][0]
    assert row['reason_code'] == 'future_new_reason'
    assert row['status'] == 'future_state'
    assert row['status_label'] == '状态未记录/无法识别'
    assert '不推断' in row['next_step']


def test_application_case_operation_scope_never_reuses_other_scope_evidence():
    result, frames = fixture()
    report = {'saved_core_evidence': {'responsibility': {'scopes': [
        dict(observation_id='two', side='target', gaps={'missing_facts':['fact-two']})]},
        'solutions': {'rows': [dict(frame_key='three', state='candidate', proposal_id='p3')]}}}
    view = project_root_cause_evidence(result, report, frame_items=frames)
    apps = view['scope_views']['application']
    assert apps[0]['sample_ids'] == ['one','two']
    assert apps[1]['sample_ids'] == ['three']
    assert view['scope_views']['test-case'][0]['sample_ids'] == ['one']
    assert view['scope_views']['operation'][1]['sample_ids'] == ['two']
    assert view['samples']['one']['responsibility'] == []
    assert view['samples']['two']['responsibility'][0]['gaps']['missing_facts'] == ['fact-two']
    assert view['samples']['three']['proposal_states'][0]['proposal_id'] == 'p3'
    assert view['ungrouped']['sample_ids'] == ['three']


def test_normal_and_unselected_target_samples_are_not_presented_as_unresolved_problems():
    result, frames = fixture()
    result['findings'][1]['count'] = 0
    result['findings'][2]['selection']['selected'] = False
    view = project_root_cause_evidence(result, {}, frame_items=frames)
    assert set(view['samples']) == {'one'}
    assert view['ungrouped']['count'] == 0


def test_many_member_checks_and_scope_payload_are_explicitly_bounded():
    result, frames = fixture()
    result['groups'][0]['members'] = ['one']*50
    result['hypothesis_validation']['matrix'] *= 10
    view = project_root_cause_evidence(result, {}, frame_items=frames)
    assert view['cases'][0]['member_count'] == 1
    assert len(view['samples']['one']['checks']) == 12
    assert view['samples']['one']['checks_omitted'] == 28


def test_projection_uses_compact_frame_stream_never_raw_preview_iteration():
    result, frames = fixture()
    class CompactFrames:
        def __iter__(self):
            raise AssertionError('Raw preview must not be loaded')
        def iter_summaries(self):
            return iter(frames)
    view = project_root_cause_evidence(result, {}, frame_items=CompactFrames())
    assert view['samples']['one']['objects'][0]['name'] == 'Worker-one'


def test_no_standalone_evidence_tab_and_overview_design_is_unchanged():
    from perfsage.vnext.saved_core_evidence_report import attach_to_report
    result, _ = fixture()
    report = {'report_layout': {'pages':['overview','root-cause','application','saved-evidence','frame']}}
    attach_to_report(report,result)
    assert report['report_layout']['pages'] == ['overview','root-cause','application','frame']
    root = Path(__file__).resolve().parents[1]
    overview = (root/'templates/pages/overview.html').read_text(encoding='utf-8')
    assert '双侧基础测量' not in overview
    assert '本批次主要问题' in overview and 'rootCauseChart' in overview
    shell = (root/'templates/report.html').read_text(encoding='utf-8')
    assert 'data-page-target="saved-evidence"' not in shell
    assert 'pages/core_evidence.html' not in shell
    assert not (root/'templates/pages/core_evidence.html').exists()


def test_dedicated_display_summary_keeps_statistics_view_unchanged():
    from perfsage.vnext.external_report import _frame_summary
    from perfsage.vnext.root_cause_report import frame_evidence_summary
    _, frames = fixture()
    frames[0]['work_measurement_comparison'] = dict(status='unmeasured', work_differences=[])
    old = _frame_summary(frames[0])
    assert 'impact_duration_ns' not in old['target']['analysis_results'][0]
    assert 'work_measurement_comparison' not in old
    copy = frame_evidence_summary(frames[0])
    assert copy['target']['analysis_results'][0]['impact_duration_ns'] == 25000000
    assert copy['work_measurement_comparison']['status'] == 'unmeasured'


def test_duplicate_group_members_do_not_dangle_after_representative_deduplication():
    result, frames = fixture()
    result['groups'] = [dict(id='g', cause='saved', members=['one']*6+['two'])]
    # Missing business scope must not make a legal group sample disappear.
    for frame in frames:
        frame.pop('app_name',None);frame.pop('test_scene_name',None);frame.pop('atom_scene_operation',None)
    view = project_root_cause_evidence(result, {}, frame_items=frames)
    assert view['cases'][0]['sample_ids'] == ['one','two']
    assert all(identity in view['samples'] for identity in view['cases'][0]['sample_ids'])


def test_startup_scope_without_frame_keeps_business_identity_and_no_fake_frame_link():
    result = dict(findings=[dict(observation_id='startup', source_id='s', side='target', metric_kind='startup',
        scope={'application':'app','test_case_name':'launch','operation_name':'tap','operation_index':0},
        hypotheses=[dict(status='supported',mechanism='function_load',function='initialize',impact_duration_ns=200000000)])],
        groups=[dict(id='g',members=['startup'],cause='saved')])
    view = project_root_cause_evidence(result,{},frame_items=[])
    for level in ('application','test-case','operation'):
        assert view['scope_views'][level][0]['sample_ids'] == ['startup']
    assert view['samples']['startup']['frame_key'] is None
    assert view['samples']['startup']['app_name'] == 'app'
    assert view['samples']['startup']['causes'][0]['impact_duration_ns'] == 200000000
