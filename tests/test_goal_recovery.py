"""Terminal receipts and bounded recovery on the normal version analysis path."""
import pytest

from perfsage import native_unit
from perfsage.vnext import analysis_focus, frame_followup, goal_review, operation_agent_summary as ops
from perfsage.vnext.finding_evidence import operation_key
from test_frame_followup import sample


def comparison(platform='guest'):
    row = dict(app_name='A', test_scene_name='case', atom_scene_operation='launch',
               operation_statistics=dict(comparison_coverage=dict(common_executions=1,
                                                                  comparable_frame_count_delta=0)))
    row['operation_evidence'] = dict(
        operation_summary=dict(phase='first', input_id='ok', overview=dict(text='首稿')),
        focus_coverage=dict(comparable_stages=1),
        focus_measurements=[dict(metric=m, difference_ns=0) for m in ('running_ns','runnable_ns')],
        resource_review=dict(status='answered',total=1,covered={},limits=[]))
    receipt = dict(policy='version-goal/11', custom=False, goal='comparison', operation_limit=5,
                   selected=[operation_key(row)], platform=platform, status='planned')
    return row, receipt, dict(operation_comparison=dict(rows=[row]),
                              agent_version_summary=dict(status='succeeded',html='版本'))


def test_review_keeps_gaps_and_budget_out_of_version_prose_on_resume():
    row, receipt, overview = comparison()
    receipt.update(policy='version-goal/14', post_review=dict(reason='budget_exhausted'))
    row.pop('operation_statistics')
    evidence = row['operation_evidence']
    evidence.update(focus_measurements=[], focus_coverage=dict(comparable_stages=0,main_thread_layer='guest'),
                    execution_flow=dict(executions=[dict(coverage_gaps=dict(target={'s':'operation_trace_truncated'}))]))
    evidence['operation_summary'].update(validation_warning=True, last_attempt=dict(phase='revised', status='failed'))
    overview['agent_version_summary']['html'] = '正文<!-- goal-review --><p>本次重点核对 5 项操作。</p><!-- end-goal-review -->附录'
    for final in (False, True, True):
        analysis_focus.publish(overview, receipt, final=final)
        receipt = overview['main_agent']
        audit = receipt['review']
        assert receipt['post_review']['reason']=='budget_exhausted'
        assert audit['operations'][0]['coverage_reason']=='操作窗口超出 Trace 采集范围'
        assert {'summary_revision_failed','summary_warning','coverage','no_comparison'} <= {g['goal'] for g in audit['open_goals']}
        html = overview['agent_version_summary']['html']
        assert html=='正文附录'
        assert 'observation' not in audit
    assert receipt['completion']=='open'


@pytest.mark.parametrize('platform', ['guest','aosp','harmony'])
def test_preliminary_does_not_close_even_when_measurements_are_complete(platform):
    row, receipt, overview = comparison(platform)
    overview['agent_version_summary']['preliminary'] = True
    analysis_focus.publish(overview, receipt, final=True)
    main = overview['main_agent']
    assert main['completion'] == 'open'
    assert main['review']['next_steps'][0]['action'] == 'version_review'
    assert '初稿' in goal_review.delivery(dict(overview=overview))['platforms']['default']
    overview['agent_version_summary'].pop('preliminary')
    analysis_focus.publish(overview, main, final=True)
    assert overview['main_agent']['completion'] == 'answered'
    assert not overview['main_agent']['review']['next_steps']
    assert '初稿' not in overview['agent_version_summary']['html']


def test_failed_revision_and_resolved_retry_do_not_publish_stale_work():
    row, receipt, overview = comparison()
    revision = row['operation_evidence']['operation_summary']
    revision['last_attempt'] = dict(status='unavailable', phase='revised',
        reason_code='summary_copy_repair_failed', copy_repair=dict(status='failed',
        fields=['items.0.text'], reason='sensitive cause'))
    analysis_focus.publish(overview, receipt, final=True)
    main = overview['main_agent']
    step, = main['review']['next_steps']
    assert step['action'] == 'operation_revision' and step['operation_id'] == operation_key(row)
    assert step['input_id'] == 'ok' and 'sensitive cause' not in str(main)
    assert revision['phase']=='first'
    revision.update(input_id='new', phase='revised', last_attempt=dict(phase='revised', status='succeeded',
                    copy_repair=dict(status='succeeded',fields=['items.0.text'])))
    analysis_focus.publish(overview, main, final=True)
    audit = overview['main_agent']['review']
    assert audit['operations'][0]['summary_attempt']['copy_repair']['status']=='succeeded'
    assert not audit['next_steps'] and '部分完成' not in overview['agent_version_summary']['html']


def test_failed_delegation_queries_local_once_and_keeps_unknown(monkeypatch):
    row, receipt, overview = comparison()
    key = operation_key(row)
    book = {}
    frame_followup.record_question(book, *sample())
    evidence = row['operation_evidence']
    evidence['frame_followup'] = frame_followup.investigate(book,key,None,lambda:None,
        has_flow=True, has_endpoint=True, limit=2, application='A')
    row['agent_analysis'] = dict(status='failed')
    calls = []
    def inspect(inputs, item, *args):
        calls.append(item['observation_id'])
        return dict(duration_ns=40, point='layout', point_ns=10, metric='running_ns')
    monkeypatch.setattr(frame_followup,'_inspect',inspect)
    updated = ops.recover_frame_questions(row,key,object(),lambda:None,2)
    assert ops.recover_frame_questions(updated,key,object(),lambda:None,2) is updated
    assert calls == ['f']
    assert evidence['frame_followup']['questions'][0]['status']=='delegated'
    overview['operation_comparison']['rows']=[updated]
    analysis_focus.publish(overview, receipt, final=True)
    main=overview['main_agent']
    assert main['completion']=='open'
    check=main['review']['operations'][0]
    assert check['frame_followup']['reads']==1
    assert check['frame_followup']['questions'][0]['status']=='partial'
    assert set(check['gaps'])=={'frame_followup','investigation'}
    assert updated['operation_evidence']['frame_followup']['questions'][0]['fact']['point']=='layout'
    assert '补查取得' not in overview['agent_version_summary']['html']


def test_cancelled_fallback_propagates_and_keeps_original(monkeypatch):
    row, _, _ = comparison()
    book = {}
    frame_followup.record_question(book, *sample())
    first = frame_followup.investigate(book,operation_key(row),None,lambda:None,
        has_flow=True, has_endpoint=True, limit=2, application='A')
    row['operation_evidence']['frame_followup'] = first
    row['agent_analysis'] = dict(status='succeeded')
    def cancel():
        raise native_unit.NativeUnitCancelled('cancelled')
    assert ops.recover_frame_questions(row,operation_key(row),object(),cancel,2) is row
    row['agent_analysis']['status']='failed'
    with pytest.raises(native_unit.NativeUnitCancelled):
        ops.recover_frame_questions(row,operation_key(row),object(),cancel,2)
    assert first['questions'][0]['status']=='delegated'


def test_custom_measured_question_does_not_hide_failed_version_or_repeat_prompt():
    row, receipt, overview = comparison()
    row['operation_evidence']['focus_measurements']=[]
    row.update(target_count=1, baseline_count=1)
    question=dict(id='Q', goal='count',topic='private text',operations=receipt['selected'],
                  metric='jank',explicit=True,markers=[])
    receipt.update(custom=True,policy='version-goal/7',questions=[question],deferred=[])
    overview['agent_version_summary'].update(synthesis_status='partial')
    analysis_focus.publish(overview, receipt, final=True)
    focus=overview['analysis_focus']
    assert focus['answers'][0]['status']=='answered'
    assert focus['completion']=='open'
    outcome=goal_review.delivery(dict(overview=overview))
    assert '版本' in str(outcome) and 'private text' not in str(outcome)
    overview['agent_version_summary'].pop('synthesis_status')
    analysis_focus.publish(overview,receipt,final=True)
    assert overview['analysis_focus']['completion']=='answered'


def test_explicit_resume_routes_only_failed_steps_on_current_admitted_revision():
    row, receipt, overview = comparison()
    key = operation_key(row)
    receipt.update(deep_operations=[key])
    row['agent_analysis'] = dict(status='succeeded')
    revision = row['operation_evidence']['operation_summary']
    revision['last_attempt'] = dict(status='unavailable',phase='revised')
    analysis_focus.publish(overview,receipt,final=True)
    main = overview['main_agent']
    assert ops.resume_actions(main,[row]) == (set(),{key})
    assert ops.resume_actions(dict(main,deep_operations=[]),[row]) == (set(),set())
    row['agent_analysis']['status']='partial'
    analysis_focus.publish(overview,main,final=True)
    main = overview['main_agent']
    assert ops.resume_actions(main,[row]) == ({key},set())
    revision['input_id']='changed'
    assert ops.resume_actions(main,[row]) == (set(),set())
    revision['last_attempt']['status']='succeeded'
    row['agent_analysis']['status']='succeeded'
    overview['agent_version_summary']['preliminary']=True
    analysis_focus.publish(overview,main,final=True)
    assert ops.resume_actions(overview['main_agent'],[row]) == (set(),set())


def test_version_warning_retry_is_bound_to_current_revision():
    from perfsage.vnext.version_summary import reusable_version
    _, receipt, overview = comparison()
    version = overview['agent_version_summary']
    version.update(editor_receipt=dict(status='published_with_warning'),finding_ir=dict(input_id='V',items=[]))
    analysis_focus.publish(overview,receipt,final=True)
    step, = overview['main_agent']['review']['next_steps']
    assert step['action']=='version_review' and step['gaps']==['version_warning']
    assert reusable_version(version,None) and reusable_version(version,'older')
    assert not reusable_version(version,step['input_id'])
    version['editor_receipt']['status']='langchain_verified'
    assert reusable_version(version,step['input_id'])
    assert not reusable_version(dict(version,synthesis_status='partial'),None)
