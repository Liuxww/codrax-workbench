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
    assert sample['gaps'][0]['reason'] == '这项判断的具体对象尚不明确'
    assert 'reason_code' not in sample['gaps'][0]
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


def test_unknown_native_reason_goes_to_log_without_inventing_missing_events(caplog):
    import logging
    caplog.set_level(logging.INFO, logger='perfsage.vnext.root_cause_report')
    result, frames = fixture()
    result['hypothesis_validation']['matrix'][0].update(reason='future_new_reason',status='future_state')
    view = project_root_cause_evidence(result, {}, frame_items=frames)
    row = view['samples']['one']['checks'][0]
    assert 'reason_code' not in row
    assert 'future_new_reason' not in str(view)
    assert 'future_new_reason' in caplog.text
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
    assert all('proposal_states' not in row for row in view['samples'].values())
    assert report['saved_core_evidence']['solutions']['rows'][0]['proposal_id'] == 'p3'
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


def test_check_scope_and_unkeyed_metadata_do_not_borrow_blocker_scope():
    result, frames = fixture()
    finding = result['findings'][0]
    finding.update(thread_id=11, start_ns=100, end_ns=200,
        result=dict(query_coverage=dict(complete=False, unknown_ns=17, known_ns=83, requested_ns=100)))
    validation = result['hypothesis_validation']
    validation['matrix'] = [dict(observation_id='one', side='target', hypothesis_id='h',
        status='insufficient', reason='scheduler_coverage_incomplete')]
    validation['unkeyed_receipts'] = [dict(observation_id='one', mechanism='cpu_scheduling_delay',
        source_status='insufficient', status='insufficient', reason='candidate_signature_missing',
        coverage=dict(complete=False, unknown_ns=17, requested_ns=100)),
        dict(observation_id='one', source_id='other-source', thread_id=72, start_ns=101, end_ns=103,
        mechanism='sleep_dependency', source_status='supported', status='insufficient',
        reason='candidate_signature_missing', coverage=dict(complete=True, unknown_ns=0, requested_ns=2))]
    before = deepcopy((result, frames))
    sample = project_root_cause_evidence(result, {}, frame_items=frames)['samples']['one']
    check = sample['checks'][0]
    assert check['mechanism'] == 'io_blocking'
    assert check['scope'] == dict(basis='observation_scope', source_id='source-one',
        thread_id=11, start_ns=100, end_ns=200,
        coverage=dict(complete=False, unknown_ns=17, known_ns=83, requested_ns=100))
    assert sample['gaps'][0]['source_status'] == 'insufficient'
    assert sample['gaps'][0]['mechanism'] == 'cpu_scheduling_delay'
    assert sample['gaps'][0]['coverage']['unknown_ns'] == 17
    assert sample['gaps'][1]['scope'] == dict(basis='saved_check_scope', source_id='other-source',
        thread_id=72, start_ns=101, end_ns=103)
    assert sample['gaps'][1]['source_status'] == 'supported'
    assert (result, frames) == before


def test_partial_explicit_scope_is_not_completed_from_main_observation():
    result, frames = fixture()
    result['findings'][0].update(thread_id=11, start_ns=100, end_ns=200)
    result['hypothesis_validation']['matrix'][0]['thread_id'] = 72
    check = project_root_cause_evidence(result, {}, frame_items=frames)['samples']['one']['checks'][0]
    assert check['scope']['basis'] == 'saved_check_scope'
    assert check['scope']['thread_id'] == 72
    assert check['scope']['source_id'] == ''
    assert check['scope']['start_ns'] is None and check['scope']['end_ns'] is None


def test_supported_dependency_coverage_and_absent_functions_are_distinct_saved_facts():
    result, frames = fixture()
    finding = result['findings'][0]
    finding.update(thread_id=11, start_ns=0, end_ns=100,
        result=dict(query_coverage=dict(complete=False, unknown_ns=10),
            sleep_investigation=dict(top_blocker=dict(thread_id=72, result=dict(thread_id=72,
                start_ns=20, end_ns=80, query_coverage=dict(complete=True, requested_ns=30,
                    known_ns=30, unknown_ns=0), states_ns=dict(runnable=25, running=5), functions=[])))))
    finding['hypotheses'][0]['sleep_detail'].update(status='supported', contribution_ns=25,
        sleep_segment_count=3, root_cause=dict(mechanism='future_native_mechanism', status='supported'))
    before = deepcopy((result, frames))
    sample = project_root_cause_evidence(result, {}, frame_items=frames)['samples']['one']
    dependency = sample['dependencies'][0]
    assert dependency['nested_mechanism'] == 'future_native_mechanism'
    assert dependency['scope']['thread_id'] == 72
    assert dependency['scope']['start_ns'] == 20
    assert dependency['coverage'] == dict(complete=True, requested_ns=30, known_ns=30, unknown_ns=0)
    assert dependency['states_ns'] == dict(runnable=25, running=5)
    assert dependency['function_count'] == 0
    assert dependency['sleep_segment_count'] == 3
    assert [x['title'] for x in sample['causes']] == ['Original', 'Additional']
    assert (result, frames) == before
    finding['sleep_investigation'] = finding['result']['sleep_investigation']
    finding['query_coverage'] = finding['result']['query_coverage']
    finding['result'] = {'states_ns': {}}  # production external-report compact envelope
    compact = project_root_cause_evidence(result, {}, frame_items=frames)['samples']['one']['dependencies'][0]
    assert compact == dependency
    finding['sleep_investigation']['top_blocker']['result']['thread_id'] = 73
    missing = project_root_cause_evidence(result, {}, frame_items=frames)['samples']['one']['dependencies'][0]
    assert missing['scope'] == {} and missing['coverage'] == {} and missing['function_count'] is None
    saved = finding['sleep_investigation']['top_blocker']['result']
    saved.update(thread_id=72, source_id='foreign-source')
    foreign = project_root_cause_evidence(result, {}, frame_items=frames)['samples']['one']['dependencies'][0]
    assert foreign['scope'] == {} and foreign['coverage'] == {}


def test_unsupported_dependency_is_not_promoted_and_nested_projection_is_bounded():
    result, frames = fixture()
    finding = result['findings'][0]
    detail = finding['hypotheses'][0]['sleep_detail']
    detail.update(status='supported', root_cause=finding['hypotheses'][0])
    sample = project_root_cause_evidence(result, {}, frame_items=frames)['samples']['one']
    assert len(sample['dependencies']) == 1  # repeated object, no unbounded traversal
    finding['hypotheses'][0]['status'] = 'insufficient'
    sample = project_root_cause_evidence(result, {}, frame_items=frames)['samples']['one']
    assert sample['dependencies'] == []


def test_global_quality_code_is_neutral_and_logs_are_compact_bounded_and_safe(caplog):
    import json
    import logging
    import re
    caplog.set_level(logging.INFO, logger='perfsage.vnext.root_cause_report')
    result, frames = fixture()
    finding = result['findings'][0]
    finding.update(thread_id=11, start_ns=100, end_ns=200,
        continuation=dict(quality_gaps=[dict(code='trace_quality_rows_present',count=27178)],
            partial_reasons=[dict(code='wakeup_node_budget_exhausted',payload='SECRET'*100000)]))
    result['hypothesis_validation']['matrix'] = [dict(observation_id='one', side='target',
        hypothesis_id='h', status='insufficient', reason='trace_quality_gap') for _ in range(100)]
    result['hypothesis_validation']['unkeyed_receipts'][0]['reason'] = 'https://secret.example/?token=credential'
    sample = project_root_cause_evidence(result, {}, frame_items=frames)['samples']['one']
    assert sample['checks'][0]['reason'] == '部分所需证据暂未取得'
    assert all(word not in str(sample) for word in ('重新采集','Trace存在质量缺口','SECRET','credential','reason_code'))
    messages=[r.getMessage() for r in caplog.records if 'stage=root_evidence_diagnostics' in r.getMessage()]
    assert len(messages)==1 and len(messages[0])<16000
    rows=json.loads(re.search(r'records=(.*) omitted=',messages[0]).group(1))
    assert len(rows)==24 and 'omitted=79' in messages[0]
    assert 'trace_quality_gap' in messages[0] and 'observation_id' in messages[0]
    assert all(word not in messages[0] for word in ('SECRET','credential','secret.example','payload'))


def test_saved_quality_and_stop_codes_are_logged_without_raw_source_payload(caplog):
    import logging
    caplog.set_level(logging.INFO, logger='perfsage.vnext.root_cause_report')
    result, frames = fixture()
    result['findings'][0]['continuation']=dict(quality_gaps=[dict(code='trace_quality_rows_present',count=27178)],
        partial_reasons=[dict(code='wakeup_node_budget_exhausted',scope=dict(thread_id=11,frontier=['do not log']*1000))])
    project_root_cause_evidence(result, {'saved_core_evidence':{'limitations':[
        'read_only_saved_fields_no_trace_access']}}, frame_items=frames)
    assert 'trace_quality_rows_present' in caplog.text and 'wakeup_node_budget_exhausted' in caplog.text
    assert 'do not log' not in caplog.text
    assert 'read_only_saved_fields_no_trace_access' in caplog.text


def test_single_sided_measurement_panel_hidden_and_real_pair_remains_queryable():
    from html.parser import HTMLParser
    from jinja2 import Environment, FileSystemLoader
    root = Path(__file__).resolve().parents[1]
    env = Environment(loader=FileSystemLoader(str(root/'templates')), autoescape=True)
    template = env.get_template('partials/root_measurements.html')
    measurement = dict(status='partial', population=dict(target=dict(eligible_frames=2),
        baseline=dict(eligible_frames=None)))
    class Nodes(HTMLParser):
        def __init__(self):
            super().__init__(); self.ids = []
        def handle_starttag(self, tag, attrs):
            self.ids.extend(value for key,value in attrs if key=='id')
    for layout, visible in [({'has_baseline':False},False), ({},False), ({'has_baseline':True},True)]:
        html = template.render(layout=layout, report_data={'comparison_work_measurements':measurement})
        dom = Nodes(); dom.feed(html)
        assert ('comparison-work-measurements' in dom.ids) is visible
        assert ('双侧测量完整性' in html) is visible
        if visible:
            assert '基线数据' in html and '未记录' in html
            assert '人口' not in html
    saved = env.get_template('partials/root_saved_evidence.html').render()
    assert '分析口径与可比帧范围' in saved and '人口' not in saved
    assert '证据读取边界' not in saved and 'sceLimitationsPanel' not in saved
    assert '人口' not in (root/'static/report.js').read_text(encoding='utf-8')
    assert '人口' not in (root/'static/root_cause_evidence.js').read_text(encoding='utf-8')


def test_root_page_removes_measurement_details_and_requires_explicit_history_selection():
    from jinja2 import Environment, FileSystemLoader
    root = Path(__file__).resolve().parents[1]
    env = Environment(loader=FileSystemLoader(str(root/'templates')), autoescape=True)
    template = env.get_template('pages/root_cause.html')
    for history, visible in [(None, False), ({}, False),
            ({'selected_runs': [], 'cohorts': [{'id': 'stale'}]}, False),
            ({'selected_runs': ['chosen-run'], 'cohorts': []}, True)]:
        data = dict(root_cause_evidence={'schema': 'root-cause-evidence/1'},
            overview={'core_issues': []}, comparison_work_measurements={'status': 'recorded'})
        if history is not None:
            data['saved_core_evidence'] = {'history': history}
        for has_baseline in [False, True]:
            html = template.render(report_data=data, layout={'has_baseline': has_baseline})
            assert '双侧测量完整性与保存明细' not in html
            assert 'comparison-work-measurements' not in html
            assert ('历史修订、调查缺口与补证记录' in html) is visible
            assert ('sceHistoryPanel' in html) is visible
            assert ('sceResponsibilityPanel' in html) is visible
            assert 'rootEvidenceCases' in html
