"""The agent sees all peer runs, without assigning unbound frames to missing steps."""
import json
from types import SimpleNamespace

import pytest

from perfsage.vnext import summary_agent
from perfsage.vnext.operation_agent_summary import select
from perfsage.vnext.operation_count_projection import operation_comparison
from perfsage.vnext.operation_coverage import execution_lookup, operation_execution_coverage
from perfsage.vnext.operation_summary import compose_operation_summary, inspect_operation_summary
from perfsage.vnext.single_version_summary import SCHEMA
from test_operation_index_coverage import unbound


SETTINGS = dict(enabled=True, endpoints=[dict(id='local', model='fixture', url='https://offline.invalid')])


def four_runs(tmp_path, dual, platform='aosp', last=5):
    sources, scopes = [], []
    runs = [('target', run, size) for run, size in zip('ABCD', (10,10,10,last))]
    if dual:
        runs.append(('baseline','D',10))
    for side, run, size in runs:
        root = tmp_path/side/('音乐_'+run)
        common = dict(side=side, source_id=side+run, data_directory=str(root),
                      test_case_name='音乐', test_case_execution_id=run)
        sources.append(dict(common, path=str(root/'hitrace'/'a.sys'), status='observed'))
        scopes.extend(dict(common, operation_name='滑动', operation_index=i, start_us=i*10, end_us=i*10+5)
                      for i in range(1,size+1))
    coverage = operation_execution_coverage(sources, scopes, include_sequences=True)
    frames = [unbound(source,1,platform) for source in sources[3:]]
    comparison = operation_comparison(frames,1,int(dual),executions=execution_lookup(coverage))
    row, = comparison['rows']
    row['operation_evidence'] = dict(summary_html='<p>目标有 1 帧丢帧。</p>')
    if not dual:
        row['operation_evidence']['schema'] = SCHEMA
    return row, coverage


@pytest.mark.parametrize('platform', ['aosp','harmony','guest'])
def test_unbound_flat_comparison_keeps_peers_and_limits_case(tmp_path, platform):
    row, coverage = four_runs(tmp_path, True, platform)
    comparison = dict(status='available', rows=[row])
    selected, = select(dict(operation_comparison=comparison))
    assert selected['frame_count_delta'] == 0 and selected['unbound'] and selected['index_gaps']
    runs = coverage['operation_index_coverage']
    runs.append(dict(runs[0], test_case_name='阅读'))
    runs[0].update(display_execution_id=None, capture_label='采集一')

    def prepare():
        return inspect_operation_summary(row, SETTINGS, lambda: None, has_baseline=True,
                                         investigation=None, execution_coverage=coverage)
    initial = prepare()
    fact, = [f for f in initial['payload']['facts'].values() if f['kind']=='case_execution_coverage']
    assert [r['index_count'] for r in fact['executions']] == [10,10,10,5,10]
    assert fact['executions'][0]['execution_id'] is None and fact['executions'][0]['capture_label']=='采集一'
    assert fact['executions'][-1]['side']=='baseline'
    assert fact['unbound_frames'][0]['missing_ranges']==[[6,10]]
    assert fact['unbound_frames'][0]['reason']=='frame_outside_operation_intervals'
    assert 'execution_assessment' in initial['prompt']
    runs[1]['operation_indices'] = [1,2]
    assert initial['input_id'] != prepare()['input_id']


def test_planner_can_choose_unbound_rows_without_treating_gaps_as_failures(tmp_path, monkeypatch):
    from perfsage.vnext.analysis_focus import plan
    row, _ = four_runs(tmp_path, False)
    ops = select(dict(operation_comparison=dict(status='available', rows=[row])), has_baseline=False)
    context = SimpleNamespace(manifest=dict(config=dict(workbench_agent_policy='version-goal/14')))

    async def request(config, prompt, evidence, check, **kwargs):
        record, = evidence['catalogue']['rows']
        assert record['unbound'] and record['index_gaps'] and '仍可调查帧内瓶颈' in prompt
        return dict(priorities=[dict(index=1,check='bottleneck')])
    monkeypatch.setattr(summary_agent,'request_operation_json',request)
    receipt, selected = plan(context, SETTINGS, ops, [], lambda:None, single=True)
    assert receipt['status']=='planned' and selected==ops


@pytest.mark.parametrize('dual,graph', [(False,True),(True,True),(True,False)])
def test_agent_can_publish_execution_review_without_performance_claims(tmp_path, monkeypatch, dual, graph):
    row, coverage = four_runs(tmp_path, dual)
    settings = dict(SETTINGS, operation_harness='langgraph' if graph else None)
    review = '目标 D 轮仅记录 5 步，其他三轮均记录 10 步。缺少第 6 至 10 步，可能中断或漏记，1 帧未绑定。'

    async def request(config, prompt, evidence, check, **options):
        ref, = [r for r,f in evidence['facts'].items() if f['kind']=='case_execution_coverage']
        if not graph:
            return dict(items=[], execution_assessment=review)
        from perfsage.vnext.operation_graph import investigate
        async def invoke(model, messages):
            assert '调查与发现' in messages[0].content and 'execution_assessment' in messages[0].content
            assert ref in json.loads(messages[1].content)['facts']
            return SimpleNamespace(content=json.dumps(dict(items=[],execution_assessment=review)), tool_calls=[])
        return await investigate(SimpleNamespace(bind=lambda **kw: 'writer'), [SimpleNamespace(content=prompt)],
                                 {}, evidence, invoke, options['agent_validator'], check)

    monkeypatch.setattr(summary_agent, 'request_operation_json', request)
    result = compose_operation_summary(row, settings, lambda: None, has_baseline=dual, execution_coverage=coverage)
    summary = result['operation_evidence']['operation_summary']
    assert summary['last_attempt']['status']=='succeeded', summary['last_attempt']
    assert not summary.get('validation_warning')
    assert summary['show_operation_overview'] and summary['overview']['text'].count(review)==1
    assert summary['overview']['refs'] and not summary['items']
    assert summary['finding_ir']['bindings'][summary['overview']['refs'][0]]['fact']['kind']=='case_execution_coverage'


def test_unbound_operation_reaches_frame_investigation_and_revision(tmp_path, monkeypatch):
    from perfsage.vnext import operation_agent_summary as ops
    from test_operation_agent_summary import setup

    context, result = setup(tmp_path,[0],executables=1)
    context.manifest['config'].update(summary_architecture='langchain-framewise-codrax/1',
                                      report_summary_scope='operation')
    row, coverage = four_runs(tmp_path, True)
    result['overview'].update(operation_execution_coverage=coverage,
                              operation_comparison=dict(status='available', rows=[row]))
    for record in result['findings'].rows:
        record['scope'] = dict(application='app',test_case_name='音乐',test_case_execution_id='D',
                               operation_binding_reason='frame_outside_operation_intervals')
    calls = []
    def run(context, operation, *args, **kwargs):
        calls.append((operation['single_frame_only'], operation['execution_flow']))
        return dict(status='succeeded', frame_comparisons=[])

    async def request(config, prompt, evidence, check, **kwargs):
        ref, = [r for r,f in evidence['facts'].items() if f['kind']=='case_execution_coverage']
        calls.append(evidence['phase'])
        return dict(overview='两侧各有 1 帧未绑定。',overview_refs=[ref], items=[],
                    execution_assessment='目标 D 缺第 6 至 10 步，需要核实记录是否完整。')
    monkeypatch.setattr(ops, '_run', run)
    monkeypatch.setattr(ops, 'model_settings', lambda *_: SETTINGS)
    monkeypatch.setattr(summary_agent, 'request_operation_json', request)
    output = ops.add_summaries(context,result)
    assert calls==['first',(True,None),'revised']
    updated, = output['overview']['operation_comparison']['rows']
    assert '目标 D 缺第 6 至 10 步' in updated['operation_evidence']['operation_summary']['overview']['text']


@pytest.mark.parametrize('review', ['', '目标 D 缺第 6 至 10 步，可能存在执行中断。'])
def test_frame_evidence_survives_with_or_without_agent_assessment(tmp_path, monkeypatch, review):
    row, coverage = four_runs(tmp_path, False)
    row['operation_statistics'] = dict(retained_statistics=[dict(title='测量负载', root_cause_id='function_load',
        root_group_ref='load', statistics=dict(target_frames=1, target_ns=42000000, roots=[dict(function='measure')]))])
    async def request(config, prompt, evidence, check, **kwargs):
        from perfsage.vnext.operation_graph import investigate
        ref, = [r for r,f in evidence['facts'].items() if f['kind']=='preanalysis_root']
        async def invoke(model, messages):
            stage = messages[0].content.split('】')[0][1:]
            answer = {
                '调查与发现':dict(items=[dict(finding='测量负载',refs=[ref])],execution_assessment=review),
                '核心瓶颈筛选':{'0':dict(decision='P1',role='core',reason='占用时间长',business='测量',mechanism='执行负载')},
                '正式成文':dict(overview='耗时集中在界面测量。',items=[
                    dict(index=0,title='界面测量（measure）涉及 1 帧',text='测量负载累计 42 ms。')]),
            }[stage]
            return SimpleNamespace(content=json.dumps(answer), tool_calls=[])
        return await investigate(SimpleNamespace(bind=lambda **kw: 'writer'), [SimpleNamespace(content=prompt)],
                                 {}, evidence, invoke, kwargs['agent_validator'], check)
    monkeypatch.setattr(summary_agent, 'request_operation_json', request)
    result = compose_operation_summary(row, SETTINGS, lambda:None, has_baseline=False, execution_coverage=coverage)
    summary = result['operation_evidence']['operation_summary']
    assert summary['last_attempt']['status']=='succeeded', summary['last_attempt']
    assert '42 ms' in summary['items'][0]['text']
    assert ('目标 D' in summary['overview']['text']) == bool(review)
