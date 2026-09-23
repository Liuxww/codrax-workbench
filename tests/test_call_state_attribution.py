from perfsage.function_change import change_title
from perfsage.single_dataset_findings import call_title
from perfsage.call_states import call_action
from perfsage.operation_comparison import comparison_title
from perfsage.scope_evidence import compact_evidence
from perfsage.scoped_preview import display_problem


def test_sleep_growth_is_waiting_not_function_running_growth():
    pairs=[dict(target=dict(total_ms=100,states_ms={'running':5,'sleep':95}),
                baseline=dict(total_ms=20,states_ms={'running':5,'sleep':15}))]
    title=change_title(['arbitraryFunction'],'slower_calls',pairs)
    assert 'Sleep等待增加 80 ms' in title and 'Running执行增加' not in title
    assert '上游线程' in call_action('arbitraryFunction',[pairs[0]['target']])
    pairs[0]['target']['states_ms']['running']=15
    assert 'Running执行增加 10 ms' in change_title(['arbitraryFunction'],'slower_calls',pairs)
    assert 'Sleep等待增加 80 ms' in change_title(['arbitraryFunction'],'slower_calls',pairs)


def test_function_name_cannot_replace_state_evidence():
    title=call_title(['call','main',['binder']], [dict(count=1,total_ms=80,states_ms={'running':80,'sleep':0})])
    assert 'Running执行' in title and 'Sleep等待' not in title
    unknown=call_title(['call','main',['wait']], [dict(count=1,total_ms=80)])
    assert '执行/等待构成未明确' in unknown
    assert '执行/等待构成未明确' in change_title(['wait'],'slower_calls')


def test_operation_comparison_and_saved_report_keep_state_semantics():
    problem=dict(evidence=[dict(signature=['call','main',['binder']])],
        operation_comparison=dict(metrics=[
            dict(label='调用经过时间',unit='ms',target_values=[100],baseline_values=[20]),
            dict(label='Running执行',unit='ms',target_values=[5],baseline_values=[5]),
            dict(label='Sleep等待',unit='ms',target_values=[95],baseline_values=[15])]))
    title=comparison_title(problem)
    assert 'Sleep等待样本中位数增加 80.00 ms' in title
    assert 'Running执行' not in title
    assert display_problem(problem)['title']==title
    assert 'Sleep等待' in compact_evidence(problem,headline=True)
    problem['operation_comparison']['metrics']=problem['operation_comparison']['metrics'][:1]
    assert '执行/等待构成未明确' in comparison_title(problem)
