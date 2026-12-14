"""Fixed identities are independent of adaptive cohorts and report prose."""
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext.catalog import Catalog
from perfsage.vnext.frame_card_records import SCHEMA
from perfsage.vnext.frame_problem_index import problem_record, project_index, representative_targets
from perfsage.vnext.result_store import ResultReader
from perfsage.vnext.run_pipeline import ValidatedAnalysis
from perfsage.vnext.run_publication import persist_analysis


def cause(kind='function_load', **fields):
    return dict(root_cause_id=kind, status='supported', root_cause_scope='frame_thread', **fields)


def frame(identity, *causes, side='target', source='trace', vsync=13, environment='guest'):
    return problem_record(dict(observation_id=identity, side=side, source_id=source,
        scope=dict(application='app', platform='aosp', application_environment=environment),
        frame_card=dict(target=dict(vsync_id=vsync, analysis_results=list(causes)))))


def index(*frames):
    return project_index(frames, dict(sources=[]), lambda: False)


def test_incremental_identity_order_and_same_vsync_accounting():
    a = frame('a', cause(primary_function='ShaderCompile [vsyncID:15]', impact_duration_ns=42))
    b = frame('b', cause(function='ShaderCompile', root_cause='unrelated title', thread_role='render'))
    c = frame('c', cause(function='DecodeImage'))
    group, = index(a, b)['groups']
    assert group['members'] == ['a', 'b'] and group['affected_metric_count'] == 1
    assert group in index(c, a, b)['groups']
    assert index(c, a, b) == index(b, a, c)
    assert index(a, frame('b', cause(function='ShaderCompile'), source='other'))['groups'][0]['affected_metric_count'] == 2
    assert len(index(frame('x', cause(function='GLES2'), cause(function='GLES3')))['groups']) == 2


@pytest.mark.parametrize('environment', ['guest','host','aosp','harmony'])
def test_statistics_use_one_peak_per_logical_frame_and_preserve_identity(environment):
    def item(identity, amount, *, vsync=13, source='t', execution='run-1', side='target'):
        return dict(frame(identity, cause('cpu_supply', thread_role='main', impact_duration_ns=amount),
                          source=source, vsync=vsync, environment=environment, side=side),
                    execution_id=execution)

    rows = [item('a', 4), item('b', 11), item('c', 0, vsync=14),
            item('d', None, vsync=15), item('e', 7, source='u'), item('f', 10, source='v', execution='run-2'),
            item('g', 100, side='baseline'), item('h', None, execution=None, vsync=16, side='baseline')]
    rows[1]['causes'].append(cause('cpu_supply', thread_role='main', impact_duration_ns=6))
    result = index(*rows)
    assert result == index(*reversed(rows))
    group, = result['groups']
    original, = index(item('a', 18, execution='another'))['groups']
    for key in ('id','signature','history_identity'):
        assert group[key] == original[key]
    assert group['affected_metric_count'] == 5 and group['baseline_frame_count'] == 2
    assert group['statistics']['target'] == dict(frames=5, sources=3, executions=2,
        measured_frames=4, median_impact_ns=7, p95_impact_ns=11, peak_impact_ns=11)
    assert group['statistics']['baseline'] == dict(frames=2, sources=1, executions=None,
        measured_frames=1, median_impact_ns=100, p95_impact_ns=100, peak_impact_ns=100)
    assert result['representatives'][0]['observation_id'] == 'b'


def test_statistics_missing_or_negative_impact_and_unidentified_frames():
    items = [frame(str(i), cause('cpu_supply', thread_role='main', impact_duration_ns=amount), vsync=None)
             for i,amount in enumerate([None,-1])]
    group, = index(*items)['groups']
    empty = dict(measured_frames=0, median_impact_ns=None, p95_impact_ns=None, peak_impact_ns=None)
    assert group['statistics']['target'] == dict(empty, frames=2, sources=1, executions=None)
    assert group['statistics']['baseline'] == dict(empty, frames=0, sources=0, executions=0)
    rows = [frame(str(i),cause('cpu_supply', thread_role='main', impact_duration_ns=i),vsync=i)
            for i in range(1,21)]
    stats = index(*rows)['groups'][0]['statistics']['target']
    assert (stats['median_impact_ns'],stats['p95_impact_ns'],stats['peak_impact_ns']) == (10,19,20)


def test_gap_counts_are_distinct_frames_per_reason_without_synthetic_paths():
    def load(reason):
        detail = dict(name='draw')
        if reason:
            detail['call_path_gap'] = reason
        return cause(function_detail=detail, thread_role='main')
    rows = [frame('a', load('mixed_paths')), frame('b', load('mixed_paths'), load('incomplete_chain')),
            frame('c', load('mixed_paths'), vsync=18), frame('d', load(None), side='baseline')]
    result = index(*rows)
    assert result['issues'] == []
    group, = result['groups']
    assert group['statistics']['target']['path_gaps'] == {'mixed_paths':2,'incomplete_chain':1}
    assert group['statistics']['baseline']['path_gaps'] == {'unavailable':1}
    assert group['id'] == index(frame('e', load(None)))['groups'][0]['id']


def test_five_families_use_structured_subjects_and_keep_gaps():
    sleep = dict(blocked_function='load', blocker_thread_name='binder:12_1',
                 root_cause=dict(mechanism='function_load', function='parse', status='supported'))
    item = frame('a', cause(function='draw'), cause('cpu_scheduling_delay', thread_role='main'),
                 cause('java_monitor', lock_group=['java_monitor', 'ClassA']),
                 cause('io_blocking', io_detail=dict(file='/app/foo', file_identity_kind='path')),
                 cause('sleep_dependency', sleep_detail=sleep))
    other = frame('b', cause('sleep_dependency', sleep_detail=dict(sleep, blocker_thread_name='binder:21_4')),
                  cause('cpu_scheduling_delay', thread_role='render'))
    result = index(item, other, frame('c', cause('io_blocking', io_detail=dict(file='1:2', file_identity_kind='device_inode'))),
                   frame('d', cause(function='draw', source='llm')),
                   frame('e', cause(function='draw', source='codrax_agent')),
                   frame('f', cause('java_monitor', lock_group=['java_monitor','ClassB'], causal_claim=False)))
    assert len(result['groups']) == 6
    assert result['gaps']['unassigned'] == ['c','d','e','f']
    assert next(g for g in result['groups'] if g['mechanism']=='sleep_dependency')['members'] == ['a','b']
    assert all(g['status']=='candidate' for g in result['groups'])


def test_platform_boundaries_and_missing_environment():
    load = cause(function='measure')
    records = [frame(env, load, environment=env) for env in ('guest','aosp','harmony','host')]
    unknown = frame('unknown', load, environment=None)
    assert index(unknown)['gaps']['environment_unknown'] == ['unknown']
    result = project_index([*records,unknown], dict(sources=[dict(source_id='trace', platform='guest')]), lambda:False)
    assert len(result['groups']) == 4
    assert next(g for g in result['groups'] if g['signature']['environment']=='guest')['members'] == ['guest','unknown']
    with pytest.raises(native_unit.NativeUnitRejected, match='unique observations'):
        index(unknown,unknown)


def test_partial_evidence_and_cancellation():
    row = frame('one', cause(function='draw'), cause('io_blocking'),
                dict(cause(function='parse'), root_cause_scope='other_thread'))
    result = index(row)
    assert result['gaps'] == {'owner_unresolved': ['one'], 'subject_unresolved': ['one']}
    assert result['groups'] == index(frame('one', cause(function='draw')))['groups']
    with pytest.raises(native_unit.NativeUnitCancelled):
        project_index([row], dict(sources=[]), lambda: True)


@pytest.mark.parametrize('environment', ['guest', 'harmony', 'aosp', 'host'])
def test_specific_paths_are_independent_of_representative_and_missing_paths(environment):
    def item(identity, caller, cost, side='target'):
        detail = dict(name='measure')
        if caller:
            detail['measured_call_path'] = [caller, 'measure']
        return frame(identity, cause(function_detail=detail, thread_role='main', impact_duration_ns=cost),
                     source=identity, environment=environment, side=side)

    a = item('a', 'app.Home.layout', 4)
    b = item('b', 'app.Search.layout', 30)
    c = item('c', 'app.Home.layout', 11)
    d = item('d', None, 45)
    e = item('e', 'app.Home.layout', 70, 'baseline')
    f = item('f', 'app.Home.layout', 11)
    result = index(a,b,c,d,e,f)
    assert result == index(f,e,d,c,b,a)
    assert len(result['groups']) == 1
    home,search = result['issues']
    assert home['members'] == ['a','c','f'] and home['baseline_members'] == ['e']
    assert home['statistics']['target']['frames'] == 3
    assert home['statistics']['target']['peak_impact_ns'] == 11
    assert home['statistics']['baseline']['peak_impact_ns'] == 70
    assert 'path_gaps' not in home['statistics']['target']
    assert result['groups'][0]['statistics']['target']['path_gaps'] == {'unavailable':1}
    assert home['id'] == index(a)['issues'][0]['id']
    assert search['members'] == ['b']
    assert representative_targets({'frame_problem_index':result}) == {'b','c','d'}
    assert index(e)['representatives'] == []
    assert not index(d)['issues']


def test_representative_first_dispatch_retains_report_order(tmp_path, monkeypatch):
    from test_summary_framewise import plan
    _,_,owner = plan(tmp_path)
    owner.use_native_matching()
    owner.representative_targets = frozenset({'f2', 'outside'})
    submitted = []
    def admit(pool, groups, deadline, cancelled):
        submitted.extend(g['target_ids'][0] for g in groups)
        return {},{}
    monkeypatch.setattr(owner, '_submit_clip_batches', admit)
    monkeypatch.setattr(owner, 'investigate_group', lambda *args,**kwargs: {'status':'succeeded'})
    monkeypatch.setattr(owner, '_frame_interval_result', lambda identity,result: identity)
    assert owner.run(None, lambda:False) == ['f0','f1','f2']
    assert submitted == ['f2','f0','f1']
    owner.completed_frames['f2'] = {'target_observation_id':'f2'}
    submitted.clear()
    assert owner.run(None, lambda:False)[:2] == ['f0','f1']
    assert submitted == ['f0','f1']


@pytest.mark.parametrize('second_caller', ['com.example.Home.onLayout','com.example.Search.onLayout','traversal'])
def test_native_frame_call_path_requires_all_measured_calls(tmp_path, second_caller):
    from test_native_frame_matching_parity import _native, _trace
    target, baseline = tmp_path/'a.ftrace', tmp_path/'b.ftrace'
    _trace(target, [(81,1.,.092,())], first_on_vsync=True)
    _trace(baseline, [(91,1.,.092,())], first_on_vsync=True)
    lines = baseline.read_text().splitlines(True)
    end = next(i for i,line in enumerate(lines) if '1.092000000:' in line)
    lines[end:end] = [
        f'com.example.app-100 (100) [000] .... {t:.9f}: print: {event}\n'
        for t,event in [(1.00001,'B|100|Choreographer#doFrame - resynced to 92 in 21.7ms'),
                        (1.00005,'B|100|com.example.Home.onLayout'),(1.0001,'B|100|measure'),
                        (1.0401,'E'),(1.041,'E'),(1.0415,'E'),(1.042,'B|100|'+second_caller),
                        (1.043,'B|100|measure'),(1.084,'E'),(1.085,'E')]]
    baseline.write_text(''.join(lines))
    analysis = _native(tmp_path,target,baseline,frame_cards=True)['analysis']
    row, = [r for r in analysis['findings'] if r['side']=='baseline' and r['metric_kind']=='jank']
    detail = row['frame_card']['target']['analysis_results'][0]['function_detail']
    assert detail['name']=='measure' and detail['calls']==2 and detail['exclusive_running_ns']==81_000_000
    result = project_index([problem_record(row)],dict(sources=[dict(source_id='baseline',platform='aosp')]),lambda:False)
    assert len(result['groups'])==1
    if second_caller=='com.example.Home.onLayout':
        issue, = result['issues']
        assert issue['signature']['call_path']==['Choreographer#doFrame',second_caller,'measure']
        assert issue['baseline_members']==[row['observation_id']]
        assert 'call_path_gap' not in detail
    else:
        assert result['issues']==[]
        gap = 'no_qualified_caller' if second_caller=='traversal' else 'mixed_paths'
        assert detail['call_path_gap']==gap
        assert result['groups'][0]['statistics']['baseline']['path_gaps']=={gap:1}


def test_terminal_publication_and_explicit_history(tmp_path, monkeypatch):
    from perfsage.vnext import report_publication
    catalog=Catalog(tmp_path/'catalog.sqlite')

    def render(run,result,*,output,frame_scan):
        path=output/'report.html'
        path.write_text('test', encoding='utf8')
        return path

    monkeypatch.setattr(report_publication,'render_trace_report',render)
    def publish(name, history, terminal):
        run=tmp_path/name
        context=SimpleNamespace(run=run,catalog=catalog,manifest=dict(run_id=name),
                                config=dict(history_runs=history),publication_guard=nullcontext)
        load = cause(function='draw',thread_role='main',
                     function_detail=dict(name='draw',measured_call_path=['ui.Home','draw']))
        directory=index(frame(name,load),
                        frame('b',load,side='baseline'),
                        frame('c',cause(function='decode'),side='baseline'))
        result=dict(run_id=name,status='succeeded',elapsed_ms=1,frame_card_schema=SCHEMA,
                    frame_problem_index=directory,findings=[])
        persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),terminal=terminal)
        assert ResultReader(run/'analysis.json').read(('frame_problem_index',))['frame_problem_index']==directory

    publish('first',[],False)
    assert catalog.selected_problem_revisions(['first']) == []
    publish('first',[],True)
    publish('second',['first'],True)
    publish('second',['first'],True)
    rows=catalog.selected_problem_revisions(['first','second'])
    assert len({item['problem_id'] for item in rows})==2
    for revision in ('frame-mechanism/1','frame-call-path/1'):
        first,second=[item for item in rows if item['group']['revision']==revision]
        assert first['problem_id']==second['problem_id']
        assert first['revision_id']!=second['revision_id']
        assert second['group']['history']['match_status']=='exact'
        assert second['group']['baseline_members']==['b']
    with catalog.db(write=False) as db:
        assert db.execute('SELECT count(*) FROM problem_revision').fetchone()==(4,)
