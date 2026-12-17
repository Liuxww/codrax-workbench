import json

import pytest

from perfsage.vnext import operation_frame_review, operation_frame_work, operation_ledger, operation_resources
from perfsage.vnext.operation_execution_flow import limit_to_comparable_flow, review_execution_flow
from perfsage.vnext.summary_framewise import FramewisePlan
from perfsage.vnext.version_summary import _frame


def _plan(tmp_path, *, platform='guest', repeat=False, baseline_start=200):
    sources = [dict(source_id=sid, side=side, test_case_name='case', test_case_execution_id='e',
                    platform=platform, trace_start_ns=first*1_000,
                    trace_end_ns=(offset+(200 if repeat else 100))*1_000, data_directory=sid)
               for sid,side,first,offset in (('t','target',100,100),('b','baseline',baseline_start,200))]
    scopes = [dict(source_id=source['source_id'], side=source['side'], test_case_name='case',
                   test_case_execution_id='e', platform=platform, operation_name='op', application_name='app',
                   operation_index=index, time_domain='trace', start_us=first, end_us=first+100)
              for source,base in zip(sources,(100,200),strict=True)
              for index,first in enumerate((base,base+100) if repeat else (base,),1)]
    operation = dict(test_scene_name='case',atom_scene_operation='op',app_name='app',
                     operation_id='op',target_count=2,baseline_count=1)
    manifest = dict(sources=sources,local_scopes=scopes,config={})

    def control(token, start):
        return dict(source_id='b',side='baseline',execution_id='e',thread_id=22,frame_id=token,
                    start_ns=start*1_000,end_ns=(start+5)*1_000,rank=token,state=0)

    def saved(side, identity, start, references=()):
        checkpoint = dict(source_id='t' if side=='target' else 'b', side=side, observation_id=identity,
                          thread_id=11 if side=='target' else 22, start_ns=start*1_000,
                          end_ns=(start+10)*1_000,metric_kind='jank',count=1,
                          scope=dict(application='app',test_case_name='case',test_case_execution_id='e',
                                     operation_name='op',platform=platform),
                          frame_card=dict(target=dict(vsync_id=start),preanalysis_candidates=list(references)))
        return _frame(checkpoint)

    if repeat:
        records = [saved('target','first',130,[control(1,240),control(2,340)]),
                   saved('target','second',230,[control(2,340),control(1,240)])]
    else:
        records = [saved('target','early',110 if baseline_start>200 else 130),
                   saved('target','middle',150,[control(1,245),control(2,255)])]
    records.append(saved('baseline','baseline-jank',280))
    facts_file = tmp_path/'frames.jsonl'
    facts_file.write_text(''.join(json.dumps(row)+'\n' for row in records),encoding='utf8')
    plan = FramewisePlan(tmp_path,manifest,operation,facts_file,[])
    plan.use_native_matching(persist=False)
    plan.operation_configuration = manifest['config']
    return plan


def _alignment(segments):
    def align(target, baseline, windows, *, operation_boundaries):
        return dict(schema='native-operation-behavior-comparison/1',
            captures=[dict(source_id=target,side='target',events=['A','B','C'],trace_integrity={}),
                      dict(source_id=baseline,side='baseline',events=['A','C'],trace_integrity={})],
            segments=[dict(target=a,baseline=b) for a,b in segments],
            matched_events=[],application_difference=False)
    return align


def _step_four(plan, flow, monkeypatch):
    # Capture the work requests at the real native boundary. A reference may
    # read each frame, but never enter the pairwise causal comparator.
    calls = []
    monkeypatch.setattr(operation_frame_review,'_stage_profiles',lambda *_: iter(()))

    def read(source, configuration, application, start, end, directory, *, work_frames, **kwargs):
        calls.extend((source['source_id'],frame) for frame in work_frames)
        return dict(status='measured',frame_work=[dict(id=frame['id'],state=0 if frame['frame_id'] in (1,2) else 1)
                                                  for frame in work_frames])

    monkeypatch.setattr(operation_frame_work,'investigate_capture',read)
    monkeypatch.setattr(operation_frame_work.native_unit,'execute',lambda *_a,**_k:
                        pytest.fail('reference-only work reached the native frame pair comparator'))
    scoped = limit_to_comparable_flow(plan,flow,allow_reference_work=True)
    reviews = operation_frame_review.review_operation_frames(scoped,None,lambda:None)
    packet = operation_frame_work.build_frame_work_comparison(scoped,lambda:None,frame_reviews=reviews)
    return scoped, packet, calls


@pytest.mark.parametrize('platform',['harmony','aosp','guest'])
def test_saved_normal_frame_group_survives_behavior_divergence_into_steps_four_and_five(tmp_path,monkeypatch,platform):
    plan = _plan(tmp_path,platform=platform)
    flow = review_execution_flow(plan,_alignment([((100_000,120_000),(200_000,220_000)),
                                                   ((170_000,200_000),(270_000,300_000))]),
                                 high_level_behavior=True)
    strict = limit_to_comparable_flow(plan,flow)
    scoped, work, calls = _step_four(plan,flow,monkeypatch)
    rows = {row['observation_id']:row for row in work['rows']}
    assert scoped.targets==strict.targets==[]
    assert rows['middle']['reference']['level']=='saved_operation_frames'
    assert [(frame['frame_id'],frame['state']) for frame in rows['middle']['candidates']]==[(1,0),(2,0)]
    assert {frame['frame_id'] for sid,frame in calls if sid=='b'}=={1,2}
    assert rows['early']['reference']['level']=='operation_window'

    requests = {}
    def measure(inputs, app, windows, check):
        requests.update(windows)
        return ({sid:{window['id']:dict(window,families={'application_cpu':{'status':'observed'}},frames=[])
                      for window in rows} for sid,rows in windows.items()},
                {sid:dict(layer='native',platform=platform) for sid in windows})

    monkeypatch.setattr(operation_resources,'_measure_windows',measure)
    measured = operation_resources.measure_targeted(None,scoped,flow,work,lambda:None,on_demand=True)
    result = operation_resources.compare_targeted(None,scoped,work,measured,lambda:None)
    by_observation = {pair['observation_id']:pair for pair in result['pairs']}
    middle = by_observation['middle']
    assert middle['side']=='target' and middle['focal']['source_id']=='t'
    assert [(frame['source_id'],frame['frame_id'],frame['state']) for frame in middle['candidates']]==[
        ('b',1,0),('b',2,0)]
    baseline = by_observation['baseline-jank']
    assert baseline['side']=='baseline' and baseline['candidates']==[]
    assert (baseline['focal']['source_id'],baseline['focal']['frame_id'],baseline['focal']['state'])==('b',280,1)
    baseline_requests = {frame['observation_id']:frame['frame_id']
                         for window in requests['b'] for frame in window['frames']}
    assert baseline_requests == {frame['frame']['query_id']:frame['frame_id']
                                 for frame in [*middle['candidates'],baseline['focal']]}
    assert not result['local_comparisons'] and not result['resource_assessments']
    pairs, findings = operation_ledger.frame_step_evidence(scoped,work,lambda:None)
    assert pairs==findings==[]
    ledger = operation_ledger.comparison_ledger(plan.operation,scoped.rows,pairs,findings,work=work,targeted=result)
    assert ledger['comparable']=={'target':0,'baseline':1}
    assert not any(ledger['transitions'].values())
    references = {row['observation_id']:row for row in ledger['frame_references']}
    assert set(references)=={'early','middle'}
    assert len(references['middle']['resource_frame_ids'])==3
    assert set(references['early']['resource_window_ids'])=={'t','b'}
    assert all(result['reference_windows'][identity]['status']=='observed'
               for identity in references['early']['resource_window_ids'].values())


def test_reference_never_leaks_between_repeated_operation_occurrences(tmp_path,monkeypatch):
    plan = _plan(tmp_path,repeat=True)
    flow = review_execution_flow(plan,_alignment([]),high_level_behavior=True)
    assert not flow['windows']
    _, work, _ = _step_four(plan,flow,monkeypatch)
    rows = {row['observation_id']:row for row in work['rows']}
    for index,identity in enumerate(('first','second'),1):
        row = rows[identity]
        assert row['reference']['occurrence']==index
        assert [frame['frame_id'] for frame in row['candidates']]==[index]
        rejected, = row['reference']['unused_candidates']
        assert rejected['reason']=='outside_covered_operation_occurrence'


def test_missing_baseline_recording_limits_only_the_uncovered_target_frame(tmp_path,monkeypatch):
    plan = _plan(tmp_path,baseline_start=240)
    flow = review_execution_flow(plan,_alignment([]),high_level_behavior=True)
    _, work, calls = _step_four(plan,flow,monkeypatch)
    rows = {row['observation_id']:row for row in work['rows']}
    assert rows['early']['reference']['level']=='target_only'
    assert set(rows['early']['stage_windows'])=={'t'}
    assert not rows['early']['candidates']
    assert rows['middle']['reference']['level']=='saved_operation_frames'
    assert {frame['frame_id'] for sid,frame in calls if sid=='b'}=={1,2}


def test_verified_strict_pair_wins_over_saved_reference_group(tmp_path,monkeypatch):
    plan = _plan(tmp_path)
    flow = review_execution_flow(plan,_alignment([((100_000,200_000),(200_000,300_000))]),
                                 high_level_behavior=True)
    scoped = limit_to_comparable_flow(plan,flow,allow_reference_work=True)
    review = dict(observation_id='middle',frame_id=150,execution_id='e',side='target',decision='retain',
                  admitted=[dict(frame_id=280,thread_id=22,start_ns=280_000,end_ns=290_000,state=1)])
    requests = []

    def read(source, configuration, application, start, end, directory, *, work_frames, **kwargs):
        requests.extend(frame['frame_id'] for frame in work_frames)
        return dict(status='measured',frame_work=[dict(id=frame['id'],state=1)
                                                  for frame in work_frames])

    monkeypatch.setattr(operation_frame_work,'investigate_capture',read)
    monkeypatch.setattr(operation_frame_work.native_unit,'execute',lambda *_a,**_k:dict(rows=[]))
    work = operation_frame_work.build_frame_work_comparison(scoped,lambda:None,frame_reviews=[review])
    assert set(requests)=={150,280}
    assert work['rows'][0]['reference']['level']=='strict_frame'
    pairs, findings = operation_ledger.frame_step_evidence(scoped,work,lambda:None)
    assert pairs==[('middle','baseline-jank')]
    ledger = operation_ledger.comparison_ledger(plan.operation,scoped.rows,pairs,findings,work=work)
    assert len(ledger['transitions']['shared_jank'])==1


def test_step_three_keeps_off_stage_references_rejection_reasons_and_aliased_rows(tmp_path,monkeypatch):
    plan = _plan(tmp_path,repeat=True,baseline_start=245)
    peer = dict(plan.rows['baseline-jank'], observation_id='baseline-peer',
                start_ns=330_000,end_ns=335_000,frame_metrics={'vsync_id':330})
    plan.rows['baseline-peer'] = peer
    plan.rows['baseline-peer-alias'] = dict(peer,observation_id='baseline-peer-alias')

    def align(target, baseline, windows, *, operation_boundaries):
        segments = [(windows[target],windows[baseline])] if windows[target][0]==200_000 else []
        return _alignment(segments)(target,baseline,windows,operation_boundaries=operation_boundaries)

    flow = review_execution_flow(plan,align,high_level_behavior=True)
    scoped = limit_to_comparable_flow(plan,flow,allow_reference_work=True)
    stage, = scoped.admitted_stages
    candidate = plan.saved_operation_references['second'][0]
    focal = dict(frame_id=230,start_ns=230_000,end_ns=240_000,points=[],updates=[])
    review_row = dict(side='target',segment=0,frame=focal,preanalysis_review='verified_against_stage',candidates=[
        dict(frame=candidate,preanalysis_rank=2,unique=False,group=True,counter_evidence=[],
             progress_measured=False,residual_ms=0)])
    captures = {'target':('t',dict(frames=[focal])), 'baseline':('b',dict(frames=[candidate]))}
    monkeypatch.setattr(operation_frame_review,'_stage_profiles',lambda *_:[
        (stage,captures,[review_row],{'t':11,'b':22})])

    rows = operation_frame_review.review_operation_frames(scoped,None,lambda:None)
    assert [row['observation_id'] for row in rows]==['second','baseline-peer','baseline-peer-alias','first']
    indexed = {row['observation_id']:row for row in rows}
    first, second = indexed['first'], indexed['second']
    assert first['decision']=='unreviewed' and first['model_reason']=='目标帧不在已核实的共同阶段内。'
    assert [(frame['frame_id'],frame['state']) for frame in first['preanalysis_candidates']]==[(1,0),(2,0)]
    assert first['saved_operation_references']==plan.saved_operation_references['first']
    assert first['admitted']==[]
    assert first['operation_references']==[]
    assert first['operation_reference_windows']=={'t':[100_000,200_000]}
    assert first['operation_reference_review']['reason']=='baseline_recording_unavailable_at_frame'
    assert second['decision']=='single_control' and second['admitted'][0]['preanalysis_rank']==2
    assert second['rejected']==[dict(frame_id=1,rank=1,reason='共同阶段内未找到同一采集、线程、时间边界和已知判定的候选帧')]
    assert second['operation_references']==[dict(source_id='b',thread_id=22,frame_id=2,
                                                start_ns=340_000,end_ns=345_000,state=0)]
    assert second['operation_reference_windows']=={}
    assert second['saved_operation_references']==plan.saved_operation_references['second']
    assert second['operation_reference_review']['unused_candidates'][0]['reason']=='outside_covered_operation_occurrence'
    for identity in ('baseline-peer','baseline-peer-alias'):
        assert indexed[identity]['model_reason']=='缺少可核对的应用线程帧目录。'
    receipt = json.loads((tmp_path/'operation-frame-candidate-review.json').read_text(encoding='utf8'))
    assert receipt['rows']==rows
    assert receipt['input_sha256']==plan.input_sha256
