"""Operation composition may finish out of order. Publication must not."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BoundedSemaphore, Event, get_ident
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext import operation_agent_summary as ops, operation_summary, single_version_summary as single
from test_operation_agent_summary import setup


@pytest.mark.parametrize('paired', [False, True])
def test_completed_operation_revises_before_slow_investigation(tmp_path, monkeypatch, paired):
    from perfsage.vnext import run_publication, summary_framewise, trace_frame_analysis

    context, result = setup(tmp_path, [3, 2], executables=2)
    context.manifest['config'].update(summary_architecture='langchain-framewise-codrax/1')
    result['report_layout'] = dict(has_baseline=paired)
    overview = result['overview']
    overview.update(agent_version_summary=dict(html='first'), operation_summary_completed_stages=[1, 2, 6])
    for row in overview['operation_comparison']['rows']:
        row['operation_evidence'] = dict(summary_html='first', execution_flow=dict(windows={'pair':[0,1]},
            executions=[]), operation_summary=dict(phase='first', overview=dict(text='first',refs=[]),items=[]))
    started = Event()
    revisions = []

    def compose(row, settings, check, *, has_baseline, investigation, **kwargs):
        name = row['atom_scene_operation']
        assert has_baseline == paired
        frame, = investigation['frame_comparisons']
        assert frame['status'] == 'succeeded' and frame['target_observation_id'] == 'target-' + name[-1]
        revisions.append(name)
        if name == 'Op1':
            started.set()
        return dict(row, revised=name)

    def investigate(target):
        if target == 'target-0':
            assert started.wait(5), 'slow investigation blocked the other revision'
        return dict(target_observation_id=target, status='succeeded')

    monkeypatch.setattr(operation_summary, 'compose_operation_summary', compose)
    if paired:
        def run(ctx, operation, *args, **kw):
            frame = investigate('target-' + operation['atom_scene_operation'][-1])
            return dict(status='succeeded', frame_comparisons=[frame])

        monkeypatch.setattr(ops, '_run', run)
        monkeypatch.setattr(ops, 'model_settings', lambda *_: None)
        monkeypatch.setattr(ops.version_summary, '_version_scope', lambda *_: False)
        output = ops.add_summaries(context, result, resume_investigation=True)
    else:
        overview['main_agent'] = dict(goal='single')
        groups = trace_frame_analysis.frame_groups(result)
        monkeypatch.setattr(single, '_operation_settings', lambda *_: None)
        monkeypatch.setattr(summary_framewise.FramewisePlan, 'run',
                            lambda plan, *_: [investigate(target) for target in plan.targets])

        def finalize(ctx, updated, check):
            assert revisions == ['Op1', 'Op0']
            assert updated['overview']['trace_frame_analysis']['finished'] == 2
            return dict(updated, finalized=True)

        monkeypatch.setattr(single, 'finalize_version', finalize)
        output = run_publication._analyze_frames(context, result, groups, cancelled=lambda:False,
            on_progress=None, resume_investigation=True, budget=None)
        assert output['finalized']
    assert revisions == ['Op1', 'Op0']
    assert [row['revised'] for row in output['overview']['operation_comparison']['rows']] == ['Op0', 'Op1']


def test_single_samples_and_resources_share_bounded_query_pool(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from perfsage.vnext import operation_resources

    barrier = Barrier(2)
    seen = []
    sources = [dict(source_id=sid) for sid in ('a', 'b')]
    ctx = SimpleNamespace(run=tmp_path, manifest=dict(config={}, sources=sources), workers=2)
    findings = [dict(id=sid, estimated=False, sample=dict(source_id=sid, kind='function_load',
                thread_id=1, frame_id=2, start_ns=2000, end_ns=3000,
                scope=dict(operation_start_us=1, operation_end_us=4))) for sid in ('a', 'b')]

    @contextmanager
    def borrow(inputs, ids, check):
        assert not inputs.shared_store
        yield inputs.sources

    def capture(source, config, app, lo, hi, run, **kw):
        assert kw['bounded'] and (lo, hi) == (1000, 4000)
        seen.append(('frame', source['source_id']))
        barrier.wait(5)
        return dict(status='unavailable')

    def measure(inputs, request, **kw):
        seen.append(('resource', request['source']['source_id']))
        barrier.wait(5)
        return dict(schema='native-operation-resource-windows/1', windows=[])

    monkeypatch.setattr(single.SummarySourceInputs, 'borrow', borrow)
    monkeypatch.setattr(single.SummarySourceInputs, 'execute', measure)
    monkeypatch.setattr(single, 'investigate_capture', capture)
    monkeypatch.setattr(operation_resources, 'source_platform', lambda *_: 'guest')
    single._trace_samples(ctx, {('app', 'case', 'op'):dict(findings=findings)}, {}, lambda:None, selected_only=True)
    assert sorted(seen) == [(kind, sid) for kind in ('frame', 'resource') for sid in ('a', 'b')]


def test_single_statistics_keep_report_order(tmp_path, monkeypatch):
    from perfsage.vnext import summary_framewise

    context, result = setup(tmp_path, [3, 2])
    context.workers = 2
    operations = ops.select(result['overview'], has_baseline=False, statistics_only=True)
    paths = ops._prepare(context, result, operations, lambda:None)
    ready = Barrier(2)

    def render(plan, *, single_version_sections):
        assert single_version_sections and plan.investigation_scope == 'statistics_only'
        ready.wait(5)
        return plan.operation['atom_scene_operation']

    monkeypatch.setattr(summary_framewise, 'render_operation_statistics', render)
    output = ops.attach_single_version_statistics(context, result, lambda:None, operations=operations, paths=paths)
    assert [row['operation_statistics'] for row in output['overview']['operation_comparison']['rows']] == ['Op0','Op1']


@pytest.mark.parametrize('revised', [False, True])
def test_failed_operation_keeps_siblings_and_version_handoff(tmp_path, monkeypatch, revised):
    rows = [dict(app_name='app', test_scene_name='case', atom_scene_operation=name,
                 operation_evidence=dict(summary_html='已有统计')) for name in ('bad', 'good')]
    if revised:
        rows[0]['operation_evidence']['operation_summary'] = dict(phase='first', overview=dict(text='初稿'))
    groups = [dict(row, agent_analysis=dict(status='succeeded')) for row in rows]
    result = dict(overview=dict(operation_comparison=dict(rows=rows), agent_version_summary={},
                                trace_frame_analysis=dict(groups=groups)))
    context = SimpleNamespace(run=tmp_path, manifest=dict(config={}))
    directory = tmp_path / 'version-summary'
    directory.mkdir()
    (directory / 'single-version-evidence.json').write_text('{}')

    def compose(row, *args, **kwargs):
        if row['atom_scene_operation']=='bad':
            raise KeyError('running')
        return dict(row, operation_evidence=dict(operation_summary=dict(overview=dict(text='成功'))))

    monkeypatch.setattr(single, '_operation_settings', lambda ctx: {'enabled': True})
    monkeypatch.setattr(single, '_supplement_unmeasured_samples', lambda ctx, result, *_: result)
    monkeypatch.setattr(operation_summary, 'compose_operation_summary', compose)
    monkeypatch.setattr(single, 'finalize_version', lambda ctx, result, check: dict(result, finalized=True))
    run = single.refresh_investigation_summaries if revised else single.edit_summaries
    output = run(context, result, lambda: None)
    assert output['finalized']
    bad, good = output['overview']['operation_comparison']['rows']
    assert good['operation_evidence']['operation_summary']['overview']['text']=='成功'
    assert bad['operation_evidence']['summary_html']=='已有统计'
    summary = bad['operation_evidence']['operation_summary']
    attempt = summary['last_attempt']
    assert attempt['status']=='failed' and attempt['error_type']=='KeyError' and 'running' in attempt['error']
    if revised:
        assert summary['overview']['text']=='初稿'


def test_paired_failure_preserves_version_and_completed_operation(tmp_path, monkeypatch):
    from perfsage.reporting import _project_codrax_reports

    context, result = setup(tmp_path, [8, 2], executables=0)
    context.manifest['config']['summary_architecture']='langchain-framewise-codrax/1'
    monkeypatch.setattr(ops, 'model_settings', lambda *_: None)
    compose = operation_summary.compose_operation_summary

    def compose_one(row, *args, **kwargs):
        if row['atom_scene_operation']=='Op0':
            raise KeyError('running')
        return compose(row, *args, **kwargs)

    monkeypatch.setattr(operation_summary, 'compose_operation_summary', compose_one)
    overview = ops.add_summaries(context, result)['overview']
    assert overview['agent_version_summary']['html']
    bad, good = overview['operation_comparison']['rows']
    assert bad['operation_evidence']['operation_summary']['last_attempt']['status']=='failed'
    assert good['operation_evidence']['operation_summary']['overview']['text']
    projected = _project_codrax_reports(overview, True, lambda html:None)
    assert projected['agent_version_summary']['html']
    assert all(r['operation_statistics']['html'] for r in projected['operation_comparison']['rows'])


@pytest.mark.parametrize('workers', [1, 2])
def test_first_draft_cancellation_still_aborts_batch(workers):
    def cancel(row):
        raise native_unit.NativeUnitCancelled('cancelled')

    slots = BoundedSemaphore(workers)
    with pytest.raises(native_unit.NativeUnitCancelled):
        ops.map_operation_rows([{}, {}], cancel, candidates=workers, phase='first', slots=slots)
    assert all(slots.acquire(blocking=False) for _ in range(workers))


def test_platform_draft_and_revisions_share_all_prose_slots(monkeypatch):
    limit = ops.OPERATION_PROSE_WORKERS
    resources = SimpleNamespace(prose_slots=BoundedSemaphore(limit))
    # At the rendezvous every callback is still holding its permit.
    full = []
    ready = Barrier(limit, action=lambda: full.append(not resources.prose_slots.acquire(blocking=False)))

    def compose(row, *args, investigation=None, **kwargs):
        ready.wait(5)
        return dict(row, revised=investigation is not None)

    monkeypatch.setattr(single, '_operation_settings', lambda *_: None)
    monkeypatch.setattr(single, 'finalize_version', lambda ctx, result, check: result)
    monkeypatch.setattr(operation_summary, 'compose_operation_summary', compose)

    def run(platform):
        context = SimpleNamespace(manifest=dict(config={}), report_platform=platform, summary_resources=resources)
        count = 1 if platform == 'harmony' else limit - 1
        rows = [dict(app_name='app', test_scene_name='scene', atom_scene_operation=str(i)) for i in range(count)]
        groups = [dict(row, agent_analysis={}) for row in reversed(rows)]
        result = dict(overview=dict(operation_comparison=dict(rows=rows), agent_version_summary={},
                                    main_agent=dict(policy='version-goal/14'), trace_frame_analysis=dict(groups=groups)))
        summarize = single.edit_summaries if platform == 'harmony' else single.refresh_investigation_summaries
        output = summarize(context, result, lambda: None)
        return [row['revised'] for row in output['overview']['operation_comparison']['rows']]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(run, ('harmony', 'guest'))) == [[False], [True] * (limit - 1)]
    assert full == [True]
    assert all(resources.prose_slots.acquire(blocking=False) for _ in range(limit))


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
