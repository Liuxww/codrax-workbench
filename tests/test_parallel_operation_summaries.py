"""Operation composition may finish out of order. Publication must not."""
from threading import Barrier, Event, get_ident
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext import operation_agent_summary as ops, operation_summary, single_version_summary as single
from test_operation_agent_summary import setup


def test_large_batch_limits_concurrency_without_dropping_operations():
    batch = Barrier(6)

    def compose(index):
        batch.wait(5)
        return index, get_ident()

    rows = ops.map_operation_rows(range(12), compose, candidates=12, phase='extra')
    assert [index for index, _ in rows] == list(range(12))
    assert len({worker for _, worker in rows}) == 6


def test_cancellation_during_revision_does_not_publish_partial_results(monkeypatch):
    context = SimpleNamespace(manifest={})
    rows = [dict(app_name='a', test_scene_name='s', atom_scene_operation=name) for name in ('A', 'B')]
    groups = [dict(row, agent_analysis={}) for row in rows]
    result = dict(overview=dict(operation_comparison=dict(rows=rows), main_agent={'policy': 'version-goal/14'},
                                trace_frame_analysis=dict(groups=groups)))
    ready = Barrier(2)

    def revise(row, *args, **kwargs):
        ready.wait(5)
        if row['atom_scene_operation'] == 'B':
            raise native_unit.NativeUnitCancelled('cancelled')
        return dict(row, operation_evidence={'completed': True})

    monkeypatch.setattr(single, '_operation_settings', lambda *_: None)
    monkeypatch.setattr(operation_summary, 'compose_operation_summary', revise)
    monkeypatch.setattr(single, 'finalize_version', lambda *_: pytest.fail('premature publication'))
    with pytest.raises(native_unit.NativeUnitCancelled):
        single.refresh_investigation_summaries(context, result, lambda: None)
    assert all('operation_evidence' not in row for row in rows)


@pytest.fixture
def reverse_completion(monkeypatch):
    finished = []
    second = Event()

    def compose(row, settings, check, *, has_baseline, investigation=None, **kwargs):
        name = row['atom_scene_operation']
        if investigation is not None:
            assert investigation['owner'] == name
        if name == 'Op0':
            assert second.wait(3), 'second operation did not run concurrently'
        finished.append(name)
        if name == 'Op1':
            second.set()
        summary = dict(phase='revised' if investigation else 'first', overview=dict(text=name),
                       last_attempt=dict(status='succeeded'))
        return dict(row, operation_evidence=dict(row['operation_evidence'], operation_summary=summary))

    monkeypatch.setattr(operation_summary, 'compose_operation_summary', compose)
    return finished


@pytest.mark.parametrize('revised', [False, True])
@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
def test_single_version_handoff_after_all_operations(tmp_path, monkeypatch, reverse_completion, revised, platform):
    rows = [dict(app_name='a', test_scene_name='s', atom_scene_operation=name,
                 operation_evidence=dict(summary_html=name)) for name in ('Op0', 'Op1')]
    context = SimpleNamespace(run=tmp_path, manifest=dict(config={}), report_platform=platform)
    groups = [dict(row, agent_analysis=dict(owner=row['atom_scene_operation'])) for row in reversed(rows)]
    result = dict(overview=dict(operation_comparison=dict(rows=rows), agent_version_summary={},
                                trace_frame_analysis=dict(groups=groups)))
    monkeypatch.setattr(single, '_operation_settings', lambda ctx: {'enabled': True})
    monkeypatch.setattr(single, '_supplement_unmeasured_samples', lambda ctx, result, *_: result)
    directory = tmp_path / 'platforms' / platform / 'version-summary'
    directory.mkdir(parents=True)
    (directory / 'single-version-evidence.json').write_text('{}')
    calls = []

    def finalize(ctx, result, check):
        assert reverse_completion == ['Op1', 'Op0']
        calls.append([r['operation_evidence']['operation_summary']
                      for r in result['overview']['operation_comparison']['rows']])
        return result

    monkeypatch.setattr(single, 'finalize_version', finalize)
    run = single.refresh_investigation_summaries if revised else single.edit_summaries
    run(context, result, lambda: None)
    assert len(calls) == 1
    assert [s['overview']['text'] for s in calls[0]] == ['Op0', 'Op1']
    assert {s['phase'] for s in calls[0]} == {'revised' if revised else 'first'}


@pytest.mark.parametrize('revised', [False, True])
def test_paired_composition_keeps_row_order(tmp_path, monkeypatch, reverse_completion, revised):
    context, result = setup(tmp_path, [3, 2], executables=2 if revised else 0)
    context.manifest['config'].update(summary_architecture='langchain-framewise-codrax/1')
    rows = result['overview']['operation_comparison']['rows']
    if revised:
        result['overview']['operation_summary_completed_stages'] = [1, 2, 6]
        for row in rows:
            row['operation_evidence'] = dict(summary_html='已有测量', execution_flow=dict(windows={'pair':[0,1]},
                executions=[]), operation_summary=dict(phase='first', overview=dict(text='初稿',refs=[]),items=[]))
    monkeypatch.setattr(ops, 'model_settings', lambda *_: None)
    monkeypatch.setattr(ops.version_summary, '_version_scope', lambda *_: False)
    monkeypatch.setattr(ops, '_run', lambda ctx, op, *args, **kw: dict(status='succeeded',
        owner=op['atom_scene_operation'], frame_decisions=dict(selected=[], schema='frame-decisions/2',
        decisions={}), frame_comparisons=[]))
    output = ops.add_summaries(context, result, resume_investigation=revised)
    assert reverse_completion == ['Op1', 'Op0']
    summaries = [r['operation_evidence']['operation_summary']
                 for r in output['overview']['operation_comparison']['rows']]
    assert [s['overview']['text'] for s in summaries] == ['Op0', 'Op1']
    assert {s['phase'] for s in summaries} == {'revised' if revised else 'first'}
