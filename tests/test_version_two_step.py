from contextlib import nullcontext
import json
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader
import pytest

from perfsage.vnext import summary_agent, version_summary
from perfsage.vnext.contracts import stable_id
from perfsage.vnext.version_comparison_scope import _missing_steps


def test_extra_repeat_is_excluded_only_between_confirmed_steps():
    target = [(1,'open'),(2,'scroll'),(3,'details'),(4,'scroll'),(5,'quit')]
    baseline = [(1,'open'),(2,'scroll'),(3,'details'),(4,'quit')]
    assert _missing_steps(target,baseline) == {'target': {4}, 'baseline': set()}
    assert _missing_steps([(1,'scroll'),(2,'scroll')],[(1,'scroll')]) == {
        'target': set(), 'baseline': set()}


def test_version_reuses_operation_findings_without_resending_other_frame_answers():
    frames = [dict(target_frame=dict(observation_id=ref), answer_markdown='saved '+ref)
              for ref in ('representative','other')]
    analysis = dict(frame_comparisons=frames)
    projected = version_summary._operation_frame_handoff(analysis,[dict(frame_refs=['representative'])])
    assert [frame['answer_markdown'] for frame in projected] == ['saved representative']
    assert len(version_summary._operation_frame_handoff(analysis,[])) == 2


def test_version_report_rolls_up_ranked_structured_comparisons(tmp_path):
    path = tmp_path/'input.jsonl'
    path.write_text('{}\n',encoding='utf8')
    context = SimpleNamespace(run=tmp_path, publication_guard=nullcontext, manifest=dict(run_id='example',
        config=dict(report_summary_scope='version', summary_architecture='langchain-framewise-codrax/1')))
    ranked = dict(example=dict(metric='layout',delta=2_000_000,baseline=dict(value=1_000_000),
                              current=dict(value=3_000_000,caliber='closed_sync_span')),sample_count=1)
    row = dict(app_name='app',test_scene_name='case',atom_scene_operation='open',
               operation_evidence=dict(codrax_ranked_comparisons=[ranked]),
               agent_analysis=dict(status='succeeded',frame_comparisons=[dict(answer_markdown='旧文字')]))
    result = dict(overview=dict(operation_comparison=dict(rows=[row])),report_layout=dict(has_baseline=True))
    summary = version_summary.add_investigation(context,result,(path,1),None)['overview']['agent_version_summary']

    assert '代表差值 +2.000 ms' in summary['html'] and '丢帧因果待核实' in summary['html']
    assert '旧文字' not in summary['html']

    row.update(frame_count_delta=3,operation_evidence=dict(codrax_ranked_comparisons=[ranked],
        operation_summary=dict(items=[dict(text='主线程等待更长，记录影响 4.000 ms；该量不是整帧耗时。')])))
    result['overview']['version_comparison']=dict(target_frame_count=7,baseline_frame_count=5,frame_count_delta=2)
    path.write_text('{}\n',encoding='utf8')
    summary=version_summary.add_investigation(context,result,(path,1),None,allow_trace_supplement=False
        )['overview']['agent_version_summary']
    assert summary['generation_mode']=='deterministic_published_operation_findings'
    assert '目标 7 帧，基线 5 帧，净增 2 帧' in summary['html']
    assert '主线程等待更长' in summary['html'] and 'data-version-operation-row="0"' in summary['html']
    assert '影响 4.000 ms。' in summary['html'] and '该量不是整帧耗时' not in summary['html']
    assert '代表差值' not in summary['html']


def test_two_step_uses_saved_ranges_and_publishes_account(tmp_path, monkeypatch):
    steps = {
        ('target', 'one-side'): ('open',),
        ('target', 'matched'): ('open', 'extra', 'no-trace', 'behavior'),
        ('baseline', 'matched'): ('open', 'no-trace', 'behavior'),
    }
    scopes = [
        dict(test_case_name='case', test_case_execution_id=execution, side=side,
             operation_name=name, operation_index=position)
        for (side, execution), names in steps.items() for position, name in enumerate(names, 1)
    ]
    rows = []
    frames = []
    for name, executions in {
        'open': [
            dict(execution_id='one-side', status='different'),
            dict(execution_id='matched', status='comparable',
                 stages=[dict(windows={'target': [0, 20], 'baseline': [0, 20]})]),
        ],
        'extra': [dict(execution_id='matched', status='different')],
        'no-trace': [dict(execution_id='matched', status='unverified',
                          coverage_gaps={'baseline': {'operation': 'trace_missing'}})],
        'behavior': [dict(execution_id='matched', status='different', event_scope_complete=True,
                          observed_windows={'target': [0, 20], 'baseline': [0, 20]},
                          source_ids={'target':['target'],'baseline':['baseline']},
                          behavior=dict(application_difference=True))],
    }.items():
        operation_id = stable_id('operation', ('app', 'case', name))
        rows.append(dict(app_name='app', test_scene_name='case', atom_scene_operation=name,
            operation_evidence=dict(execution_flow=dict(catalog_coverage={'target': True, 'baseline': True},
                                                       executions=executions)),
            agent_analysis=dict(status='succeeded', summary_architecture='langchain-framewise-codrax/1',
                                conclusion='已有操作结论')))
        for decision in executions:
            execution = decision['execution_id']
            frames.append(dict(operation_id=operation_id, scope=dict(test_case_execution_id=execution,platform='aosp'),
                metric_kind='jank', side='target', source_id='target', observation_id=name + execution,
                start_ns=1+len(frames), end_ns=10+len(frames)))
    frames.append(dict(frames[1], side='baseline', source_id='baseline', observation_id='baseline-open'))
    path = tmp_path / 'input.jsonl'
    path.write_text('\n'.join(json.dumps(row) for row in [{}, *frames]) + '\n', encoding='utf8')

    def invoke(*args, **kwargs):
        pytest.fail('缺少可编辑事实的版本总结应直接保留确定性结果')
    monkeypatch.setattr(summary_agent, 'invoke_summary', invoke)
    context = SimpleNamespace(run=tmp_path, publication_guard=nullcontext, manifest=dict(run_id='example',
        config=dict(report_summary_scope='version'), local_scopes=scopes,
        sources=[dict(source_id=side,platform='guest') for side in ('target','baseline')]))
    result = dict(overview=dict(operation_comparison=dict(rows=rows),
        version_comparison=dict(target_frame_count=5, baseline_frame_count=1, frame_count_delta=4,
                                frame_count_delta_ratio=400)),
        report_layout=dict(has_baseline=True))
    settings = dict(endpoints=[dict(id='test')])
    updated = version_summary.add_investigation(context, result, (path, len(frames) + 1), settings)
    account = updated['overview']['version_execution_account']
    assert [row['delta'] for row in account['removed'].values()] == [1, 1, 1]
    assert account['comparable']['delta'] == 1
    assert account['behavior']['delta'] == 0
    assert '卓易通客体' in account['platform_coverage']
    assert updated['overview']['agent_version_summary']['transport'] == 'saved-operation-findings/1'
    assert updated['overview']['agent_version_summary']['editor_receipt']['status'] == 'deterministic'
    template = Environment(loader=FileSystemLoader('templates'), autoescape=True).get_template('pages/overview.html')
    html = template.render(report_data=updated, layout=dict(has_baseline=True))
    assert '剔除' not in html
    assert '应用行为缺段 +1 帧' not in html
    assert '已确认可比 +0 帧' not in html
    assert '查看各平台覆盖' not in html
    assert '执行与采集范围对账' not in html
    assert '版本结论与主要发现' not in html
    assert 'data-fit-version-summary' in html
    assert '丢帧净差为 0' not in html

    path.write_text('\n'.join(json.dumps(row) for row in [{}, *frames]) + '\n', encoding='utf8')
    updated = version_summary.add_investigation(context, result, (path, len(frames) + 1), None,
                                                allow_trace_supplement=False)
    assert updated['overview']['version_execution_account'] == account
    saved = updated['overview']['agent_version_summary']
    assert saved['generation_mode']=='deterministic_saved_operations'
    assert '丢帧净差为 0' not in saved['html']


def test_version_includes_a_saved_frame_group_cpu_finding():
    row = dict(operation_evidence=dict(comparison_ledger=dict(frame_cpu=[
        dict(basis='comparable_group',identity='jank',frame_id=10,candidates=[21,22],
             uncovered_ns=[0,0,0],running=dict(focal_ns=5_000_000,mean_ns=3_000_000,delta_ns=2_000_000))
    ])))
    finding, = version_summary._saved_findings(row)
    assert finding['target_frames']==1 and finding['verified_delta'] is None
    assert finding['duration_ns']==2_000_000 and finding['frame_refs']==['jank']
    assert '基线候选组均值' in finding['evidence_scope']
    assert '目标帧 10' in finding['evidence_detail']
    assert '5.000 ms' in finding['evidence_detail'] and '3.000 ms' in finding['evidence_detail']
    row.update(atom_scene_operation='open',frame_count_delta=1,target_count=2,baseline_count=1)
    rendered = version_summary._deterministic_version_summary(
        dict(comparable=dict(target=2,baseline=1,delta=1)),[row],
        [dict(operation=row,operation_findings=[finding])])['html']
    assert '已确认的共同阶段内' not in rendered and '各操作 ' not in rendered
    assert '原始差值' not in rendered and 'open，涉及 1 个目标丢帧样本' in rendered
    assert '。目标帧 10' in rendered and '<p>目标帧 10' not in rendered
    assert '有保存发现的操作' not in rendered and '同一帧可能涉及多项差异' not in rendered
