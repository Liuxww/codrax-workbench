"""Synthetic legal ftrace through actual native unit and report projections."""
from copy import deepcopy
from pathlib import Path
import pytest
from test_native_frame_report_parity import execute
from test_native_parallel_1_sources_scopes import _source
from perfsage.vnext.legacy_report_adapter import adapt


def trace(path, *, leaf=False, runnable=False, partial=False, work=(), supply=False):
    rows=[]
    def event(stamp,tid,name,body):
        rows.append((stamp,'%s-%d (%d) [000] .... %.9f: %s\n' % (name,tid,tid,stamp,body)))
    if supply:
        event(.98,0,'swapper','cpu_frequency: state=3000000 cpu_id=0')
        event(.99,0,'swapper','cpu_frequency: state=1000000 cpu_id=0')
    if not partial:
        event(.99,0,'swapper','sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    else:
        event(.99,0,'swapper','sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=worker next_pid=200 next_prio=120')
    # Previous doFrame end supplies an explicit AOSP boundary without adding work.
    event(.999,100,'com.example.app','print: B|100|Choreographer#doFrame 41')
    event(1,100,'com.example.app','print: E')
    event(1,100,'com.example.app','print: B|100|Choreographer#doFrame 42')
    for start,end,name in work:
        event(1+start/1e9,100,'com.example.app','print: B|100|'+name)
        event(1+end/1e9,100,'com.example.app','print: E')
    if leaf:event(1.001,100,'com.example.app','print: B|100|measure')
    if runnable:
        event(1.002,100,'com.example.app','sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=R ==> next_comm=worker next_pid=200 next_prio=120')
        event(1.098,200,'worker','sched_switch: prev_comm=worker prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=com.example.app next_pid=100 next_prio=120')
    if partial:
        event(1.05,200,'worker','sched_switch: prev_comm=worker prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=com.example.app next_pid=100 next_prio=120')
    if leaf:event(1.099,100,'com.example.app','print: E')
    event(1.1,100,'com.example.app','print: E')
    event(1.11,100,'com.example.app','sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(row for _,row in sorted(rows,key=lambda row:row[0])),encoding='utf8')
    return path


@pytest.mark.parametrize('case,eligible,mechanism',[
    ('uninstrumented',True,'unknown_cpu_execution'),('leaf',False,None),
    ('runnable',False,None),('partial',True,'unknown_cpu_execution')])
def test_actual_native_scope_and_report_keep_observation_separate(tmp_path,case,eligible,mechanism):
    path=trace(tmp_path/(case+'.ftrace'),leaf=case=='leaf',runnable=case=='runnable',partial=case=='partial')
    analysis=execute(tmp_path,[_source('s',path,platform='guest')],'guest')
    row=next(f for f in analysis['findings'] if f.get('metric_kind')=='jank' and f.get('side')=='target' and f.get('scope',{}).get('do_frame_vsync_id')==42)
    local=row['frame_local_conclusion']
    print(dict(case=case,source_status=(row.get('source_status') or {}).get('status'),
        eligible=local['eligible'],reason=local['reason'],states=row.get('states_ns')))
    assert local['eligible'] is eligible, dict(source_status=row.get('source_status'),
        states=row.get('states_ns'),local=local)
    if eligible:
        assert local['conclusion']['mechanism']==mechanism
        assert local['conclusion']['function'] is None
        assert local['observed_running_ns']==row['states_ns']['running']
        assert local['causal_claim'] is False and local['regression_impact_ns'] is None
    if case=='leaf':
        assert row['hypotheses'][0]['status']=='supported'
        assert row['hypotheses'][0]['function']=='measure'
        assert local['reason']=='published_specific_explanation_has_priority'
    if case=='runnable':
        assert row['states_ns']['runnable']>row['states_ns']['running']
        assert local['reason'] in ('running_not_selected_or_below_threshold','published_specific_explanation_has_priority')
    if case=='partial':
        assert row['unknown_ns']>0 and local['eligible'] is True
    before=deepcopy(analysis)
    report=adapt(analysis)
    frame=next(f for f in report['frame']['items'] if f['frame_key']==row['observation_id'])
    assert ('frame_local_observation' in frame['target']) is eligible
    assert analysis==before


UNKNOWN_CPU='未知CPU执行耗时(函数覆盖不足)'


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
def test_confirmed_function_visible_without_frequency_samples(tmp_path, platform, monkeypatch):
    from test_native_frame_difference import pair
    from perfsage.vnext.ledger_overview import project_heads
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    result, finding = pair(tmp_path, dict(platform=platform, duration=.080, work=[(1.005, 1.075, 'layout')]),
                           dict(platform=platform, duration=.040, work=[(1.005, 1.015, 'layout')]))
    ledger = finding['frame_attribution']
    assert ledger['unscaled_running_us']=={'main':80000}
    assert ledger['totals_us']['load']==80000 and ledger['totals_us']['unresolved']==0
    card, = adapt(result)['frame']['items']
    head = card['ledger_heads']['single']
    assert head['label'].startswith('高负载·') and head['impact_us']==70000
    assert '80.000 ms 缺少 CPU 频点' in head['evidence']
    assert card['ledger_heads']['difference']['impact_us']==60000
    baseline = dict(target=card['baseline'])
    project_heads([baseline])
    # The baseline has 10 ms of layout and 0.05 ms of SharedBusiness.
    assert baseline['ledger_heads']['single']['impact_us']==29950
    assert next(f for f in card['baseline']['frame_attribution']['functions']
                if f['raw_name']=='layout')['load_us']==10000


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
def test_unscaled_spans_exclude_waits_and_keep_function_ownership(tmp_path, platform, monkeypatch):
    from test_native_frame_difference import pair
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    result, finding = pair(tmp_path, dict(platform=platform, duration=1.551, work=[(1.001, 2.550, 'layout')],
        switches=[(1.700, 100, 0, 'S', 120), (1.855, 0, 100, 'R', 120)]),
        dict(platform=platform, duration=.040, work=[(1.005, 1.015, 'layout')]))
    ledger = finding['frame_attribution']
    assert ledger['unscaled_running_us']['main']==ledger['totals_us']['load']==1396000
    assert ledger['totals_us']['sleep']==155000
    assert sum(ledger['totals_us'].values())==1551000
    head=adapt(result)['frame']['items'][0]['ledger_heads']['single']
    assert head['label'].startswith('高负载·') and head['impact_us']==1394000
    assert '1396.000 ms 缺少 CPU 频点' in head['evidence']


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
def test_partial_frequency_scales_only_the_covered_span(tmp_path, platform, monkeypatch):
    from test_native_frame_difference import pair
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    _, finding=pair(tmp_path, dict(platform=platform, duration=.100, work=[(1.005, 1.095, 'layout')],
        frequency=[(1.050, 1000), (1.105, 2000)]), dict(platform=platform, duration=.040))
    ledger=finding['frame_attribution']
    assert ledger['unscaled_running_us']=={'main':50000}
    assert ledger['totals_us']['load']==75000 and ledger['totals_us']['supply']==25000
    layout=next(f for f in ledger['functions'] if f['raw_name']=='layout')
    assert layout['running_us']==90000 and layout['load_us']==67500


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
@pytest.mark.parametrize('frequency,unscaled_us', [
    ([], 100_000), ([(1.070, 3_000_000)], 70_000), ([(.98, 3_000_000)], 0)])
def test_frame_entry_does_not_mask_sparse_running(tmp_path, platform, frequency, unscaled_us):
    from test_native_frame_difference import trace as frame_trace
    from perfsage.vnext.problem_overview import single_frame_problem
    path = tmp_path / 'entry.ftrace'
    # A second callback scope can span almost the entire frame.
    callback = ('H:UIVsyncTask[timestamp:1000000000]' if platform == 'harmony'
                else 'Choreographer#doFrame - resynced to 41 in 1ms')
    frame_trace(path, duration=.100, platform=platform, frequency=frequency,
                work=[(1.001, 1.099, callback)])
    analysis = execute(tmp_path, [_source('s', path, platform=platform)], platform)
    row, = [f for f in analysis['findings'] if f.get('metric_kind') == 'jank']
    local = row['frame_local_conclusion']
    assert local['eligible'] and local['conclusion']['title'] == UNKNOWN_CPU
    assert local['conclusion']['observed_work_ns'] == 100_000_000
    assert local['conclusion']['covered_running_ns'] == 50_000  # SharedBusiness only
    ledger = row['frame_attribution']
    assert sum(ledger['totals_us'].values()) == 100_000
    assert ledger.get('unscaled_running_us',{}).get('main',0)==unscaled_us
    assert ledger['totals_us']['load']==100000
    report = adapt(analysis)
    card = next(c for c in report['frame']['items'] if c['frame_key'] == row['observation_id'])
    problem = single_frame_problem(card)
    assert UNKNOWN_CPU in problem['label']
    assert '函数覆盖 0.05%' in problem['evidence']
    assert ('缺少 CPU 频点' in problem['evidence'])==bool(unscaled_us)
    assert ledger['sparse_work']['main']['load_us'] == 99_950
    assert problem['impact_ns']==99_950_000
    assert report['overview']['root_cause_distribution'][0]['root_cause']==problem['label']

    from types import SimpleNamespace
    from perfsage.vnext.version_summary import _frame
    from perfsage.vnext.operation_behavior_report import target_frame_balance
    identity = row['observation_id']
    summary = _frame(dict(row, frame_card=card))
    plan = SimpleNamespace(rows={identity:summary}, targets=[identity], sources={}, operation={})
    balance = target_frame_balance(plan, dict(executions=[]))
    item, = balance['target_frames']
    assert item['cause'] == UNKNOWN_CPU
    assert '函数覆盖 0.05%' in item['evidence']
    assert summary['frame_metrics']['root_cause'] == card['target']['root_cause']


@pytest.mark.parametrize('work,covered',[
    ([(1_000_000,2_000_000,'businessWork')],1_000_000),
    ([(1_000_000,5_000_000,'outerWork'),(2_000_000,4_000_000,'innerWork')],4_000_000),
])
def test_sparse_work_is_classified_only_as_unexplained_execution(tmp_path,work,covered):
    path=trace(tmp_path/'sparse.ftrace',work=work)
    analysis=execute(tmp_path,[_source('s',path,platform='guest')],'guest')
    row=next(f for f in analysis['findings'] if f.get('metric_kind')=='jank' and f.get('side')=='target' and f.get('scope',{}).get('do_frame_vsync_id')==42)
    local=row['frame_local_conclusion']
    assert local['eligible'] is True,local
    cause=local['conclusion']
    assert cause['title']==UNKNOWN_CPU
    assert cause['root_cause_id']=='unknown_cpu_execution'
    assert cause['covered_running_ns']==covered
    assert cause['unexplained_running_ns']==100_000_000-covered
    assert cause['coverage_ratio']==covered/100_000_000
    assert cause['impact_duration_ns'] is None and cause['causal_claim'] is False
    assert row['primary_conclusion']['mechanism']=='unknown'
    assert not any(h['status']=='supported' for h in row['hypotheses'])
    before=deepcopy(analysis)
    report=adapt(analysis)
    frame=next(f for f in report['frame']['items'] if f['frame_key']==row['observation_id'])
    visible=frame['target']['frame_local_observation']
    assert visible['root_cause']==UNKNOWN_CPU
    assert visible['covered_running_ns']==covered
    assert '函数覆盖' in visible['evidence']
    distribution=report['overview']['root_cause_distribution']
    label='高负载·'+UNKNOWN_CPU
    assert next(r for r in distribution if r['root_cause']==label)['affected_frames']==1
    assert sum(r['affected_frames'] for r in distribution)==report['overview']['version_comparison']['target_frame_count']
    assert next(r for r in report['overview']['core_issues'] if r['root_cause']==label)['measured_impact_ms']==(100_000_000-covered)/1e6
    assert analysis==before


@pytest.mark.parametrize('covered,eligible',[(49_999_999,True),(50_000_000,False),(50_000_001,False)])
def test_sparse_coverage_boundary_counts_all_distinct_work(tmp_path,covered,eligible):
    # Every leaf stays below the function threshold; only the summed coverage changes.
    lengths=[4_000_000]*12+[covered-48_000_000]
    work=[];start=1_000_000
    for index,length in enumerate(lengths):
        work.append((start,start+length,'task'+chr(65+index)));start+=length+100_000
    path=trace(tmp_path/'boundary.ftrace',work=work)
    analysis=execute(tmp_path,[_source('s',path,platform='guest')],'guest')
    row=next(f for f in analysis['findings'] if f.get('metric_kind')=='jank' and f.get('scope',{}).get('do_frame_vsync_id')==42)
    local=row['frame_local_conclusion']
    assert local['eligible'] is eligible,local
    if eligible:assert local['conclusion']['covered_running_ns']==covered//1000*1000
    else:assert local['reason']=='function_coverage_not_sparse'
    summary = adapt(analysis)['overview']['root_cause_distribution']
    assert any(item['root_cause'] == '高负载·'+UNKNOWN_CPU for item in summary) is eligible


@pytest.mark.parametrize('case',['partial','runnable','leaf','supply'])
def test_sparse_points_keep_other_roots_and_ignore_scheduler_gap(tmp_path,case):
    path=trace(tmp_path/'protected.ftrace',work=[(1_100_000,1_500_000,'smallWork')],
        partial=case=='partial',runnable=case=='runnable',leaf=case=='leaf',supply=case=='supply')
    analysis=execute(tmp_path,[_source('s',path,platform='guest')],'guest')
    row=next(f for f in analysis['findings'] if f.get('metric_kind')=='jank' and f.get('scope',{}).get('do_frame_vsync_id')==42)
    assert row['frame_local_conclusion']['eligible'] is (case=='partial')
    if case=='partial':assert row['frame_local_conclusion']['conclusion']['mechanism']=='unknown_cpu_execution'
    elif case=='leaf':
        # Keep the measured candidate for final re-evaluation, without publishing
        # it alongside the already admitted specific function root.
        assert row['frame_local_conclusion']['conclusion']['mechanism']=='function_load'
    elif case!='supply':assert row['frame_local_conclusion']['conclusion'] is None
    if case=='leaf':assert row['hypotheses'][0]['function']=='measure'
    if case=='supply':assert any(h['status']=='supported' for h in row['hypotheses']) or row['native_frame_explanations']


@pytest.mark.parametrize('excluded',['cpu_supply','interrupt_pressure','function_load',
    'thread_high_load','unknown_cpu_execution'])
def test_sparse_work_respects_explicit_mechanism_exclusions(tmp_path,monkeypatch,excluded):
    import test_native_frame_report_parity as runner
    original=runner._config
    def config(mode):
        value=original(mode);value['constraints']['exclude_mechanisms']=[excluded];return value
    monkeypatch.setattr(runner,'_config',config)
    path=trace(tmp_path/'excluded.ftrace',work=[(1_000_000,2_000_000,'smallWork')])
    analysis=execute(tmp_path,[_source('s',path,platform='guest')],'guest')
    row=next(f for f in analysis['findings'] if f.get('scope',{}).get('do_frame_vsync_id')==42)
    assert row['frame_local_conclusion']['eligible'] is False


def test_sparse_running_on_non_main_thread_is_not_reclassified(tmp_path):
    path=trace(tmp_path/'worker.ftrace',work=[(1_000_000,2_000_000,'smallWork')])
    text=path.read_text('utf8').replace('com.example.app-100 (100)','com.example.app-200 (100)')
    path.write_text(text.replace('next_pid=100','next_pid=200').replace('prev_pid=100','prev_pid=200'),encoding='utf8')
    analysis=execute(tmp_path,[_source('s',path,platform='guest')],'guest')
    row=next(f for f in analysis['findings'] if f.get('scope',{}).get('do_frame_vsync_id')==42)
    assert row['thread_id']==200 and row['frame_local_conclusion']['eligible'] is False
    assert row['frame_local_conclusion']['reason']=='sparse_running_not_unresolved_main_frame'
