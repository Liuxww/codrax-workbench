"""Operation-only resource scans and deterministic projection."""
from contextlib import contextmanager
import json
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext import operation_resources
from perfsage.vnext.summary_scan import SummaryFrameScans
from test_native_parallel_1_sources_scopes import _config


@pytest.mark.parametrize('platform', ['guest', 'aosp', 'harmony'])
def test_resource_main_uses_unique_package_comm_per_source(tmp_path, platform):
    from contextlib import nullcontext
    from perfsage.vnext.resource_review import operation_review
    app, comm = 'com.ss.android.ugc.aweme.lite', '.ugc.aweme.lite'
    sources, bounds = {}, {}
    scope = dict(status='confirmed')
    for side, tid in [('target', 12), ('baseline', 18)]:
        path = tmp_path / (side+'.ftrace')
        path.write_text(
            f'idle-0 (0) [000] .... 0.999: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm={comm} next_pid={tid} next_prio=120\n'
            f'{comm}-{tid} ({tid}) [000] .... 1.000: tracing_mark_write: B|{tid}|Layout\n'
            f'{comm}-{tid} ({tid}) [000] .... 1.009: tracing_mark_write: E|{tid}\n'
            f'{comm}-{tid} ({tid}) [000] .... 1.010: sched_switch: prev_comm={comm} prev_pid={tid} prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n',
            encoding='utf8')
        sources[side] = dict(source_id=side, side=side, format='text_ftrace', platform=platform, path=str(path))
        bounds[side] = [1_000_000_000, 1_008_000_000]
        scope[side] = dict(status='confirmed', application=comm, layer=platform, main_thread=dict(thread_id=tid))
    inputs = SimpleNamespace(sources=sources, configuration=dict(_config(), frame_platform=platform),
                             borrow=lambda ids, check: nullcontext(sources))
    stage = dict(index=0, execution_id='run', windows=bounds, application=app, layer=platform)
    execution = dict(status='comparable', execution_id='run', stages=[stage], event_scope_complete=False,
        observed_windows=dict(bounds), behavior=dict(application_scope=scope,
        captures=[dict(side=s, source_id=s, platform=platform) for s in sources]))
    def measure():
        return operation_resources.collect(inputs, None, dict(stages=[stage], executions=[execution]),
            lambda: None, include_frame_evidence=False, application=app)
    packet = measure()
    assert [s['application_pid'] for s in packet['sources'].values()] == [12, 18]
    assert {s['application_comm'] for s in packet['sources'].values()} == {comm}
    families = packet['stages'][0]['families']
    assert 'running_ns' in {m['metric'] for m in families['application_cpu']['shared_metrics']}
    if platform == 'guest':
        assert not families['system_cpu']['shared_metrics']
        assert any('缺少宿主进程映射' in s for s in operation_review(packet['stages'], single=False)['limits'])
        execution['observed_windows']['baseline'] = [1_000_000_001, 1_008_000_000]
        assert 'main_thread_id' not in measure()['stages'][0]['coverage']['target']
        execution['observed_windows'] = bounds
        scope['baseline']['application'] = 'other.ugc.aweme.lite'
        assert 'main_thread_id' not in measure()['stages'][0]['coverage']['target']
    with open(sources['target']['path'], 'a', encoding='utf8') as stream:
        stream.write(f'{comm}-19 (19) [000] .... 1.011: tracing_mark_write: B|19|Other\n')
    assert measure()['sources']['target']['application_pid'] is None


def test_summary_light_scan_and_selected_window(tmp_path):
    from perfsage.vnext.operation_summary_tools import evidence_tools

    trace=tmp_path/'markers.ftrace'
    trace.write_text('idle-0 (0) [000] .... 0.999: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=12 next_prio=120\n'+
        ''.join(f'app-12 (12) [000] .... 1.{stamp:06}: tracing_mark_write: {marker}\n'
        for stamp,marker in [(0,'B|12|callback'),(1000,'B|12|RV CreateView'),(3000,'E|12'),
                             (4000,'B|12|RV CreateView'),(6000,'E|12'),(8000,'E|12')])+
        'app-12 (12) [000] .... 1.009: sched_switch: prev_comm=app prev_pid=12 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n',encoding='utf8')
    @contextmanager
    def borrow(ids, check):
        yield {'s':dict(source_id='s',path=str(trace),format='text_ftrace',platform='android')}
    frames=[dict(identity='frame',side='baseline',jank=1,source_id='s',thread_id=12,frame_id=17,
                 start_ns=1_002_000_000,end_ns=1_007_000_000)]
    frames.append(dict(frames[0],identity='unseen',thread_id=13))
    row=dict(app_name='app',operation_evidence=dict(comparison_ledger=dict(frames=frames)))
    inputs=SimpleNamespace(configuration=_config(),borrow=borrow)
    tools,_=evidence_tools(row,{},[],{},lambda:None,inputs)
    read={tool.__name__:tool for tool in tools}
    result=read['scan_frame_functions']('baseline',['RV CreateView','RV OnBindView'])
    assert result['page_scope']['RV CreateView']==dict(observed_frames=1,confirmed_zero_frames=0,
        incomplete_frames=1,scanned=2,eligible=2,largest_recorded_wall_frame='frame')
    hit,absent,unknown,_=result['results']
    assert hit['evidence']['observed_calls']==2
    assert hit['evidence']['summed_clipped_wall_ns']==3_000_000
    assert unknown['status']=='coverage_unknown'
    zero=absent['evidence']
    assert zero['complete'] and zero['observed_calls']==zero['summed_clipped_wall_ns']==0
    assert read['scan_frame_states']('target')['saved_frame_count']==0
    assert read['inspect_frame_window']('outside','storage_io')['status']=='not_admitted'
    assert read['inspect_frame_window']('frame','frequency_thermal')['results']==[]

    peer=dict(frames[0],vsync=17,jank=0,measurements=[],fallback_match=False)
    pair_row=dict(row,operation_evidence=dict(comparison_ledger=dict(frames=[
        dict(frames[0],side='target',identity='selected',frame_id=18)])))
    paired,_=evidence_tools(pair_row,{},[],{},lambda:None,inputs,saved_frames={
        'selected':dict(frames[0],side='target',vsync=18,measurements=[]),'selected/baseline':peer},discovery=True)
    inspect=next(t for t in paired if t.__name__=='inspect_frame_window')
    states=next(t for t in paired if t.__name__=='scan_frame_states')
    page=states('target')
    assert page['page_frame_count']==len(page['results'])==1
    control=page['results'][0]['paired_baseline']['evidence']
    assert control['side']=='baseline' and control['vsync']==17 and control['io_wait_ns']==0
    result=inspect('selected','storage_io')
    assert result['paired_baseline']['evidence']['vsync']==17
    assert result['paired_baseline']['evidence']['durations']['io_wait']=='0.000 ms'
    peer['fallback_match']=True
    assert 'paired_baseline' not in states('target')['results'][0]
    assert 'paired_baseline' not in inspect('selected','storage_io')

    frames.append(dict(frames[0],identity='target',side='target',start_ns=1_003_000_000))
    saved={'target':dict(side='target',vsync=18,causal_functions=['callback'],measurements=[dict(function='callback')]),
           'frame':dict(side='baseline',vsync=17,measurements=[])}
    facts={}
    tools,inventory=evidence_tools(row,{},[],facts,lambda:None,inputs,saved_frames=saved)
    assert inventory['unscanned_target_points_without_saved_baseline']==['callback']
    read={tool.__name__:tool for tool in tools}
    assert read['read_operation_baseline']('callback')['required_scope_scan']=='callback'
    page=read['scan_difference_scope'](['callback'])
    for side in ('target','baseline'):
        scope=page['sides'][side]['page_scope']['callback']
        assert scope['observed_frames']==1 and facts[scope['ref']]['side']==side
    assert page['sides']['baseline']['page_scope']['callback']['incomplete_frames']==1
    assert read['select_scope_frames'](['unseen'],'missing')['status']=='select_from_scanned_frames'
    assert read['select_scope_frames'](['frame'],'observed')['status']=='select_from_scanned_frames'
    assert not page['contrast_candidates']
    frames.pop(1)  # Complete independent baseline; two targets exhibit the same pattern.
    frames[-1]['start_ns']=1_000_000_000
    frames.append(dict(frames[-1],identity='shorter',start_ns=1_001_500_000))
    assert read['scan_frame_functions']('target',['RV CreateView'])['results']==[]
    frames.append(dict(frames[-1],identity='normal',jank=0))
    facts={}
    tools,_=evidence_tools(row,{},[],facts,lambda:None,inputs,saved_frames=saved)
    read={tool.__name__:tool for tool in tools}
    page=read['scan_difference_scope'](['callback'])
    candidate,=page['contrast_candidates']
    assert (candidate['observation_id'],candidate['load_excess_ns'])==('target',1_000_000)
    assert candidate['comparison_receipt']['evidence']['nested_changes']==[
        dict(function='RV CreateView',target_calls=2,baseline_calls=2,extra_load='1.000 ms')]
    assert page['sides']['target']['saved_frame_count']==2
    row['near_normal_frames']=[dict(frames[-1],side='baseline',thread_id=13)]
    _,inventory=evidence_tools(row,{},[],{},lambda:None,inputs,saved_frames=saved)
    assert inventory['light_scan']['frames_by_side']=={'baseline':2,'target':2}
    assert read['select_scope_frames'](['shorter'],'same pattern')['status']=='select_from_scanned_frames'
    assert read['select_scope_frames']([candidate['ref']],'larger excess')['selected'][0]['observation_id']=='target'
    from perfsage.vnext.operation_summary import _bind_scan_ranges
    summary={'items':[]}
    _bind_scan_ranges(summary,facts)
    item,=summary['items']
    assert candidate['comparison_receipt']['reference'] in item['refs']
    assert '同操作独立基线样本' in item['text'] and '该子调用自身负载多 1.000 ms' in item['text']


@pytest.mark.parametrize('platform',['android','guest','harmony'])
def test_light_load_excludes_sleep_and_nested_work(tmp_path,platform):
    trace=tmp_path/'nested.ftrace'
    trace.write_text(
        'idle-0 (0) [000] .... 1.000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=12 next_prio=120\n'
        'app-12 (12) [000] .... 1.001: tracing_mark_write: B|12|root\n'
        'app-12 (12) [000] .... 1.002: tracing_mark_write: B|12|child\n'
        'app-12 (12) [000] .... 1.003: sched_switch: prev_comm=app prev_pid=12 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n'
        'waker-13 (13) [001] .... 1.006: sched_waking: comm=app pid=12 prio=120 target_cpu=0\n'
        'idle-0 (0) [000] .... 1.007: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=12 next_prio=120\n'
        'app-12 (12) [000] .... 1.008: tracing_mark_write: E|12\n'
        'app-12 (12) [000] .... 1.009: tracing_mark_write: E|12\n'
        'app-12 (12) [000] .... 1.010: sched_switch: prev_comm=app prev_pid=12 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n',
        encoding='utf8')
    bounds=dict(start_ns=1_000_000_000,end_ns=1_010_000_000)
    result=native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='s',path=str(trace),platform=platform,format='text_ftrace'),
        configuration=_config(),catalogue_application='app',thread_id=0,**bounds,
        operation_resource_windows=[dict(id='w',evidence_only=1,**bounds,
            frames=[dict(observation_id='f',thread_id=12,scan_functions=['root'],**bounds)])]))
    point=result['windows'][0]['frames'][0]['points']['root']
    assert point['summed_wall_ns']==8_000_000
    assert point['exclusive_running_ns']==2_000_000
    assert point['nested_load']=={'child':dict(calls=1,exclusive_running_ns=2_000_000)}


def test_scan_occurrence_refs_are_distinct_from_representative_coverage():
    from perfsage.vnext.operation_summary import _bind_scan_ranges
    facts={ref:dict(scope='saved_frame_page',function='inflate',page_offset=0,side=side,
                    scanned=f'{n} 帧',saved_frame_count=n,observed=f'{hits} 帧',incomplete='0 帧')
           for ref,side,n,hits in [('T5','target',10,4),('T8','baseline',7,0)]}
    item=dict(text='代表帧中 inflate 调用耗时增加。',refs=['F3'])
    summary=dict(items=[item])
    _bind_scan_ranges(summary,facts)
    assert item['title']=='目标有 4 帧调用了 inflate，7 个基线样本均无该调用'
    assert item['refs']==['F3','T5','T8']


def test_same_pair_io_is_published_once_without_removing_other_frame_problems():
    from perfsage.vnext.operation_summary import _publish_io_waits
    sample=dict(vsync=100,observation_id='target',role='main',thread='main',tid=10,site=None,file=None,
                direction=None,count=None,wait_ns=None,thread_wait_ns=10_000_000)
    target=dict(family='storage_io',observation_id='target',thread_id=10,side='target',vsync=100,
                covered_ns=100,window_ns=100,durations={'io_wait':'10.000 ms'})
    baseline=dict(target,side='baseline',observation_id='base',vsync=200,durations={'io_wait':'0.000 ms'})
    facts={'I':dict(saved_io_samples=[sample],category='io_blocking'),'T':target,'B':baseline,
           'L':dict(category='function_load'),'W':dict(target,thread_id=20),
           'D':dict(target,detail={'thread_io_wait':'interval'})}
    summary={'items':[dict(refs=['D']),dict(refs=['L']),dict(refs=['W'])]}
    _publish_io_waits(summary,facts,[dict(refs=['T','B'],windows=dict(target=target,baseline=baseline))])
    assert [i['refs'] for i in summary['items']]==[['L'],['W'],['I','T','B','D']]
    assert '配对基线 200' in summary['items'][-1]['text']


def test_independent_load_uses_all_control_windows_and_labels_root_subset():
    from perfsage.vnext.operation_summary import _bind_scan_ranges
    facts={'F':dict(saved_exclusive_running=[dict(function='work',difference='+5.000 ms',
                                                 target=dict(frames=1),baseline=dict(frames=1))])}
    for side,values in [('target',[7]),('baseline',[2,1])]:
        n=len(values)
        facts[side]=dict(scope='saved_frame_page',function='work',side=side,page_offset=0,
                         saved_frame_count=n,scanned=f'{n} 帧',observed=f'{n} 帧',incomplete='0 帧')
        for i,v in enumerate(values):
            facts[side+str(i)]=dict(side=side,function='work',complete=True,exclusive_running_ns=v*1_000_000,observed_calls=1)
    item=dict(title='work 负载增加',text='work 总量',refs=['F'])
    _bind_scan_ranges(dict(items=[item]),facts)
    assert '2 次、3.000 ms' in item['text'] and '+4.000 ms' in item['text']
    assert '已归因为该问题' in item['text'] and '+5.000 ms' in item['text']


def test_long_runnable_direct_switch_and_eligible_cpu_coverage(tmp_path):
    trace = tmp_path / 'runnable.ftrace'
    rows = [
        (0, '1.000000', 'idle', 0, 'R', 'app', 12, ' next_info=3,10,0,0,0,0'),
        (1, '1.000001', 'idle', 0, 'R', 'radio', 21, ''),
        (0, '1.001000', 'app', 12, 'R+', 'urgent', 31, ''),
        (0, '1.002000', 'urgent', 31, 'S', 'worker', 32, ''),
        (1, '1.003000', 'radio', 21, 'S', 'idle', 0, ''),
        (1, '1.004000', 'idle', 0, 'R', 'audio', 22, ''),
        (0, '1.005000', 'worker', 32, 'S', 'app', 12, ' next_info=3,10,0,0,0,0'),
        (0, '1.005500', 'app', 12, 'R', 'worker', 32, ''),
        (0, '1.006000', 'worker', 32, 'S', 'app', 12, ''),
        (0, '1.007000', 'app', 12, 'S', 'idle', 0, ''),
        (1, '1.007010', 'audio', 22, 'S', 'idle', 0, ''),
    ]
    trace.write_text(''.join(f'{after}-{b} ({b}) [{cpu:03}] .... {stamp}: sched_switch: '
        f'prev_comm={before} prev_pid={a} prev_prio=40 prev_state={state} ==> '
        f'next_comm={after} next_pid={b} next_prio=40{extra}\n'
        for cpu,stamp,before,a,state,after,b,extra in rows),encoding='utf-8')
    frame = dict(thread_id=12,start_ns=1_000_000_000,end_ns=1_007_000_000)
    frames = [dict(frame,observation_id='long',runnable_detail=1,resource_assessment=1),
              dict(frame,observation_id='control')]
    request = dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='s',path=str(trace),format='text_ftrace',platform='harmony'),
        configuration=_config(),catalogue_application='app',thread_id=0,**{k:frame[k] for k in ('start_ns','end_ns')},
        operation_resource_windows=[dict(id='test',start_ns=frame['start_ns'],end_ns=frame['end_ns'],
                                         evidence_only=1,frames=frames)])
    receipt = native_unit.execute(request)
    detailed, ordinary = receipt['windows'][0]['frames']
    depth_request=dict(request,operation_resource_windows=[dict(request['operation_resource_windows'][0],
        frames=[dict(frames[1],frame_depth=1)])])
    depth=native_unit.execute(depth_request)['windows'][0]['frames'][0]['depth']
    assert depth['competition']['direct_switch_overlap_ns']==1_000_000
    assert depth['competition']['allowed_any_idle_ns']==1_000_000
    assert depth['account']['all_busy_ns']==3_000_000
    assert depth['account']['unresolved_ready_ns']==1_500_000
    assert detailed['scheduler']==ordinary['scheduler'] and 'runnable_detail' not in ordinary
    evidence = detailed['runnable_detail']
    assert (evidence['threshold_ns'],evidence['short_count'],evidence['short_ns']) == (2_000_000,1,500_000)
    assert evidence['short_evidence']['switch_out_ready'] == dict(count=1,duration_ns=500_000)
    episode, = evidence['episodes']
    assert (episode['direct']['next_comm'],episode['direct']['first_run_ns']) == ('urgent',1_000_000)
    assert (episode['wait_ns'],episode['all_busy_ns'],episode['any_idle_ns'],episode['uncovered_ns']) == (
        4_000_000,3_000_000,1_000_000,0)
    assert {row['thread_name'] for row in episode['occupants']} == {'urgent','worker','radio','audio'}
    scoped = {(row['family'],row['relation'],row['object']): row['duration_ns']
              for row in detailed['resource_scope_metrics']}
    assert scoped['system_cpu','direct_run_overlap','CPU 0 / urgent']==1_000_000
    assert scoped['system_cpu','eligible_cpus_busy','long_runnable']==3_000_000
    assert 'resource_scope_metrics' not in ordinary
    source=dict(request['source'],_summary_shared_store=1)
    with native_unit.summary_fact_cache(tmp_path) as query:
        for _ in range(2):
            shared = query(dict(request,source=source),cancelled=lambda:False)
            assert shared['windows'][0]['frames'][0]['runnable_detail'] == evidence
    control = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        operation_runnable_pairs=[dict(side='target',observation_id='long',focal_wait_ns=4_500_000,
                                       control_waits_ns=[500_000,1_000_000])]))['pairs'][0]
    assert (control['control_mean_wait_ns'],control['excess_wait_ns']) == (750_000,3_500_000)


def test_resource_assessment_signed_range_and_unobserved_candidate():
    def metric(ns):
        return dict(family='application_cpu',relation='running_ns',object='critical_thread',duration_ns=ns)

    point=dict(id=1,assessment=1,focal=[metric(4)],candidates=[[metric(7)],[metric(9)]])
    missing=dict(point,id=2,candidates=[[metric(7)],[]])
    packet=native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        operation_local_resource_pairs=[point,missing]))
    assert packet['pairs']==[]
    signed, empty=packet['assessments']
    assert empty['metrics']==[]
    value,=signed['metrics']
    assert (value['control_min_ns'],value['control_max_ns'],
            value['delta_ns'],value['delta_upper_ns'])==(7,9,-5,-3)


@pytest.mark.parametrize('platform,layer,hardware', [
    ('aosp','native',True),('harmony','native',True),('guest','host_or_guest_unresolved',False)])
def test_resource_assessment_keeps_frame_observations_and_layer_gaps_separate(platform,layer,hardware):
    labels = {
        'system_cpu':'eligible_cpus_busy','application_cpu':'running_ns',
        'frequency_thermal':'running_at_cap','storage_io':'thread_io_wait',
        'memory':'thread_reclaim_or_compaction','interrupts':'same_cpu_running_overlap',
        'display':'surface_ready_to_present'}
    frames=[dict(frame_id=i,observation_id=side,frame={'query_id':side},frame_basis='verified_in_frame')
            for i,side in enumerate(('t','b'),1)]
    samples={side:dict(platform=platform,layer=layer,status='observed',scheduler_coverage='complete',
        evidence={'resource_scope_metrics':[dict(family=family,relation=relation,
            object='fixture',duration_ns=ns) for family,relation in labels.items()]})
        for side,ns in [('t',300),('b',200)]}
    pair=dict(side='target',observation_id='t',execution_id='1.1.1.1',stage_index=0,
              focal=frames[0],candidates=frames[1:])
    row=dict(side='target',observation_id='t',comparison={'dependency_chain':{'comparisons':[
        dict(family='ipc',identity='transact[test:1]',status='measured',
             metrics={'client_wait_ns':dict(focal_ns=900,min_ns=400,max_ns=500,delta_ns=400)})]}})
    evidence=operation_resources._compare_resource_dimensions([pair],samples,{'rows':[row]},lambda:None)
    local,ipc=evidence
    assert set(local['dimensions'])==set(operation_resources.DIMENSIONS)
    assert local['dimensions']['application_cpu']['status']=='measured'
    assert local['dimensions']['storage_io']['status']=='measured'
    assert local['dimensions']['ipc']['status']=='linked_other_scope'
    assert ipc['dimensions']['ipc']['status']=='linked_wait'
    assert local['dimensions']['frequency_thermal']['status']==('reference' if hardware else 'insufficient')
    assert local['dimensions']['display']['status']==('reference' if hardware else 'insufficient')
    html=operation_resources.render_resource_assessments(dict(resource_assessments=evidence))
    assert 'transact[test:1]' in html
    assert ('宿主与客体资源归属待核实' in html)==(not hardware)


def test_native_file_io_comparison_requires_complete_file_identity_on_each_control():
    def observation(path, pages, bytes_read, wait):
        return dict(path=path, pages=pages, linked_pages=pages, request_bytes=bytes_read,
                    block_ns=wait+100, wait_ns=wait)

    focal = observation('/data/app/base.apk', 2, 8192, 800)
    equal = observation('/data/app/base.apk', 2, 8192, 200)
    smaller = observation('/data/app/base.apk', 1, 4096, 100)
    unresolved = dict(equal, path=None)
    captured = [dict(observation_id=str(i), side='target', focal=dict(files=[focal]),
                     candidates=[dict(files=[row]) for row in controls])
                for i, controls in enumerate(((equal,), (smaller,), (smaller, equal), (equal, unresolved)))]
    result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                     operation_file_io_pairs=captured))
    matches = [row['comparisons'] for row in result['pairs']]
    assert [rows[0]['kind'] for rows in matches[:3]] == [
        'equal_data_longer_wait', 'more_data', 'mixed_or_no_increase']
    assert [rows[0]['excess_wait_ns'] for rows in matches[:3]] == [600, 700, 600]
    assert matches[3] == []


def test_file_io_receipts_use_source_inode_maps_and_render_missing_identity(tmp_path):
    sources, samples, frames = {}, {}, []
    for side, number, wait in [('target', 1, 700_000), ('baseline', 2, 80_000)]:
        mapping = tmp_path / (side + '.json')
        mapping.write_text(json.dumps({'8:0': {str(number): '/data/app/base.apk'}}), encoding='utf-8')
        sources[side] = dict(source_id=side, io_map_file=str(mapping))
        file = dict(dev='8:0', ino_text=hex(number), pages=1, linked_pages=1, cache_4k_bytes=4096,
                    request_bytes=4096, block_ns=wait+10_000, wait_ns=wait)
        samples[side] = dict(source_id=side, platform='aosp', layer='native', scheduler_coverage='complete',
            gaps={}, evidence=dict(file_storage=dict(page_capture=True, block_capture=True, files=[file])))
        frames.append(dict(side=side, frame_id=number, frame=dict(query_id=side), frame_basis='verified_in_frame'))
    pairs = [dict(side='target', observation_id='t', focal=frames[0], candidates=frames[1:])]
    plan = SimpleNamespace(sources=sources)
    comparison = operation_resources._compare_file_io(plan, pairs, samples, lambda: None)
    html = operation_resources.render_file_io(dict(pairs=pairs, samples=samples, file_io=comparison))
    assert '同量等待更久' in html and '0.620 ms' in html
    frames[0]['intervals'] = [dict(relation='aligned_frame_milestone', reason='scope_unavailable')]
    comparison = operation_resources._compare_file_io(plan, pairs, samples, lambda: None)
    assert comparison and not comparison[0]['comparable']
    html = operation_resources.render_file_io(dict(pairs=pairs, samples=samples, file_io=comparison))
    assert '计时边界未核实' in html and '同量等待更久' not in html
    frames[0].pop('intervals')
    sources['baseline'].clear()
    sources['baseline'].update(source_id='baseline')
    samples['baseline']['evidence']['file_storage']['files'][0].pop('path')
    comparison = operation_resources._compare_file_io(plan, pairs, samples, lambda: None)
    html = operation_resources.render_file_io(dict(pairs=pairs, samples=samples, file_io=comparison))
    assert not comparison and '缺少可核验的双侧文件身份' in html
    assert 'dev 8:0 ino 0x2' in html and '文件路径待核实' in html
    assert '/data/app/base.apk' in html


@pytest.mark.parametrize('insert_gap', [False, True])
def test_native_io_caller_requires_linked_reason_after_guest_wake(tmp_path, insert_gap):
    trace = tmp_path/'caller.ftrace'
    lines = [
        'app-12 (12) [000] .... 1.000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=40 prev_state=R ==> next_comm=app next_pid=12 next_prio=40',
        'worker-31 (31) [000] .... 1.001000: sched_switch: prev_comm=app prev_pid=12 prev_prio=40 prev_state=S ==> next_comm=worker next_pid=31 next_prio=40',
        'udk-irq-1-22 (2) [001] .... 1.002000: sched_wakeup: comm=app pid=12 prio=40 target_cpu=000',
        'udk-irq-1-22 (2) [001] .... 1.002001: sched_blocked_reason: pid=12 iowait=0 caller=fusion_page_load+0x24/0x50[sysmgr.elf] delay=1000000',
        'app-12 (12) [000] .... 1.002020: sched_switch: prev_comm=worker prev_pid=31 prev_prio=40 prev_state=S ==> next_comm=app next_pid=12 next_prio=40',
        'idle-0 (0) [000] .... 1.003000: sched_switch: prev_comm=app prev_pid=12 prev_prio=40 prev_state=S ==> next_comm=idle next_pid=0 next_prio=40',
    ]
    if insert_gap:
        lines.insert(3,'udk-irq-1-22 (2) [001] .... 1.002000: tracing_mark_write: C|2|count|1')
    trace.write_text('\n'.join(lines)+'\n',encoding='utf8')
    window = dict(start_ns=1_000_000_000,end_ns=1_003_000_000)
    receipt = native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='s',path=str(trace),format='text_ftrace',platform='guest'),
        configuration=_config(),catalogue_application='app',thread_id=0,**window,
        operation_resource_windows=[dict(id='frame',**window,evidence_only=1,
            frames=[dict(observation_id='target',thread_id=12,**window,file_storage=1),
                    dict(observation_id='audit',thread_id=12,**window,frame_depth=1)])]))
    frame, audit = receipt['windows'][0]['frames']
    depth=audit['depth']
    assert depth['scope']=='same_trace' and 'io' not in depth
    assert not depth['trace_io']['page_capture'] and not depth['trace_io']['block_capture']
    assert depth['account']['linked_wait_ns']==0
    if insert_gap:
        assert 'thread_io_caller' not in depth
    else:
        assert depth['thread_io_caller']['caller']=='fusion_page_load'
    assert frame['scheduler']['io_wait_ns']==1_000_000
    if insert_gap:
        assert frame['io_wait_callers']==[]
    else:
        group, = frame['io_wait_callers']
        assert (group['caller'],group['module'],group['count'],group['duration_ns'],group['longest_ns'],
                group['raw_iowait_zero_count'])==('fusion_page_load','[sysmgr.elf]',1,1_000_000,1_000_000,1)


def test_file_request_separates_completion_wakeup_and_running(tmp_path):
    trace = tmp_path/'request.ftrace'
    trace.write_text('\n'.join([
        'app-12 (12) [000] .... 1.000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=40 prev_state=R ==> next_comm=app next_pid=12 next_prio=40',
        'app-12 (12) [000] .... 1.000100: mm_filemap_add_to_page_cache: dev=8:0 ino=2 index=0',
        'app-12 (12) [000] .... 1.000400: block_rq_issue: dev=8:0 sector=100 nr_sector=8 rwbs=R',
        'worker-31 (31) [000] .... 1.001000: sched_switch: prev_comm=app prev_pid=12 prev_prio=40 prev_state=D ==> next_comm=worker next_pid=31 next_prio=40',
        'worker-31 (31) [000] .... 1.001750: block_rq_complete: dev=8:0 sector=100 nr_sector=8 error=0',
        'worker-31 (31) [000] .... 1.001900: sched_blocked_reason: pid=12 iowait=1 caller=io_schedule+0x4/0x30',
        'worker-31 (31) [000] .... 1.002000: sched_wakeup: comm=app pid=12 prio=40 target_cpu=000',
        'app-12 (12) [000] .... 1.002020: sched_switch: prev_comm=worker prev_pid=31 prev_prio=40 prev_state=S ==> next_comm=app next_pid=12 next_prio=40',
        'idle-0 (0) [000] .... 1.003000: sched_switch: prev_comm=app prev_pid=12 prev_prio=40 prev_state=S ==> next_comm=idle next_pid=0 next_prio=40',
    ])+'\n',encoding='utf-8')
    window = dict(start_ns=1_000_000_000,end_ns=1_003_000_000)
    request = dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='s',path=str(trace),format='text_ftrace',platform='aosp'),
        configuration=_config(),catalogue_application='app',thread_id=0,**window,
        operation_resource_windows=[dict(id='frame',**window,evidence_only=1,
            frames=[dict(observation_id='target',thread_id=12,**window,file_storage=1),
                    dict(observation_id='worker',thread_id=31,**window,file_storage=1)])])
    original = native_unit.execute(request)
    with native_unit.summary_fact_cache(tmp_path) as query:
        assert query(request,cancelled=lambda:False) == original
        assert query(request,cancelled=lambda:False) == original
        assert len(list(tmp_path.glob('summary-*.psfacts'))) == 1
        # Distinct retained parser windows require their own facts.
        extended = dict(window,end_ns=window['end_ns']+1_000_000)
        changed = dict(request,**extended,operation_resource_windows=[
            dict(request['operation_resource_windows'][0],**extended)])
        assert query(changed,cancelled=lambda:False) == native_unit.execute(changed)
        assert len(list(tmp_path.glob('summary-*.psfacts'))) == 2
    frame,worker = original['windows'][0]['frames']
    depth_request=dict(request,operation_resource_windows=[dict(request['operation_resource_windows'][0],
        frames=[dict(observation_id='target',thread_id=12,**window,frame_depth=1)])])
    depth=native_unit.execute(depth_request)['windows'][0]['frames'][0]['depth']
    assert depth['io']['request_bytes']==4096
    assert depth['io']['longest_linked_wait']['completion_to_wake_ns']==250_000
    assert depth['account']['linked_wait_ns']==1_000_000
    assert worker['io_wait_callers']==[]
    file, = frame['file_storage']['files']
    assert (file['request_bytes'],file['block_ns'],file['wait_ns'])==(4096,1_350_000,1_000_000)
    assert (file['completion_to_wake_ns'],file['wake_to_resume_ns'])==(250_000,20_000)
    # Warm the shared Store with an application-behavior query before asking
    # for file, block request and scheduler evidence over its own frame window.
    cache = tmp_path/'shared'
    cache.mkdir()
    source = dict(request['source'],_summary_shared_store=1)
    behavior = dict(schema=request['schema'],source=source,configuration=request['configuration'],
                    thread_id=0,operation_behavior_only=True,**window)
    with native_unit.summary_fact_cache(cache) as query:
        query(behavior,cancelled=lambda:False)
        shared = query(dict(request,source=source),cancelled=lambda:False)
        assert shared['windows'] == original['windows']
        assert len(list(cache.glob('summary-*.psfacts'))) == 1


@pytest.mark.parametrize('lost', [False, True])
def test_main_cpu_zero_requires_continuous_scheduler_evidence(tmp_path, lost):
    trace = tmp_path / 'sleep.ftrace'
    trace.write_text(('# CPU: 0 [LOST 4 EVENTS]\n' if lost else '') +
        'idle-0 (0) [000] .... 1.000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=12 next_prio=120\n'
        'app-12 (12) [000] .... 1.002: sched_switch: prev_comm=app prev_pid=12 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n'
        'idle-0 (0) [000] .... 1.006: sched_waking: comm=app pid=12 prio=120 target_cpu=000\n'
        'idle-0 (0) [000] .... 1.008: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=12 next_prio=120\n',
        encoding='utf8')
    windows = [dict(id=i, start_ns=a*1_000_000, end_ns=b*1_000_000)
               for i, (a, b) in enumerate([(1002,1006),(1000,1006),(999,1006),(1008,1009)])]
    result = native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='s', path=str(trace), format='text_ftrace', platform='aosp'),
        configuration=_config(), catalogue_application='app', thread_id=0,
        start_ns=999_000_000, end_ns=1_009_000_000, operation_resource_windows=windows))
    sleep, mixed, partial, outside = result['windows']
    cpu = [w['families']['application_cpu'] for w in result['windows']]
    if lost:
        assert result['trace_integrity']['status']=='loss_observed'
        assert all(c['main_scheduler_coverage']=='incomplete' for c in cpu)
        assert not cpu[0]['metrics']
        return
    assert [c['main_scheduler_coverage'] for c in cpu]==['complete','complete','incomplete','incomplete']
    assert {(m['metric'],m['object'],m['value']) for m in cpu[0]['metrics']}=={
        ('running_ns','main',0), ('runnable_ns','main',0)}
    assert all(0<=m['first_source_line']<m['last_source_line'] for m in cpu[0]['metrics'])
    assert not cpu[3]['metrics']
    pairs = [dict(execution_id='r', index=i, windows={}, compatible_layer=1,
                  target=w, baseline=sleep) for i,w in enumerate((mixed, partial))]
    verified, gap = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        operation_resource_pairs=pairs))['stages']
    assert {m['metric']:m['delta'] for m in verified['families']['application_cpu']['shared_metrics']}=={
        'running_ns':2_000_000, 'runnable_ns':0}
    assert not gap['families']['application_cpu']['shared_metrics']
    html=operation_resources.render(dict(stages=[gap]))
    assert '主线程调度记录不完整' in html and '主线程 CPU 运行时间为' not in html


@pytest.mark.parametrize('platform,fmt', [('aosp', 'text_ftrace'), ('guest', 'text_ftrace'),
                                         ('harmony', 'text_ftrace'), ('harmony', 'openharmony_sys')])
def test_stage_only_resources_use_existing_store_without_saving_cold_snapshot(tmp_path, capfd, platform, fmt):
    from perfsage.vnext.summary_sources import SummarySourceInputs
    from test_sys_native_facts import capture, sw

    if fmt == 'openharmony_sys':
        path = capture(tmp_path/'stage.sys', [
            (1000, 'sched_switch', 12, sw(0, 12)),
            (2000, 'print', 12, dict(buf='B|12|work')),
            (6000, 'print', 12, dict(buf='E')),
            (9000, 'sched_switch', 12, sw(12, 0, 'S')),
        ], names={12:'app'}, processes={12:12})
    else:
        path = tmp_path/'stage.ftrace'
        # Both scheduler endpoints lie beyond the normal 200 ms window padding.
        path.write_text(
            'idle-0 (0) [000] .... 0.500: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=12 next_prio=120\n'
            'app-12 (12) [000] .... 1.000002: print: B|12|work\n'
            'app-12 (12) [000] .... 1.000006: print: E\n'
            'app-12 (12) [000] .... 1.500: sched_switch: prev_comm=app prev_pid=12 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n',
            encoding='utf-8')
    source = dict(source_id='s', path=str(path), format=fmt, platform=platform, status='observed', side='target')
    inputs = SummarySourceInputs(tmp_path, dict(sources=[source], config=dict(frame_platform=platform)))
    windows = [dict(id=i, start_ns=lo, end_ns=hi, frames=[]) for i, (lo, hi) in enumerate(
        [(1_000_003_000, 1_000_005_000), (1_000_005_000, 1_000_007_000)])]
    request = dict(schema='native-summary-frame-scan-request/1', source=source, configuration=inputs.configuration,
                   catalogue_application='app', thread_id=0, start_ns=windows[0]['start_ns'],
                   end_ns=windows[-1]['end_ns'], operation_resource_windows=windows)
    with inputs.cached(workers=1):
        inputs.operation_behavior_batch('s', [dict(id='op', start_ns=1_000_001_000, end_ns=1_000_009_000,
            startup_frames=[dict(observation_id='f', thread_id=12, start_ns=1_000_003_000)])], lambda:None)
        capfd.readouterr()
        cold = inputs.execute(dict(request, reuse_source_only=1), cancelled=lambda:False)
        log = capfd.readouterr().err
        assert 'status=saved' not in log and 'status=hit' not in log
        assert not list(tmp_path.rglob('*.psfacts'))
        assert [row['id'] for row in cold['windows']] == [0, 1]
        full = inputs.execute(request, cancelled=lambda:False)
        assert 'native_summary_shared_store_build' in capfd.readouterr().err
        warm = inputs.execute(dict(request, reuse_source_only=1), cancelled=lambda:False)
        assert 'status=hit source=s storage=memory' in capfd.readouterr().err
        assert cold == full == warm


@pytest.mark.parametrize('platform,layer', [('aosp', 'native'), ('harmony', 'native'),
                                           ('guest', 'host_or_guest_unresolved')])
def test_native_resource_query_batches_stages_and_clips_scheduler_intervals(tmp_path, platform, layer, capfd):
    from concurrent.futures import ThreadPoolExecutor
    from perfsage.native_trace_text import export_window

    trace = tmp_path / 'system.ftrace'
    trace.write_text(
        'idle-0 (0) [000] .... 1.000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=12 next_prio=120\n'
        'app-12 (12) [000] .... 1.0005: tracing_mark_write: B|12|mm_vmscan_direct_reclaim\n'
        'app-12 (12) [000] .... 1.001: cpu_frequency: state=1000000 cpu_id=0\n'
        'app-12 (12) [000] .... 1.002: irq_handler_entry: irq=3 name=device\n'
        'app-12 (12) [000] .... 1.003: irq_handler_exit: irq=3 ret=handled\n'
        'app-12 (12) [000] .... 1.0035: tracing_mark_write: E|12\n'
        'app-12 (12) [000] .... 1.004: sched_switch: prev_comm=app prev_pid=12 prev_prio=120 prev_state=R ==> next_comm=swapper next_pid=0 next_prio=120\n'
        'idle-0 (0) [000] .... 1.008: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=12 next_prio=120\n'
        'app-12 (12) [000] .... 1.010: sched_switch: prev_comm=app prev_pid=12 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n',
        encoding='utf-8')
    source = dict(source_id='s', path=str(trace), format='text_ftrace', platform=platform)
    windows = [dict(id=1, start_ns=1_001_000_000, end_ns=1_003_000_000),
               dict(id=2, start_ns=1_005_000_000, end_ns=1_007_000_000)]
    windows[0]['frames'] = [dict(observation_id='jank-1', thread_id=12,
                                start_ns=1_001_500_000, end_ns=1_002_500_000)]
    windows.append(dict(id=3,start_ns=1_008_000_000,end_ns=1_009_000_000,evidence_only=1,frames=[
        dict(observation_id='dependency',thread_id=12,query_kind='dependency',
             start_ns=1_008_000_000,end_ns=1_009_000_000),
        dict(observation_id='shared-cpu',thread_id=12,query_kind='dependency',scheduler_only=1,
             start_ns=1_008_000_000,end_ns=1_009_000_000)]))
    request = dict(schema='native-summary-frame-scan-request/1', source=source,
        configuration=_config(), catalogue_application='app', thread_id=0,
        start_ns=windows[0]['start_ns'], end_ns=windows[-1]['end_ns'], operation_resource_windows=windows)
    receipt = native_unit.execute(request)
    other_trace = tmp_path / 'other.ftrace'
    other_trace.write_bytes(trace.read_bytes())
    other_request = dict(request, source=dict(source, source_id='other', path=str(other_trace)))
    other_receipt = native_unit.execute(other_request)
    scratch = tmp_path / 'concurrent-cache'
    scratch.mkdir()
    with native_unit.summary_fact_cache(scratch) as query, ThreadPoolExecutor(max_workers=2) as pool:
        for _ in range(2):
            receipts = pool.map(lambda item: query(item, cancelled=lambda:False), (request, other_request))
            assert list(receipts) == [receipt, other_receipt]
        assert len(list(scratch.glob('summary-*.psfacts'))) == 2
        assert len(list(scratch.glob('text-*.psindex'))) == 2
    capfd.readouterr()
    with native_unit.summary_fact_cache(tmp_path) as query:
        assert query(request,cancelled=lambda:False) == receipt
        assert query(request,cancelled=lambda:False) == receipt
        assert len(list(tmp_path.glob('summary-*.psfacts'))) == 1
        for i, window in enumerate((windows[0], windows[-1])):
            export_bounds=(window['start_ns'],window['end_ns'])
            ordinary,shared=tmp_path/f'ordinary-{i}.ftrace',tmp_path/f'shared-{i}.ftrace'
            expected=export_window(source,ordinary,*export_bounds)
            assert export_window(source,shared,*export_bounds,native_export=query.export_source)==expected
            assert ordinary.read_bytes()==shared.read_bytes()
        assert query(dict(request,reuse_source_only=1),cancelled=lambda:False)==receipt
        assert len(list(tmp_path.glob('summary-*.psfacts'))) == 1
        assert len(list(tmp_path.glob('text-*.psindex'))) == 1
    trace_log=capfd.readouterr().err
    assert trace_log.count('[native_summary_input] status=opened')==1
    assert trace_log.count('[native_summary_text_index] status=built')==1
    resident_cache = tmp_path/'resident-cache'
    resident_cache.mkdir()
    resident_request = dict(request, source=dict(source, _summary_shared_store=1))
    with native_unit.summary_fact_cache(resident_cache) as query, ThreadPoolExecutor(max_workers=2) as pool:
        first_query, second_query = pool.map(lambda item: query(item, cancelled=lambda:False),
                                             [resident_request, resident_request])
    assert first_query['windows'] == second_query['windows'] == receipt['windows']
    trace_log = capfd.readouterr().err
    assert trace_log.count('[native_summary_shared_store_build]') == 1
    assert trace_log.count('storage=memory') == 1
    assert receipt['schema'] == 'native-operation-resource-windows/1'
    assert receipt['layer'] == layer
    first, second, targeted = receipt['windows']
    assert [first['id'], second['id'],targeted['id']] == [1, 2, 3]
    assert [len(w['families']) for w in (first, second,targeted)] == [8, 8, 0]
    dependency, shared = targeted['frames']
    assert shared['scheduler']==dependency['scheduler'] and not any(shared['families'].values())
    assert dependency['scheduler']['covered_ns']==dependency['scheduler']['running_ns']==1_000_000
    interval, = dependency['scheduler']['intervals']
    assert (interval['state'],interval['start_ns'],interval['end_ns'])==('running',1_008_000_000,1_009_000_000)
    assert interval['first_source_line']>=0 and not dependency['content_paths']
    def values(window, family):
        return {(row['metric'],row['object']):row['value'] for row in window['families'][family]['metrics']}
    assert values(first, 'system_cpu')['busy_ns','0'] == 2_000_000
    assert values(second, 'system_cpu')['busy_ns','0'] == 0
    assert values(second, 'system_cpu')['idle_ns','0'] == 2_000_000
    assert values(first, 'interrupts')['cpu_handler_ns','irq / CPU 0'] == 1_000_000
    measured = first['frames'][0]
    assert measured['observation_id'] == 'jank-1'
    assert measured['totals']['memory'] == [
        dict(relation='thread_reclaim_or_compaction', object='mm_vmscan_direct_reclaim', duration_ns=1_000_000)]
    assert measured['totals']['interrupts'] == [dict(relation='same_cpu_running_overlap', object='irq',
                                                   duration_ns=500_000)]
    assert measured['families']['interrupts'][0]['start_ns'] == 1_002_000_000
    assert measured['totals']['frequency_thermal'][0]['duration_ns'] == 1_000_000
    assert second['families']['ipc']['status'] == 'unavailable'
    request = dict(schema='native-operation-evidence-comparison-request/1', operation_resource_pairs=[
        dict(execution_id='r', index=0, windows={'s': [1, 2]}, compatible_layer=1,
             target=first, baseline=second),
        dict(execution_id='r', index=1, windows={'s': [1, 2]}, compatible_layer=0,
             target=first, baseline=None)])
    compared = native_unit.execute(request)
    a,b = compared['stages']
    assert next(row['delta'] for row in a['families']['system_cpu']['shared_metrics']
                if row['metric'] == 'busy_ns') == 2_000_000
    assert b['families']['system_cpu']['baseline'] is None
    assert b['families']['system_cpu']['shared_metrics'] == []
    lead, details = operation_resources.render(compared).split('<details', 1)
    assert '系统资源与运行背景结论' in lead
    assert '已观测到同口径阶段资源指标的累计值差异' in lead
    assert '可对照的资源证据不足' in lead
    assert '资源差异影响的帧数待核实' in lead
    assert 'jank-1' in lead and '0.500 ms' in lead
    assert '系统资源与运行背景明细' in details


def test_resource_orchestration_has_no_reads_without_admitted_stages(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail('no stage may not query Trace')
    monkeypatch.setattr(native_unit, 'execute', unexpected)
    assert operation_resources.collect(None, None, {'windows': {'s': (1,2)}}, lambda: None) is None


def test_resource_query_preserves_side_platform_on_borrowed_trace(monkeypatch):
    sources = {'a': dict(source_id='a', side='target', platform='aosp'),
               'b': dict(source_id='b', side='baseline')}

    @contextmanager
    def borrow(ids, check):
        yield {sid: sources[sid] for sid in ids}

    def execute(request, **kwargs):
        source = request['source']
        platform = source.get('platform') or source['analysis_platform']
        layer = 'host_or_guest_unresolved' if platform == 'guest' else 'native'
        return dict(schema='native-operation-resource-windows/1', platform=platform, layer=layer, windows=[])

    monkeypatch.setattr(native_unit, 'execute', execute)
    config = {'frame_platform_by_side': {'target': 'guest', 'baseline': 'harmony'}}
    inputs = SimpleNamespace(configuration=config, borrow=borrow)
    _, coverage = operation_resources._measure_windows(inputs, 'app',
        {sid: [dict(id=0, start_ns=1, end_ns=2, frames=[])] for sid in sources}, lambda: None)
    assert (coverage['a']['platform'], coverage['a']['layer']) == ('guest', 'host_or_guest_unresolved')
    assert (coverage['b']['platform'], coverage['b']['layer']) == ('harmony', 'native')
    assert sources['a']['platform'] == 'aosp' and 'analysis_platform' not in sources['b']


def test_resource_orchestration_preserves_single_side_failure(monkeypatch):
    sources = {'a': dict(source_id='a',side='target'), 'b': dict(source_id='b',side='baseline')}
    reads = []
    @contextmanager
    def borrow(ids, check):
        reads.append(tuple(ids))
        if ids == ['b']:
            raise OSError('Trace unavailable')
        yield {'a': sources['a']}
    def execute(request, **kwargs):
        if 'operation_resource_windows' in request:
            return dict(schema='native-operation-resource-windows/1', layer='native', platform='aosp',
                        windows=[dict(w,families={}) for w in request['operation_resource_windows']])
        assert all(row['target'] is not None and row['baseline'] is None and not row['compatible_layer']
                   for row in request['operation_resource_pairs'])
        return dict(schema='native-operation-resource-comparison/1', stages=[])
    monkeypatch.setattr(native_unit,'execute',execute)
    stages = [dict(execution_id='x',index=i,windows={'a':(i,i+1),'b':(i,i+1)}) for i in (1, 2)]
    packet = operation_resources.collect(SimpleNamespace(borrow=borrow,configuration={}),
        SimpleNamespace(sources=sources,rows={},operation={'app_name':'app'}),dict(stages=stages),lambda: None)
    assert reads == [('a',),('b',)]
    assert packet['sources']['b']['reason'] == 'resource_query_failed'


@pytest.mark.parametrize('platform,mixed_failure', [('aosp',False), ('harmony',False), ('guest',False), ('aosp',True)])
def test_targeted_and_stage_resources_share_only_the_same_source(platform, mixed_failure):
    sources = {sid: dict(source_id=sid, side=side, platform=platform)
               for sid, side in (('a', 'target'), ('b', 'baseline'))}
    plan = SimpleNamespace(operation={'app_name': 'app'}, sources=sources)
    stage = dict(execution_id='execution', index=3, windows={'a': [0, 40], 'b': [100, 140]})
    flow = dict(stages=[stage])
    frames = [dict(source_id=sid, observation_id=sid, frame_id=1, thread_id=1,
                   start_ns=start+10, end_ns=start+20, state=1)
              for sid, (start, _) in stage['windows'].items()]
    work = dict(schema='operation-frame-work-comparison/1', focus_windows=[], rows=[dict(
        execution_id='execution', stage_index=3, side='target', observation_id='a',
        focal=frames[0], candidates=frames[1:])])
    requests = []

    @contextmanager
    def borrow(ids, check):
        sid, = ids
        yield {sid: sources[sid]}

    def execute(request, *, cancelled):
        sid = request['source']['source_id']
        windows = request['operation_resource_windows']
        modes = tuple(window.get('evidence_only', 0) for window in windows)
        requests.append((sid, modes))
        if mixed_failure and sid=='a' and modes==(1,0):
            raise OSError('combined read failed')
        return dict(schema='native-operation-resource-windows/1', platform=platform,
                    layer='host_or_guest_unresolved' if platform=='guest' else 'native',
                    windows=[dict(window, families={}, frames=[dict(frame, families={}, scheduler={'covered_ns': 10})
                             for frame in window['frames']]) for window in windows])

    def compare(request, *, cancelled):
        return dict(schema='native-operation-resource-comparison/1', stages=[dict(
            row, frames={side: row[side]['frames'] for side in ('target', 'baseline')})
            for row in request['operation_resource_pairs']])

    inputs = SimpleNamespace(configuration={}, borrow=borrow, execute=execute, execute_uncached=compare)
    check = lambda: None
    separate = operation_resources.measure_targeted(inputs, plan, flow, work, check)
    separate_stages = operation_resources.collect(inputs, plan, flow, check, include_frame_evidence=False)
    assert requests==[('a',(1,)),('b',(1,)),('a',(0,)),('b',(0,))]
    requests.clear()

    batched = operation_resources.measure_targeted(inputs, plan, flow, work, check, background_stages=[stage])
    batched_stages = operation_resources.collect(inputs, plan, flow, check, include_frame_evidence=False,
                                                 stage_scan=batched.pop('stage_scan'))
    assert batched=={key: value for key, value in separate.items() if key!='stage_scan'}
    assert batched_stages==separate_stages
    expected = [('a',(1,0)),('b',(1,0))]
    if mixed_failure:
        expected += [('a',(1,)),('a',(0,))]
    assert requests==expected


@pytest.mark.parametrize('target_io,expected',[(0,0),(2,1),(None,1)])
def test_on_demand_resource_details_use_both_sides(monkeypatch,target_io,expected):
    sources={sid:dict(source_id=sid,side=side,platform='aosp')
             for sid,side in (('a','target'),('b','baseline'))}
    frames=[]
    for sid in sources:
        covered=5 if sid=='a' and target_io is None else 10
        scheduler=dict(covered_ns=covered,io_wait_ns=(target_io or 0) if sid=='a' else 0,runnable_ns=0)
        frames.append(dict(source_id=sid,observation_id=sid,frame_id=1,thread_id=1,start_ns=10,end_ns=20,state=1,
                           work=dict(in_frame=dict(start_ns=10,end_ns=20,operation_scheduler=scheduler))))
    row=dict(execution_id='r',stage_index=0,side='target',observation_id='a',
             focal=frames[0],candidates=frames[1:])
    owner=dict(source_id='a',thread_id=1,frame_id=1,phase='in_frame',start_ns=12,end_ns=15)
    work=dict(schema='operation-frame-work-comparison/1',rows=[row],focus_windows=[
        dict(owner,reason='work_delta',state='running_ns',name='traversal'),
        dict(owner,reason='closing_wakeup_origin_unconfirmed',evidence={'waker_tid':2})])
    flow=dict(stages=[dict(execution_id='r',index=0,windows=dict.fromkeys(sources,(0,30)))])
    calls={}
    def measure(inputs,app,requests,check):
        calls.update(requests)
        return {},{}
    monkeypatch.setattr(operation_resources,'_measure_windows',measure)
    operation_resources.measure_targeted(None,SimpleNamespace(sources=sources,operation={'app_name':'app'}),
                                         flow,work,lambda:None,on_demand=True)
    assert all(len(windows)==1 for windows in calls.values())
    assert {sid:(w[0]['frames'][0]['file_storage'],w[0]['frames'][0]['runnable_detail'])
            for sid,w in calls.items()}==dict.fromkeys(sources,(expected,int(target_io is None)))


def test_detail_cutoff_keeps_whole_frames_and_shared_sample_needed_by_shorter_frame(monkeypatch):
    sources={sid:dict(source_id=sid,side=side,platform='aosp')
             for sid,side in (('a','target'),('b','baseline'))}
    scale=1_000_000
    def frame(sid,identity,number,end):
        return dict(source_id=sid,observation_id=identity,frame_id=number,thread_id=1,
                    start_ns=10*scale,end_ns=end,state=1)
    shared=frame('b','control',3,10*scale+750_000)
    rows=[dict(execution_id='r',stage_index=0,side='target',observation_id=name,
               focal=frame('a',name,i,(10+length)*scale),candidates=[shared],detail_min_ns=minimum)
          for i,(name,length,minimum) in enumerate((('long',100,scale),('short',50,500_000)),1)]
    start=10*scale
    work=dict(schema='operation-frame-work-comparison/1',rows=rows,focus_windows=[
        dict(source_id='b',thread_id=1,frame_id=3,reason='aligned_frame_milestone',
             phase='in_frame',name='layout_to_draw',start_ns=start,end_ns=start+width)
        for width in (499_999,500_000)])
    flow=dict(stages=[dict(execution_id='r',index=0,windows=dict.fromkeys(sources,(0,120*scale)))])
    requests={}
    def measure(inputs,app,by_source,check):
        requests.update(by_source)
        return {},{}
    monkeypatch.setattr(operation_resources,'_measure_windows',measure)
    result=operation_resources.measure_targeted(None,SimpleNamespace(sources=sources,operation={'app_name':'app'}),
                                                 flow,work,lambda:None)
    assert [w['end_ns']-w['start_ns'] for w in requests['b']]==[750_000,500_000]
    long,short=result['pairs']
    assert long['candidates'][0]['frame']==short['candidates'][0]['frame']
    assert not long['candidates'][0]['intervals'] and len(short['candidates'][0]['intervals'])==1


def test_targeted_uses_native_windows_only_for_admitted_frames_and_work(monkeypatch):
    sources = {'a':dict(source_id='a',side='target',platform='guest'),
               'b':dict(source_id='b',side='baseline',platform='guest')}
    stage = dict(execution_id='r',index=2,windows={'a':[0,30],'b':[100,130]})
    target = dict(source_id='a',observation_id='target-id',frame_id=1,thread_id=12,start_ns=10,end_ns=20,state=1)
    baseline = dict(source_id='b',observation_id=None,frame_id=2,thread_id=21,start_ns=110,end_ns=120,state=0,
        work=dict(in_frame=dict(operation_state_slices=[dict(name='layout',intervals={'running_ns':[[112,115]]})])))
    focal = dict(execution_id='r',stage_index=2,side='target',observation_id='target-id',
                 focal=target,candidates=[baseline],
                 comparison=dict(in_frame=dict(work=[dict(name='layout',state='running_ns',delta_ns=3)])))
    owner = dict(source_id='a',thread_id=12,frame_id=1,phase='in_frame',observation_id='target-id')
    work = dict(schema='operation-frame-work-comparison/1',rows=[focal,focal,
        dict(execution_id='r',side='target',observation_id='missing',candidates=[],gaps=['no_verified_control'])],
        focus_windows=[dict(owner,start_ns=12,end_ns=16,reason='work_delta',name='layout',state='running_ns'),
            dict(owner,caller_thread_id=12,start_ns=12,end_ns=16,reason='verified_dependency_worker',
                 thread_id=91,name='in_frame:render:postAndWait',evidence={'wakeup_source_line':8}),
            dict(owner,caller_thread_id=12,start_ns=12,end_ns=16,reason='aligned_frame_milestone',
                 thread_id=91,name='in_frame:render:postAndWait',evidence={'wakeup_source_line':8}),
            dict(owner,start_ns=3,end_ns=5,reason='dependency_interval',worker_tid=90,evidence_ref='link1'),
            dict(owner,start_ns=4,end_ns=7,reason='dependency_interval'),
            dict(owner,start_ns=15,end_ns=32,reason='dependency_interval',evidence_ref='crosses_stage')])
    requests=[]

    @contextmanager
    def borrow(ids, check):
        yield {sid:sources[sid] for sid in ids}

    def execute(request, **kwargs):
        sid=request['source']['source_id']
        requests.append((sid,request['operation_resource_windows']))
        if sid=='b':
            raise OSError('baseline read error')
        return dict(schema='native-operation-resource-windows/1',layer='host_or_guest_unresolved',platform='guest',
                    windows=[dict(window,frames=[dict({key:value for key,value in frame.items()
                                                       if key not in ('file_storage','runnable_detail')},
                        scheduler={'covered_ns':frame['end_ns']-frame['start_ns']},
                        families={},content_paths=[]) for frame in window['frames']])
                        for window in request['operation_resource_windows']])
    monkeypatch.setattr(native_unit,'execute',execute)
    packet=operation_resources.collect_targeted(SimpleNamespace(borrow=borrow,configuration={}),
        SimpleNamespace(sources=sources,operation={'app_name':'app'}),dict(stages=[stage]),work,lambda:None)
    assert [sid for sid,_ in requests]==['a','b'] and not packet['causal_claim']
    assert all(window['evidence_only']==1 for _,windows in requests for window in windows)
    assert [len(windows) for _,windows in requests]==[3,2]
    first, duplicate, missing=packet['pairs']
    assert first['focal']==duplicate['focal']
    assert missing['focal'] is None and 'verified_control_frame_unavailable' in missing['gaps']
    assert first['focal']['intervals'][-1]['reason']=='interval_outside_comparable_stage'
    assert first['focal']['intervals'][-2]['reason']=='dependency_link_unverified'
    sample=packet['samples'][first['focal']['frame']['query_id']]
    assert sample['scheduler_coverage']=='complete'
    assert sample['gaps']['capture_layer']=='host_guest_resource_attribution_unverified'
    assert sample['gaps']['ipc']=='no_transaction_endpoint_for_thread'
    worker=next(row for row in first['focal']['intervals'] if row['relation']=='dependency_worker_overlap')
    assert packet['samples'][worker['query_id']]['thread_id']==90
    worker_request = next(frame for window in requests[0][1] for frame in window['frames']
                          if frame['thread_id']==91)
    assert worker_request['file_storage']==worker_request['runnable_detail']==worker_request['resource_assessment']==1
    same_measurement=[row for row in first['focal']['intervals']
                      if row.get('thread_id')==91]
    first_id,second_id=(row['query_id'] for row in same_measurement)
    assert first_id!=second_id
    assert sum(frame['thread_id']==91 for window in requests[0][1] for frame in window['frames'])==1
    assert dict(packet['samples'][first_id]['evidence'],observation_id=second_id)==packet['samples'][second_id]['evidence']
    artifact=operation_resources.targeted_resource_artifact(packet)
    assert artifact['schema']=='operation-targeted-resources/2'
    for query_id,sample in artifact['samples'].items():
        metadata=artifact['sources'][sample['source_metadata']]
        restored={key:value for key,value in sample.items() if key!='source_metadata'}
        assert dict(restored,**metadata)==packet['samples'][query_id]
    control, = first['candidates']
    assert control['intervals'][0]['relation']=='counterpart_work'
    assert packet['samples'][control['frame']['query_id']]['reason']=='resource_query_failed'


def test_targeted_reuses_saved_frame_evidence_at_exact_identity(monkeypatch):
    target = dict(source_id='a',observation_id='frame',frame_id=1,thread_id=12,start_ns=10,end_ns=20,state=1)
    previous = dict(target,scheduler={'covered_ns':8},families={})
    coverage = dict(layer='native',platform='aosp',capture_coverage={'scheduler':'partial'})
    background = dict(sources={'a':coverage},stages=[
        dict(coverage={'target': {'source_id':'a'}},frames={'target':[previous]})])
    work = dict(schema='operation-frame-work-comparison/1',focus_windows=[],rows=[
        dict(execution_id='r',stage_index=0,side='target',observation_id='frame',focal=target,candidates=[])])
    plan = SimpleNamespace(sources={'a':{'side':'target','platform':'aosp'}},operation={'app_name':'app'})
    flow = dict(stages=[dict(execution_id='r',index=0,windows={'a':[0,30]})])

    def forbidden(*args,**kwargs):
        pytest.fail('exact saved evidence should not query Trace')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    result = operation_resources.collect_targeted(None,plan,flow,work,lambda:None,background=background)
    sample, = result['samples'].values()
    assert sample['origin']=='saved' and sample['evidence']==previous
    assert sample['scheduler_coverage']=='partial'
    assert sample['gaps']['scheduler']=='thread_state_coverage_partial'


def test_targeted_local_resources_prefer_matched_milestone_and_preserve_limits():
    def sample(reclaim, interrupt, io_wait, layer='native'):
        return dict(status='observed', scheduler_coverage='complete', platform='aosp', layer=layer,
            evidence=dict(totals={
                'memory': [dict(relation='thread_reclaim_or_compaction',
                                object='mm_vmscan_direct_reclaim', duration_ns=reclaim*1000)],
                'interrupts': [dict(relation='same_cpu_running_overlap', object='irq', duration_ns=interrupt*1000)],
                'storage_io': [dict(relation='thread_io_wait', object='I/O wait', duration_ns=io_wait*1000)],
            }))

    def frame(identity, whole, milestone):
        return dict(observation_id=identity, frame={'query_id':whole}, frame_basis='verified_in_frame', intervals=[
            dict(relation='aligned_frame_milestone', query_id=milestone,
                 evidence_refs={'name':'layout_to_draw'})])

    pair = dict(side='target', observation_id='target', execution_id='run', stage_index=0,
                focal=frame('target','t','tm'), candidates=[
                    frame('baseline-1','b1','b1m'), frame('baseline-2','b2','b2m')])
    samples = dict(t=sample(100,30,70), b1=sample(40,10,35), b2=sample(60,20,40),
                   tm=sample(60,12,40), b1m=sample(11,2,10), b2m=sample(20,4,15))
    samples['b2m']['evidence']['totals'].pop('interrupts')
    local = operation_resources._compare_local_resources([pair], samples, lambda: None)
    packet = dict(local_comparisons=local, file_io=[dict(side='target', observation_id='target', comparable=True,
                  comparisons=[dict(kind='more_data', excess_wait_ns=3)])])
    memory, = operation_resources.targeted_findings(packet, set())
    assert memory['delta_ns']==40_000
    assert memory['comparison']['control_min_ns']==11_000 and memory['comparison']['mean_ns']==15_000
    assert memory['comparison']['scope']=='layout_to_draw'
    assert memory['comparison']['observation_only'] and 'attributed' not in memory
    assert memory['targeted_resource_refs']==['tm','b1m','b2m']
    assert memory['baseline_frame'] is None and not memory['baseline_count_known']
    pair['focal'].pop('frame_basis')
    local = operation_resources._compare_local_resources([pair], samples, lambda: None)
    assert [row['scope'] for row in local]==['layout_to_draw']
    for receipt in samples.values():
        receipt['layer']='host_or_guest_unresolved'
    local = operation_resources._compare_local_resources([pair], samples, lambda: None)
    assert {difference['family'] for row in local for difference in row['differences']}=={'storage_io'}
    samples['b2']['scheduler_coverage']='partial'
    samples['b2m']['scheduler_coverage']='partial'
    assert operation_resources._compare_local_resources([pair], samples, lambda: None)==[]
    for view in [pair['focal'], *pair['candidates']]:
        view['intervals']=[]
        view['frame_basis']='verified_in_frame'
    for sample_receipt in samples.values():
        sample_receipt.update(layer='native', scheduler_coverage='complete')
    local = operation_resources._compare_local_resources([pair], samples, lambda: None)
    irq = next(f for f in operation_resources.targeted_findings(dict(local_comparisons=local), set())
               if '重叠' in f['title'])
    assert irq['delta_ns']==10_000 and irq['comparison']['scope']=='frame'


def test_runnable_milestone_does_not_fall_back_to_apparent_full_frame_increase():
    def sample(wait):
        return dict(scheduler_coverage='complete', platform='aosp', layer='native', evidence=dict(
            scheduler={'runnable_ns':wait}, runnable_detail=dict(short_count=1, short_ns=wait, episodes=[])))

    def frame(query, scope_query):
        return dict(frame={'query_id':query}, frame_basis='verified_in_frame', intervals=[
            dict(relation='aligned_frame_milestone', query_id=scope_query,
                 evidence_refs={'name':'layout_to_draw'})])

    pair = dict(side='target', observation_id='target', focal=frame('t','tm'), candidates=[frame('b','bm')])
    samples = dict(t=sample(100), b=sample(50), tm=sample(30), bm=sample(30))
    full, aligned = operation_resources._compare_runnable([pair], samples, lambda: None)
    assert full['short']['delta_ns']==50 and not full['comparable']
    assert aligned['short']['delta_ns']==0 and aligned['comparable']
    assert aligned['scope']=='layout_to_draw' and aligned['query_ids']==['tm','bm']
    samples['bm']['scheduler_coverage']='partial'
    full, = operation_resources._compare_runnable([pair], samples, lambda: None)
    assert not full['comparable']


def test_model_followup_is_bounded_to_the_anchor_frames_stage(tmp_path,monkeypatch):
    trace = tmp_path/'source.ftrace'
    trace.touch()
    source = dict(source_id='s',format='text_ftrace',path=str(trace))
    scans = SummaryFrameScans([source],{},admitted_ranges={'s':[(1_000_000,8_000_000),(12_000_000,20_000_000)]})
    requests = []
    def execute(request, **kwargs):
        requests.append((request['start_ns'],request['end_ns']))
        return {'frames':[]}
    monkeypatch.setattr(native_unit,'execute',execute)
    frame = dict(source_id='s',thread_id=12,start_ns=13_000_000,end_ns=14_000_000,
                 scope=dict(operation_start_us=0,operation_end_us=30_000))
    scans.scan(frame,lambda: None,offset_ms=1,duration_ms=25)
    assert requests == [(13_000_000,20_000_000)]
    frame.update(start_ns=9_000_000,end_ns=15_000_000)
    assert scans.scan(frame,lambda: None)['status'] == 'unavailable'
    assert len(requests) == 1


def test_langchain_reads_saved_stage_without_new_native_query(tmp_path,monkeypatch):
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration,ChatResult
    import langchain_openai
    from perfsage.vnext import summary_agent
    from test_summary_investigation import facts, answer

    rows,packet=facts(tmp_path)
    field=dict(status='observed',metrics=[dict(metric='busy_ns',value=1200)])
    interval=dict(start_ns=100,end_ns=200,first_source_line=12,last_source_line=14)
    packet['analysis_task']='operation_degradation_comparison'
    packet['operation'].update(has_baseline=True,baseline_count=0)
    packet['operation_resources']=dict(sources={'s':dict(layer='native')}, stages=[
        dict(execution_id='x',index=0,windows={'s':[100,2000]},attribution='frame_evidence_available',
             coverage={'target':dict(source_id='s')}, frames={'target':[
                 dict(observation_id='f0',thread_id=2,start_ns=100,end_ns=200,
                      families={'system_cpu':[interval]},totals={'system_cpu':[]})]},
             families={'system_cpu':dict(target=field,baseline=None,shared_metrics=[])})])
    valid=answer(rows)
    messages=[AIMessage(content='',tool_calls=[dict(name='read_operation_resource_stage',
                  args=dict(stage=0,dimension='system_cpu'),id='resource')]),
              AIMessage(content='',tool_calls=[dict(name='read_operation_resource_stage',
                  args=dict(stage=0,dimension='system_cpu',observation_id='f0'),id='resource-frame')]),
              AIMessage(content='',tool_calls=[dict(name='query_facts',args={},id='q')]),
              AIMessage(content='',tool_calls=[dict(name='read_evidence',args={'observation_id':ref},id=ref)
                                               for ref in ('f0','f1')]),
              AIMessage(content=json.dumps(valid)),AIMessage(content=json.dumps(valid))]
    requests=[]
    class Model(BaseChatModel):
        @property
        def _llm_type(self):return 'fixture'
        def bind_tools(self,tools,**kwargs):return self
        def _generate(self,*args,**kwargs):
            requests.append(args[0][-1].content)
            return ChatResult(generations=[ChatGeneration(message=messages.pop(0))])
    def unexpected(*args, **kwargs):
        pytest.fail('reading a saved stage cannot invoke native Trace queries')
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:Model())
    monkeypatch.setattr(native_unit,'execute',unexpected)
    settings=dict(endpoints=[dict(id='fixture',url='https://model.invalid/v1/chat/completions',
                                  model='fixture',api_key='fixture')])
    result=summary_agent.invoke_summary(settings,tmp_path,packet,None,lambda:False,task_name='resource-tool')
    assert result['answer']==valid
    resource=json.loads(requests[1])
    assert resource['target']['metrics']==field['metrics']
    assert resource['baseline'] is None and resource['attribution']=='frame_evidence_available'
    assert resource['frame_ids']['target']==['f0']
    frame=json.loads(requests[2])
    assert frame['source_id']=='s' and frame['intervals']==[interval]
def test_single_version_whole_windows_do_not_require_top_frames():
    from perfsage.vnext.single_version_resources import operation_windows

    key = ('App', 'Case', 'Open')
    target = dict(source_id='target', side='target', test_case_execution_id='exec')
    scope = dict(source_id='target', side='target', application_name='App',
                 test_case_name='Case', operation_name='Open', time_domain='trace',
                 test_case_execution_id='exec', start_us=12, end_us=30)
    packets = {key: {}}
    windows = operation_windows(
        dict(sources=[target], local_scopes=[scope, scope, dict(scope, time_domain='wall')]), packets, {})
    window, = windows['App']['target']
    assert (window['start_ns'], window['end_ns'], window['frames']) == (12_000, 30_000, [])
    assert packets[key]['operation_resources'] == [
        dict(source_id='target', execution='exec', window=window)]


def test_single_version_whole_io_lead_uses_window_rates_and_same_operation_peers(monkeypatch):
    from perfsage.vnext import single_version_resources as resources

    key = ('App', 'Case', 'Open')
    def record(index, io, duration):
        return dict(execution=str(index), application_pid=7, window=dict(start_ns=0, end_ns=duration),
                    families={'storage_io': {'metrics': [
                        dict(metric='app_io_wait_ns', object='main', value=io)]}})
    rows = [record(i, io, duration) for i, (io, duration) in enumerate(
        [(10, 100), (20, 200), (10, 100), (10, 100), (50, 100)])]
    calls = []
    def follow(inputs, app, receipt, saved_frames, check):
        calls.append(receipt['execution'])
        return {'status': 'measured'}
    monkeypatch.setattr(resources, '_follow_io', follow)
    packet = {'operation_resources': rows}
    resources.investigate_resources(None, {key: packet}, {}, lambda: None)
    lead, = packet['operation_resource_leads']
    assert calls == ['4'] and lead['duration_ns'] == 50 and lead['peers'] == 4


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_clipped_operation_uses_only_contained_stage_and_verified_cpu(tmp_path,platform):
    from test_native_small_lock_wait import wait_trace
    from perfsage.vnext.resource_review import operation_review
    trace=wait_trace(tmp_path,'text_ftrace',8)
    lines=trace.read_text(encoding='utf8').splitlines(keepends=True)
    trace.write_text(''.join(line for line in lines if 'sched_wakeup:' not in line),encoding='utf8')
    app='com.example.app'
    sides={'t':'target','b':'baseline'}
    src={sid:dict(source_id=sid,side=side,path=str(trace),format='text_ftrace',platform=platform)
         for sid,side in sides.items()}
    @contextmanager
    def borrow(ids,check):
        yield src
    inputs=SimpleNamespace(configuration=dict(_config(),frame_platform=platform),sources=src,borrow=borrow)
    bounds={'t':[1_000_000_000,1_100_000_000],'b':[1_000_000_000,1_020_000_000]}
    stage=dict(index=0,layer=platform,application=app,windows=bounds,execution_id='e')
    owner=dict(layer=platform,status='confirmed',application=app,main_thread=dict(thread_id=100))
    behavior=dict(application_scope=dict(status='confirmed',target=owner,baseline=owner),
                  captures=[dict(platform=platform,side=side,source_id=sid) for sid,side in sides.items()])
    execution=dict(execution_id='e',event_scope_complete=False,status='comparable',behavior=behavior,
                   observed_windows=dict(bounds),stages=[stage])
    def query():
        return operation_resources.collect(inputs,None,dict(stages=[stage],executions=[execution]),
                                            lambda:None,include_frame_evidence=False,application=app)['stages'][0]
    result=query()
    cpu=result['families']['application_cpu']
    assert cpu['target']['main_scheduler_coverage']=='incomplete'
    assert cpu['target']['main_running_coverage']=='complete'
    main=[m for m in cpu['shared_metrics'] if m['object']=='main']
    assert [(m['metric'],m['delta']) for m in main]==[('running_ns',10_000_000)]
    review=operation_review([result],single=False)
    assert review['highlight']['delta']==10_000_000 and review['status']=='partial'
    if platform=='guest':
        assert review['covered']=={'application_cpu':1}
        execution['observed_windows']['b']=[1_000_000_000,1_019_999_999]
        assert not query()['families']['application_cpu']['shared_metrics']
        execution['observed_windows']=bounds
        owner['main_thread']['thread_id']=999
        assert not query()['families']['application_cpu']['shared_metrics']
