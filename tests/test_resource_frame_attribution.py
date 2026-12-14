"""Representative thread budget and measured-pair binding for unprompted tasks."""
import pytest

from perfsage import native_unit
from perfsage.vnext.resource_review import operation_review, version_review, with_frame_evidence, with_paired_evidence
from test_native_parallel_1_sources_scopes import _config


def single(budget, platform='android', layer='native'):
    sample = dict(thread_id=12, frame_id=17, source_id='s', start_ns=1_000_000_000,
                  end_ns=1_010_000_000, scope=dict(platform=platform),
                  resource_observations=dict(id='obs', layer=layer, bottleneck=budget))
    return dict(findings=[dict(sample=sample,id='finding')])


@pytest.mark.parametrize('platform', ['android', 'harmony', 'guest'])
@pytest.mark.parametrize('kind,prev', [('running_ns','R'), ('runnable_ns','R+'), ('io_wait_ns','D'),
                                      ('blocked_ns','D'), ('sleep_ns','S')])
def test_native_thread_budget(tmp_path, platform, kind, prev):
    trace = tmp_path / 'budget.ftrace'
    start, end = 1_000_000_000, 1_010_000_000
    def switch(stamp, source, dest, state):
        return (f'{source[0]}-{source[1]} ({source[1]}) [000] .... {stamp}: sched_switch: '
                f'prev_comm={source[0]} prev_pid={source[1]} prev_prio=120 prev_state={state} ==> '
                f'next_comm={dest[0]} next_pid={dest[1]} next_prio=120\n')
    app, idle, other = ('app',12), ('idle',0), ('peer',13)
    rows = [switch('0.999',idle,app,'R'),
            'app-12 (12) [000] .... 1.000: tracing_mark_write: B|12|measure\n']
    if kind != 'running_ns':
        rows.append(switch('1.001',app,other,prev))
        if kind=='io_wait_ns':
            rows.append('peer-13 (13) [000] .... 1.001001: sched_blocked_reason: pid=12 iowait=1 caller=io_schedule\n')
        if prev in ('S','D'):
            rows.append('peer-13 (13) [000] .... 1.008500: sched_waking: comm=app pid=12 prio=120 target_cpu=0\n')
        rows.append(switch('1.009',other,app,'S'))
    rows += ['app-12 (12) [000] .... 1.010: tracing_mark_write: E|12\n', switch('1.011',app,idle,'S')]
    trace.write_text(''.join(rows),encoding='utf8')
    bounds = dict(start_ns=start,end_ns=end)
    load = dict(frame_id=17,cause_tid=12,function='measure',impact_ns=9_000_000,**bounds)
    frame = dict(observation_id='obs',thread_id=12,frame_id=17,runnable_detail=1,bottleneck_workloads=[load],**bounds)
    controls = [dict(frame,observation_id=str(i),bottleneck_workloads=[dict(load,**change)])
                for i,change in enumerate([dict(cause_tid=13),dict(frame_id=18),dict(start_ns=start+1),
                                           dict(end_ns=end-1),dict(impact_ns=11_000_000),dict(impact_ns=5_000_000)])]
    request = dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='s',path=str(trace),format='text_ftrace',platform=platform),
        configuration=_config(),catalogue_application='app',thread_id=0,**bounds,
        operation_resource_windows=[dict(id='test',evidence_only=1,**bounds,frames=[
            frame,*controls,dict(frame,thread_id=70,observation_id='unseen'),
            dict(frame,observation_id='tie',end_ns=start+2_000_000)])])
    result = native_unit.execute(request)
    actual, *invalid, unseen, tie = result['windows'][0]['frames']
    budget = actual['bottleneck']
    assert budget['kind']==kind and budget[kind]>5_000_000
    assert unseen['bottleneck']['kind']=='incomplete'
    assert all('exclusive' not in row['bottleneck'] for row in invalid)
    if kind=='running_ns':
        assert budget['exclusive']==dict(function='measure',running_ns=9_000_000,share_permille=900)
    if kind=='runnable_ns':
        assert budget['context']['direct_run_overlap']['duration_ns']==8_000_000
        assert tie['bottleneck']['kind']=='mixed'
    packet = single(budget, platform, result['layer'])
    original = operation_review([],single=True)
    projected = with_frame_evidence(original,packet)
    if platform=='guest' or kind=='sleep_ns':
        assert projected == original
    else:
        assert projected['frame_attribution']['observation_id']=='obs'
        assert '17' in projected['text'] and '劣化' not in projected['text']
        assert projected == with_frame_evidence(projected,packet)
        assert projected['status']==original['status']
    assert 'frame_attribution' not in with_frame_evidence(original,single(unseen['bottleneck']))


def paired():
    windows = {key:dict(start_ns=0,end_ns=30_000_000,rule='callback',coverage='complete')
               for key in ('baseline','target')}
    def side(key, vsync):
        return dict(source_id=key,frame=dict(frame_id=vsync,tid=3))
    def peer(amount):
        return dict(identity='worker',amount_ns=amount,platform='aosp')
    witness = dict(mechanism='cpu_scheduling_delay',scheduler_state='runnable',baseline_status='measured',
                   impact_duration_ns=6_000_000,contribution_delta_ns=6_000_000,
                   target=peer(7_000_000),baseline=peer(1_000_000))
    work = dict(comparison_status='attribution_allowed',windows=windows,paired_differences=[witness],
                selection=dict(receipt_id='r',selection_grade='matched',target=side('t',18),baseline=side('b',15)))
    measure = dict(caliber='workbench_main_scheduler',baseline_ns=2_000_000,target_ns=9_000_000,
                   delta_ns=7_000_000,baseline_status='measured')
    contract = dict(investigation_id='i',receipt_id='r',observation_id='o',measured_paired_deltas={'main.runnable':measure})
    return dict(frame_comparisons=[dict(investigation_json=dict(workbench_frame=work,contract_evaluation=contract),
                status='succeeded',operation_id='op',target_observation_id='o',investigation_id='i')])


def test_paired_resource_evidence_survives_replay_and_keeps_coverage():
    original = operation_review([],single=False)
    result = with_paired_evidence(original,paired(),'op')
    assert result == with_paired_evidence(result,paired(),'op')
    assert all(term in result['text'] for term in ['目标帧 18','基线帧 15','2 ms','9 ms','worker','6 ms'])
    assert result['frame_attribution']['states'][0]['delta']==7_000_000
    check = dict(operation_id='op',goals={},gaps=[])
    summary = version_review([check],{'op':dict(atom_scene_operation='滑动',operation_evidence=dict(resource_review=result))})
    assert '滑动' in summary and '9 ms' in summary and 'worker' not in summary
    assert check['gaps']==['system_resources'] and check['goals']['system_resources']['frame_observation']=='o'


@pytest.mark.parametrize('field', ['operation_id','target_observation_id','investigation_id','receipt_id',
                                   'reference','partial','missing','unresolved','failed'])
def test_rejects_wrong_binding_and_partial_evidence(field):
    data = paired()
    record = data['frame_comparisons'][0]
    work = record['investigation_json']['workbench_frame']
    original = operation_review([],single=False)
    if field=='reference':
        work['selection']['selection_grade']='reference_only'
    elif field=='receipt_id':
        work['selection'][field]='other'
    elif field=='missing':
        work['paired_differences'][0].update(baseline_status='missing',impact_kind='target_only')
    elif field=='unresolved':
        original['limits'].append('宿主与客体归属未核实')
    elif field in ('partial','failed'):
        record['status']=field
    else:
        record[field]='other'
    assert with_paired_evidence(original,data,'op')==original
