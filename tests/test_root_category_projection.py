"""Native-owned directory identity survives presentation without regrouping."""
from copy import deepcopy
import hashlib
import json

import pytest

from perfsage.vnext.root_category_projection import project_categories, COUNT_BASIS
from perfsage.vnext.root_cause_report import project_root_cause_evidence


def saved():
    causes = [dict(id='load', signature_key=['function_load', 'saved'], mechanism='function_load',
        status='supported', function='SavedFunction', cause='SavedFunction高负载', impact_duration_ns=12000000),
        dict(id='lock', signature_key=['lock_contention', 'source/lock-1'], mechanism='lock_contention',
             status='supported', cause='SavedLock等待', impact_duration_ns=9000000)]
    finding = dict(source_id='source-A', observation_id='obs', side='target', metric_kind='jank',
        count=1, thread_id=7, scope=dict(application='app-A'), hypotheses=causes,
        native_optimization_proposals=[dict(proposal_id='for-load', root_cause_id='function_load',
            diagnosis_refs=['hypotheses/0'], diagnosis_thread_id=7, title='OnlyLoadAdvice',
            readiness='conditions_required', expected_effect=dict(validated=False, estimated_gain_ns=None)),
            dict(proposal_id='for-lock', root_cause_id='lock_contention', diagnosis_refs=['hypotheses/1'],
                 diagnosis_thread_id=7, title='OnlyLockAdvice')])
    for cause in causes:
        cause['root_cause_display']=dict(schema='native-root-cause-display/1',
                                         mechanism=cause['mechanism'],title=cause['cause'])
    categories=[]
    for i,cause in enumerate(causes):
        ref=dict(field='hypotheses',index=i,id=cause['id'],signature_key=cause['signature_key'],
                 mechanism=cause['mechanism'],role='primary_hypothesis' if i==0 else 'core_hypothesis',path='')
        categories.append(dict(id='native-'+cause['id'], mechanism=cause['mechanism'], title=cause['cause'],
            members=[dict(source_id='source-A',observation_id='obs',thread_id=7,application='app-A',
                          cause_ref=ref, impact_duration_ns=cause['impact_duration_ns'])],
            observation_count=1,source_count=1,count_basis=COUNT_BASIS,
            application_distribution=[dict(application='app-A',observation_count=1,source_count=1,
                                          representative_member_indices=[0])],
            contribution_union_ns=None,contribution_union_status='exact_cause_intervals_not_recorded'))
    frames=[dict(frame_key='obs',app_name='app-A',target=dict(frame_display_name='saved frame',
        analysis_results=[dict(root_cause='OriginalFirst',status='supported'),dict(root_cause='OtherFrameCause')]))]
    result=dict(findings=[finding],groups=[dict(id='old',members=['obs'],cause='OriginalFirst')],
                coverage=dict(analyzed=1), root_cause_categories=dict(schema='native-root-cause-categories/1',
                    categories=categories,original_groups_preserved=True))
    return result,frames


def test_each_category_has_only_its_exact_cause_without_paused_advice_or_mutation():
    result,frames=saved();before=deepcopy((result,frames))
    view=project_root_cause_evidence(result,{},frame_items=frames)
    assert [row['id'] for row in view['cases']]==['native-load','native-lock']
    load,lock=[view['samples'][row['sample_ids'][0]] for row in view['cases']]
    assert len(load['causes'])==len(lock['causes'])==1
    assert load['causes'][0]['title']=='SavedFunction高负载'
    assert lock['causes'][0]['title']=='SavedLock等待'
    assert all('proposals' not in row for row in (load,lock)+tuple(view['cases']))
    assert result['findings'][0]['native_optimization_proposals'][0]['title']=='OnlyLoadAdvice'
    assert view['samples']['obs']['causes'][0]['title']=='OriginalFirst'
    assert view['summary']['analyzed']==1
    assert (result,frames)==before
    assert project_root_cause_evidence(result,{},frame_items=frames)==view


def test_same_observation_id_across_sources_cannot_bind_another_source_or_frame():
    result,frames=saved();second=deepcopy(result['findings'][0]);second.update(source_id='source-B',scope=dict(application='app-B'))
    result['findings'].append(second)
    member=result['root_cause_categories']['categories'][0]['members'][0]
    member.update(source_id='source-B',application='app-B')
    result['root_cause_categories']['categories'][0]['application_distribution'][0]['application']='app-B'
    view=project_categories(result,{'obs':frames[0]})
    sample=view['samples'][view['cases'][0]['sample_ids'][0]]
    assert sample['source_id']=='source-B' and sample['app_name']=='app-B'
    assert sample['frame_key'] is None
    result['findings'].append(deepcopy(second))
    assert project_categories(result,{})['cases'][0]['sample_ids']==[]


@pytest.mark.parametrize('change', ['source','index','id','signature','path','mechanism','thread','admission','model'])
def test_reference_conflict_never_falls_back_to_other_cause(change,caplog):
    import logging
    caplog.set_level(logging.INFO,logger='perfsage.vnext.root_category_projection')
    result,_=saved();category=result['root_cause_categories']['categories'][0];member=category['members'][0]
    if change=='source':member['source_id']='missing-source'
    elif change=='index':member['cause_ref']['index']=99
    elif change=='id':member['cause_ref']['id']='wrong'
    elif change=='signature':member['cause_ref']['signature_key']=['wrong']
    elif change=='path':member['cause_ref']['path']=0
    elif change=='mechanism':member['cause_ref']['mechanism']='lock_contention'
    elif change=='thread':member['thread_id']=88
    elif change=='model':result['findings'][0]['hypotheses'][0].update(source='llm',model='unverified')
    else:result['findings'][0]['hypotheses'][0]['status']='insufficient'
    view=project_categories(result,{})
    assert view['cases'][0]['sample_ids']==[] and view['cases'][0]['binding_incomplete']
    assert view['cases'][0]['member_count']==1  # Saved native count is not recomputed.
    assert 'diagnostics=' in caplog.text
    assert 'missing-source' not in caplog.text  # Compact tokens, not source payload.


def test_nested_terminal_reference_keeps_only_its_chain_without_paused_advice():
    result,frames=saved();finding=result['findings'][0];category=result['root_cause_categories']['categories'][0]
    root=finding['hypotheses'][0]
    outer=dict(id='wait',signature_key=['sleep_dependency','caller'],mechanism='sleep_dependency',status='supported',
        cause='OriginalSavedWait',root_cause_display=dict(schema='native-root-cause-display/1',mechanism='sleep_dependency',title='SavedCaller被Worker阻塞'),
        sleep_detail=dict(blocked_function='SavedCaller',blocker_thread_name='Worker',blocker_thread_id=9,
                          contribution_ns=12000000,root_cause=root))
    finding['hypotheses'][0]=outer
    member=category['members'][0];member['thread_id']=9
    member['cause_ref'].update(id='wait',signature_key=outer['signature_key'],path='sleep_detail/root_cause')
    finding['native_optimization_proposals'][0].update(diagnosis_refs=['hypotheses/0/sleep_detail/root_cause'],diagnosis_thread_id=9)
    view=project_categories(result,{'obs':frames[0]})
    sample=view['samples'][view['cases'][0]['sample_ids'][0]]
    assert sample['causes'][0]['title']=='SavedCaller被Worker阻塞'
    assert 'SavedCaller被Worker阻塞' in sample['causes'][0]['evidence']
    assert sample['root_thread_id']==9 and len(sample['causes'])==1
    assert 'proposals' not in sample
    assert 'OtherFrameCause' not in str(sample)


def test_identical_titles_distinct_native_objects_are_not_remerged_and_missing_schema_is_legacy():
    result,frames=saved();result['root_cause_categories']['categories'][1]['title']='SavedFunction高负载'
    assert len(project_categories(result,{})['cases'])==2
    del result['root_cause_categories']
    assert project_categories(result,{}) is None
    old=project_root_cause_evidence(result,{},frame_items=frames)
    assert old['cases'][0]['id']=='old' and len(old['samples']['obs']['causes'])==2


def test_photos_saved_about_to_appear_does_not_inherit_unrelated_layout_explanation():
    # Minimal sanitized shape of the saved ReceiveVsync2649 report regression.
    result,frames=saved();finding=result['findings'][0]
    cause=finding['hypotheses'][0]
    cause.update(function='H:aboutToAppear',cause='H:aboutToAppear高负载',impact_duration_ns=9105208,
                 observed=dict(running_ns=9105208,call_count=7))
    cause['root_cause_display']['title']='H:aboutToAppear高负载'
    finding['native_frame_explanations']=[dict(id='layout',mechanism='render_dirty_layout',status='not_recorded',
        title='脏节点刷新及布局',detail='FlushLayoutTask 49.55 ms，调用4次；1次实际组件更新')]
    frames[0]['target']['analysis_results'].append(dict(root_cause='脏节点刷新及布局',status='not_recorded',
        root_cause_id='render_dirty_layout',evidence='FlushLayoutTask 49.55 ms，调用4次'))
    category=result['root_cause_categories']['categories'][0]
    category['title']='H:aboutToAppear高负载';category['members'][0]['impact_duration_ns']=9105208
    view=project_root_cause_evidence(result,{},frame_items=frames)
    sample=view['samples'][view['cases'][0]['sample_ids'][0]]
    assert len(sample['causes'])==1 and sample['causes'][0]['impact_duration_ns']==9105208
    for token in ('FlushLayoutTask','脏节点刷新及布局','实际组件更新'):
        assert token not in str(sample) and token not in str(view['cases'][0])
        assert token in str(finding) or token in str(frames[0])
    assert len(view['samples']['obs']['causes'])==3  # Frame detail remains intact.


def test_actual_native_execute_receipt_reduce_saved_reader_report_and_javascript(tmp_path,monkeypatch):
    """Positive comes from the real ABI and durable receipts, not injected categories."""
    from perfsage import native_unit
    from perfsage.vnext.result_store import write_result,ResultReader
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.report import render_saved_chunks
    from perfsage.vnext.external_report import project_report
    from test_native_root_cause_binding import test_actual_native_execute_receipt_reduce_builds_cross_app_cause_directory
    original=native_unit.reduce;captured={}
    def save(request):
        result=original(request);captured.update(result);return result
    monkeypatch.setattr(native_unit,'reduce',save)
    test_actual_native_execute_receipt_reduce_builds_cross_app_cause_directory(tmp_path)
    path=tmp_path/'analysis.json';write_result(path,captured)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    reader=ResultReader(path)
    assert reader.read_metadata()['root_cause_categories']['categories'][0]['observation_count']==2
    prepare(path)
    with project_report(path) as (report,result):
        projected=project_root_cause_evidence(result,report,frame_items=report['frame']['items'])
        assert len(projected['cases'])==1
        case=projected['cases'][0]
        assert case['title']=='H:aboutToAppear高负载' and case['member_count']==2
        assert {app['app_name'] for app in case['application_distribution']}=={'com.demo.one','com.demo.two'}
        assert len(case['sample_ids'])==2 and not case['binding_incomplete']
        assert all(len(projected['samples'][key]['causes'])==1 for key in case['sample_ids'])
    html=''.join(render_saved_chunks(path))
    import re
    embedded=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S).group(1))
    view=embedded['root_cause_evidence']
    assert sum(case['id'] in roots for roots in view['frame_roots'].values())==2
    assert embedded['overview']['core_issues'][0]['affected_frames']==case['member_count']==2
    assert embedded['overview']['core_issues'][0]['root_category_id']==case['id']
    (tmp_path/'report.html').write_text(html,encoding='utf-8')
    assert 'native-root-cause-categories/1' in html
    assert ('H:aboutToAppear高负载' in html or json.dumps('H:aboutToAppear高负载')[1:-1] in html)
    assert 'com.demo.one' in html and 'com.demo.two' in html
    assert 'data-native-root-category' in html  # Real JS consumer is embedded.
    assert hashlib.sha256(path.read_bytes()).hexdigest()==digest
    # Saved HTML is reusable for offline browser QA; no report auto-open.
    (tmp_path/'report.html').write_text(html,encoding='utf-8')
