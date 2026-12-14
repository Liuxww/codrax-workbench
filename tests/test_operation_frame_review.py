from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext import operation_frame_review as review
from perfsage.vnext.operation_frame_work import build_frame_work_comparison
from perfsage.vnext.summary_sources import SummarySourceInputs


def test_stage_with_application_threads_reads_normal_baseline_catalogue(monkeypatch):
    stage = dict(execution_id='A', index=0, windows={'target': (10, 30), 'baseline': (40, 60)})
    sources = {side: dict(source_id=side, side=side) for side in stage['windows']}
    baseline_frame = dict(frame_id=9, start_ns=42, end_ns=45, state=0)
    scans = []

    def execute(request, **_):
        if request['schema'] == 'native-summary-frame-scan-request/1':
            sid = request['source']['source_id']
            scans.append((sid, request['operation_match_thread']))
            return dict(frames=[baseline_frame] if sid == 'baseline' else [])
        assert request['operation_match_pairs'][0]['baseline']['frames'] == [baseline_frame]
        return dict(rows=[])

    monkeypatch.setattr(native_unit, 'execute', execute)
    plan = SimpleNamespace(rows={}, admitted_stages=[stage], sources=sources, source_inputs=None,
                           operation_configuration={}, application_review_threads={'target': 4},
                           stage_application_review_threads={('A', 0, 'baseline'): 5})

    profile, = review._stage_profiles(plan, lambda: None)

    assert profile[1]['baseline'][1]['frames'] == [baseline_frame]
    assert sorted(scans) == [('baseline', 5), ('target', 4)]


@pytest.mark.parametrize(('platform','binary'), [
    ('aosp', False), ('guest', False), ('harmony', False), ('harmony', True),
])
def test_profile_loader_keeps_disjoint_stage_ranges_and_rechecks_missing_required_frame(tmp_path,capfd,platform,binary):
    from test_native_parallel_1_sources_scopes import _config
    from test_sys_native_facts import capture

    base=1_000_000_000
    ms=1_000_000
    fmt='openharmony_sys' if binary else 'text_ftrace'
    marker=('H:ReceiveVsync name:WM_app dataCount: 24bytes now:{id} vsyncId:{id}, fd:17'
            if platform=='harmony' else 'Choreographer#doFrame {id}')
    rows=[]
    for frame,at,end in ((1,10,15),(2,20,25),(8,350,355),(3,680,686),(4,690,695)):
        rows.extend((stamp*ms,'print',100,dict(buf=body)) for stamp,body in
            ((at,'B|100|'+marker.format(id=frame)),(at+1,'B|100|layout'),(at+2,'E'),(end,'E')))
    if binary:
        path=capture(tmp_path/'trace.sys',rows,names={100:'com.example.app'},processes={100:100})
    else:
        path=tmp_path/'trace.ftrace'
        path.write_text(''.join(f"com.example.app-100 (100) [000] .... 1.{stamp:09d}: print: {row['buf']}\n"
                                for stamp,_,_,row in rows),encoding='utf8')
    source=dict(source_id='trace',side='target',path=str(path),format=fmt,status='observed',platform=platform)
    config=dict(_config(),frame_platform=platform)
    inputs=SummarySourceInputs(tmp_path,dict(sources=[source],config=config))
    request=dict(schema='native-summary-frame-scan-request/1',source=source,configuration=config,thread_id=0,
        operation_match_thread=100,start_ns=base,end_ns=base+720*ms,
        operation_match_ranges=[[base,base+50*ms],[base+660*ms,base+720*ms]],
        operation_match_required_frames=[dict(frame_id=1,start_ns=base+10*ms,end_ns=base+15*ms)])
    with inputs.cached():
        bounded=inputs.execute(dict(request,operation_scoped_facts=True),cancelled=lambda:False)
        assert [row['frame_id'] for row in bounded['frames']]==[1,2,3,4]
        retry=dict(request,operation_scoped_facts=True,operation_match_required_frames=[
            dict(frame_id=997,start_ns=base+10*ms,end_ns=base+15*ms)])
        full_recheck=inputs.execute(retry,cancelled=lambda:False)
        full=inputs.execute(request,cancelled=lambda:False)
    err=capfd.readouterr().err
    assert 'requested_ranges=2 decode_ranges=2' in err
    assert 'status=full_retry reason=required_profile_uncovered' in err
    assert bounded==full_recheck==full
    with inputs.cached():
        inputs.execute(dict(request,operation_match_thread=0,operation_behavior_only=True,
            operation_match_ranges=None,operation_match_required_frames=None,operation_scoped_facts=True),
            cancelled=lambda:False)
        catalogue=inputs.execute(dict(request,operation_match_catalogue_first=True,operation_scoped_facts=True),
                                 cancelled=lambda:False)
    err=capfd.readouterr().err
    assert catalogue==full
    assert 'provider=shared_catalogue requested_ranges=2' in err
    assert 'status=hit source=trace storage=memory' in err
    assert 'decode_ranges=' not in err


@pytest.mark.parametrize('request_fields', [dict(operation_match_thread=2),
    dict(operation_resource_windows=[dict(id='dependency', evidence_only=1)])])
def test_summary_reuses_exact_profile_and_resource_receipts(monkeypatch,tmp_path,request_fields):
    calls=[]
    def execute(request,*,cancelled):
        calls.append(request['end_ns'])
        return {'frames':[{'frame_id':123}]}

    @contextmanager
    def cache(directory):
        yield execute

    monkeypatch.delenv('PERFSAGE_SUMMARY_FACT_REUSE',raising=False)
    monkeypatch.setattr(native_unit,'summary_fact_cache',cache)
    inputs=SummarySourceInputs(tmp_path,{'sources':[],'config':{}})
    request=dict(source={'source_id':'source'},start_ns=10,end_ns=20,**request_fields)
    with inputs.cached():
        first=inputs.execute(request,cancelled=lambda:False)
        first['frames'].clear()
        assert inputs.execute(request,cancelled=lambda:False)=={'frames':[{'frame_id':123}]}
        with pytest.raises(native_unit.NativeUnitCancelled):
            inputs.execute(request,cancelled=lambda:True)
        inputs.execute(dict(request,end_ns=21),cancelled=lambda:False)
    with inputs.cached():
        inputs.execute(request,cancelled=lambda:False)
    assert calls==[20,21,20]


def test_candidate_review_keeps_only_verified_candidates(monkeypatch, tmp_path):
    def frame(number):
        return dict(frame_id=number, start_ns=number, end_ns=number+1, points=[], updates=[])

    def candidate(number, *, unique=False, group=True, default=False, counters=(), residual=1):
        return dict(frame=frame(number), unique=unique, group=group, default_group=default,
                    counter_evidence=list(counters), local='outside_progress_window' not in counters,
                    neighbor=group, residual_ms=residual)

    matches = [
        dict(side='target', segment=2, frame=frame(12), candidates=[
            candidate(24, unique=True, group=False)]),
        dict(side='target', segment=2, frame=frame(13), candidates=[
            candidate(25), candidate(26, group=False, counters=['outside_progress_window'], residual=120),
            candidate(27, residual=2)]),
        dict(side='target', segment=2, frame=frame(14), candidates=[
            candidate(25)]),
        dict(side='target', segment=2, frame=frame(15), candidates=[
            candidate(21, unique=True, group=False)]),
        dict(side='target', segment=2, frame=frame(16), candidates=[
            candidate(28, default=True), candidate(29, default=True), candidate(30)]),
        dict(side='target', segment=2, frame=frame(17), candidates=[
            candidate(28, default=True),
            candidate(29, group=False, default=True, counters=['different_submission_order'])]),
        dict(side='target', segment=2, frame=frame(18), candidates=[
            candidate(28, default=True), candidate(29, default=True, residual=3), candidate(30)]),
        dict(side='target', segment=2, frame=frame(19), candidates=[], stage_candidates=[
            dict(frame=frame(31),behavior_differences=['different_animation_driver'])]),
    ]
    captures = {side: (sid, dict(frames=[frame(21)] if side=='baseline' else []))
                for side, sid in [('target','a'),('baseline','b')]}
    monkeypatch.setattr(review, '_stage_profiles',
        lambda *args: [(dict(execution_id='1.1.1.1'), captures, matches, {'a':1,'b':2})])
    monkeypatch.setattr(review, '_model_rows', lambda *args: [
        dict(frame='r1', verdict='unique', candidates=['c1'], reason='同序窗口更新'),
        dict(frame='r2', verdict='group', candidates=['c1','c2','c3'], reason='连续绘制'),
        dict(frame='r3', verdict='unique', candidates=['c1'], reason='耗时接近'),
        dict(frame='r4', verdict='reference', candidates=['c1'], reason='把旧参考当成另外一个候选'),
        dict(frame='r5', verdict='reference', candidates=[], reason='未记录 measure',
             counter_evidence=[dict(ref='c1', kind='different_submission_order')]),
        dict(frame='r6', verdict='reference', candidates=[], reason='提交顺序相反',
             counter_evidence=[dict(ref='c2', kind='different_submission_order')]),
        dict(frame='r7', verdict='group', candidates=['c3'], reason='新增具有邻帧证据的候选')])
    rows = {}
    for number in (12,13,14,15,16,17,18,19,21,24):
        rows[str(number)] = dict(source_id='a' if number<20 else 'b', start_ns=number, end_ns=number+1, vsync_id=number,
                                 thread_id=1 if number<20 else 2, metric_kind='jank' if number<20 else 'frame')
    preanalysis = [dict(frame_id=21, rank=1), dict(frame_id=24, rank=2)]
    rows['12']['preanalysis_candidates'] = preanalysis
    rows['other-thread'] = dict(rows['12'], side='target', thread_id=3)
    plan = SimpleNamespace(rows=rows, candidates={'12':'21','15':'21'}, reviews={}, directory=tmp_path,
                           sources={'a':{'test_case_execution_id':'1.1.1.1'}},
                           input_sha256='frozen', frame=lambda key: rows[key])
    results = review.review_operation_frames(plan, {}, lambda: None)
    assert plan.reviews['12']['candidate_observation_id'] == '24'
    assert results[0]['focal_thread_id']==1 and results[0]['focal_start_ns']==12 and results[0]['focal_end_ns']==13
    assert results[-1]['observation_id']=='other-thread' and results[-1]['decision']=='unreviewed'
    assert results[0]['preanalysis_candidates'] == results[-1]['preanalysis_candidates'] == preanalysis
    assert plan.candidates == {'12':'21','15':'21'}
    assert results[1]['decision'] == 'comparable_group'
    assert [f['frame_id'] for f in results[1]['admitted']] == [25,27]
    assert [f['frame_id'] for f in results[1]['rejected']] == [26]
    assert results[2]['decision'] == 'reference_only'
    assert plan.reviews['14']['candidate_observation_id'] == ''
    assert results[3]['decision'] == 'retain'
    assert plan.reviews['15']['candidate_observation_id'] == '21'
    assert results[4]['decision'] == 'comparable_group'
    assert [f['frame_id'] for f in results[4]['admitted']] == [28,29]
    assert not results[4]['counter_evidence'][0]['verified']
    assert results[5]['decision'] == 'single_control'
    assert [f['frame_id'] for f in results[5]['admitted']] == [28]
    assert results[5]['counter_evidence'][0]['verified']
    assert [f['frame_id'] for f in results[6]['admitted']] == [28,29,30]
    assert results[7]['decision'] == 'single_control'
    assert results[7]['matching_scope'] == 'same_operation_stage'
    assert '不同的动画驱动' in results[7]['verification_reason']
    assert not plan.reviews['19']['candidate_observation_id']
    assert len(plan.reviews['19']['candidate_observation_ids'])==1


def test_native_shared_points_require_same_window_and_unique_closed_ordered_points():
    def profile(number,start,*,state=0,window='Splash',driver='first',reverse=False,closed=True):
        draw = dict(name=f'draw-VRI[{window}]',start_ns=start+2_000_000)
        surface = dict(name=f'DrawFrames setSurfaceName {window}',
                       start_ns=start+(1 if reverse else 3)*1_000_000)
        draw_span = dict(draw,end_ns=start+5_000_000,start_line=10,end_line=12)
        work = {'draw':draw_span} if closed else {}
        return dict(frame_id=number,start_ns=start,end_ns=start+10_000_000,frame_platform=1,
            state=state,role=True,draw=[window],surface=[window],chain=['traversal','postAndWait'],
            drivers=[driver],updates=[],ipc=[],points=[draw,surface],closed_work_points=work,
            shared_chain_unambiguous=True)

    target = [profile(1,16_000_000,state=1),profile(2,32_000_000)]
    baseline = [profile(10,16_000_000,driver='different'),profile(20,32_000_000,window='Other'),
                profile(30,48_000_000,reverse=True),profile(40,64_000_000,closed=False)]
    baseline[0]['closed_work_points']['draw']['end_ns'] -= 1_000_000
    receipt = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        operation_match_pairs=[dict(target=dict(start_ns=0,end_ns=80_000_000,frames=target),
                                    baseline=dict(start_ns=0,end_ns=80_000_000,frames=baseline))]))
    options = {option['frame']['frame_id']:option for option in receipt['rows'][0]['candidates']}
    assert options[10]['counter_evidence']==['different_animation_driver']
    assert not options[10]['unique'] and not options[10]['group']
    controls = receipt['rows'][0]['stage_candidates']
    assert controls[0]['frame']['frame_id']==10
    assert controls[0]['behavior_differences']==['different_animation_driver']
    point, = options[10]['shared_points']
    assert point['point']=='draw-VRI[Splash]'
    assert (point['focal_ns'],point['control_ns'],point['delta_ns'])==(3_000_000,2_000_000,1_000_000)
    assert point['focal']['start_line']==10 and point['control']['end_line']==12
    assert all('shared_points' not in options[number] for number in (20,30,40))


@pytest.mark.parametrize('platform', (1,2))
def test_same_stage_controls_allow_different_window_sequences(platform):
    def frame(number, start, *, state=0, updates=()):
        return dict(frame_id=number,start_ns=start,end_ns=start+10_000_000,frame_platform=platform,
                    state=state,role=True,draw=['Splash'],surface=['Splash'],chain=['draw'],
                    drivers=['animation'],updates=list(updates),ipc=[],points=[])

    target = [frame(1,16_000_000,updates=('first',)),
              frame(2,32_000_000,state=1,updates=('second',))]
    baseline = [frame(10,16_000_000,updates=('first',)), frame(11,32_000_000),
                frame(12,48_000_000,state=-1)]
    pair = dict(target=dict(start_ns=0,end_ns=80_000_000,frames=target),
                baseline=dict(start_ns=0,end_ns=80_000_000,frames=baseline))
    request = dict(schema='native-operation-evidence-comparison-request/1',operation_match_pairs=[pair])
    result = native_unit.execute(request)
    row, = result['rows']
    assert not row['window_sequence_aligned']
    assert [item['frame']['frame_id'] for item in row['stage_candidates']]==[11,10]
    assert all(item['behavior_differences']==['different_window_update'] for item in row['stage_candidates'])
    target[1]['thread_id'] = 22
    baseline[0]['thread_id'] = 33
    baseline[1]['thread_id'] = 33
    pair['target_preanalysis'] = [dict(target[1],candidates=[dict(baseline[0],rank=1)])]
    saved, = native_unit.execute(request)['rows']
    assert [item['frame']['frame_id'] for item in saved['stage_candidates']]==[10,11]
    pair['target_preanalysis'][0]['candidates'].append(dict(baseline[1],original_selection=True))
    augmented, = native_unit.execute(request)['rows']
    assert augmented['stage_candidates']==saved['stage_candidates']
    independent, = [item for item in augmented['candidates'] if item.get('original_selection')]
    assert independent['frame']['frame_id']==11 and 'preanalysis_rank' not in independent


def test_reference_only_shared_points_pass_to_work_without_frame_admission(monkeypatch,tmp_path):
    focal = dict(frame_id=1,start_ns=10,end_ns=20,updates=[],points=[],role=True)
    control = dict(frame_id=2,start_ns=31,end_ns=42,updates=[],points=[],role=True)
    point = dict(point='traversal',focal=dict(start_ns=11,end_ns=20),control=dict(start_ns=32,end_ns=38),
                 focal_ns=9,control_ns=6,delta_ns=3)
    candidate = dict(frame=control,unique=False,group=False,default_group=False,
                     local=True,neighbor=False,counter_evidence=[],residual_ms=0,shared_points=[point])
    stage = dict(execution_id='e',index=1,windows={'a':(0,25),'b':(30,50)})
    matches = [dict(side='target',segment=0,frame=focal,candidates=[candidate])]
    captures = {'target':('a',dict(frames=[focal])), 'baseline':('b',dict(frames=[control]))}
    monkeypatch.setattr(review,'_stage_profiles',lambda *_:[(stage,captures,matches,{'a':4,'b':5})])
    def unexpected(*args,**kwargs):
        raise AssertionError('reference point observations must not trigger frame measurement')
    monkeypatch.setattr(native_unit,'execute',unexpected)
    rows = {'t':dict(source_id='a',thread_id=4,start_ns=10,end_ns=20,vsync_id=1,metric_kind='jank')}
    sources = {'a':dict(side='target',test_case_execution_id='e'),'b':dict(side='baseline',test_case_execution_id='e')}
    plan = SimpleNamespace(rows=rows,sources=sources,candidates={},reviews={},directory=tmp_path,
                           input_sha256='frozen',frame=lambda i:rows[i],admitted_stages=[stage])
    reviewed, = review.review_operation_frames(plan,None,lambda:None)
    assert reviewed['decision']=='reference_only' and reviewed['admitted']==[]
    assert plan.reviews['t']['candidate_observation_ids']==[]
    assert plan.rows.keys()=={'t'}
    work = build_frame_work_comparison(plan,lambda:None,frame_reviews=[reviewed])
    measured, = work['rows']
    assert measured['status']=='shared_points_only' and measured['candidates']==[]
    assert measured['gaps']==['whole_frame_identity_unverified'] and work['focus_windows']==[]
    assert measured['point_comparisons'][0]['points']==[point]
    assert review.verified_candidate_signature([reviewed]) != review.verified_candidate_signature(
        [dict(reviewed,point_comparisons=[])])



@pytest.mark.parametrize('window_misaligned', [False, True])
def test_saved_preanalysis_candidates_drive_the_native_review(monkeypatch, tmp_path, window_misaligned):
    ms = 1_000_000

    def profile(frame_id, start, thread, state=0):
        return dict(frame_id=frame_id, start_ns=start*ms, end_ns=(start+5)*ms,
                    thread_id=thread, state=state, role=True, draw=['Splash'],
                    surface=['Splash'], chain=['traversal'], drivers=[], updates=[], ipc=[], points=[])

    focal = profile(1, 16, 4, 1)
    near = profile(11, 16, 5)
    good = profile(12, 32, 5)
    far = profile(19, 160, 5)
    target = [profile(0, 0, 4), focal, profile(2, 32, 4), profile(3, 48, 4)]
    later_update = dict(profile(13, 48, 5), updates=['Splash#1'] if window_misaligned else [])
    outside = profile(21, 230, 5)
    baseline = [near, good, later_update, profile(18, 130, 5), far, profile(20, 180, 5), outside]
    read_native = native_unit.execute

    def scan(request, **kwargs):
        if 'operation_match_thread' in request:
            frames = target if request['source']['side']=='target' else baseline
            return dict(frames=frames, trace_integrity={'status':'complete'})
        return read_native(request, **kwargs)

    monkeypatch.setattr(native_unit, 'execute', scan)
    candidates = [dict(frame, rank=i, source_id=source, execution_id='e')
                  for i,(frame,source) in enumerate(((far,'b'),(good,'b'),(near,'another-capture'),(outside,'b')),1)]
    rows = {'t':dict(focal, source_id='a', side='target', vsync_id=1,
                     metric_kind='jank', preanalysis_candidates=candidates)}
    stage = dict(execution_id='e', index=0, windows={'a':(0,220*ms),'b':(0,220*ms)})
    sources = {'a':dict(side='target',test_case_execution_id='e'),
               'b':dict(side='baseline',test_case_execution_id='e')}
    plan = SimpleNamespace(rows=rows, sources=sources, candidates={}, reviews={}, directory=tmp_path,
                           input_sha256='facts', frame=lambda i:rows[i], admitted_stages=[stage],
                           application_review_threads={'a':4,'b':5}, source_inputs=None,
                           operation_configuration={})
    plan.operation=dict(atom_scene_operation='首页-未知-启动应用-首页-5、点击头像，进入个人页')
    result, = review.review_operation_frames(plan, None, lambda:None)
    assert result['preanalysis_review']=='verified_against_stage'
    assert result['decision']=='comparable_group'
    assert [(r['frame_id'], r['preanalysis_rank']) for r in result['admitted']]==[(19,1),(12,2)]
    assert [(r['frame_id'], r['rank']) for r in result['rejected']]==[(11,3),(21,4)]
    assert [r['residual_ms'] for r in result['preanalysis_progress']]==(
        [None, None] if window_misaligned else [144.0, 16.0])
    assert plan.reviews['t']['candidate_observation_ids']

    def propose(settings, batch, check):
        item, = batch
        assert item['neighborhood']['before_ms']==16
        assert item['neighborhood']['after_ms']==16
        assert 'previous' not in item
        closest, farther = item['verified_group']
        assert item['operation_description']=='点击头像，进入个人页'
        assert item['candidates'][0]['neighborhood']['before_ms']==16
        assert item['candidates'][1]['neighborhood']['before_ms']==30
        assert 'preanalysis_rank' not in str(item)
        ref, contrast = (closest,farther) if settings['grounded'] else (farther,closest)
        return [dict(frame=item['frame'],
                     preference=dict(ref=ref, compared_to=contrast, evidence='before_after_gaps'))]

    monkeypatch.setattr(review,'_model_rows',propose)
    selected, = review.review_operation_frames(plan, {'grounded':True}, lambda:None)
    assert selected['preferred_candidate']['frame_id']==12
    assert [frame['frame_id'] for frame in selected['admitted']]==[12,19]
    assert review.verified_candidate_signature([result])==review.verified_candidate_signature([selected])

    from perfsage.vnext.summary_frame_review import review_index
    evidence = dict(frame_review_snapshot=dict(rows=[selected]),
        comparison_ledger=dict(frame_cpu=[dict(identity='t', basis='comparable_group',
                                               candidates=[19,12],baseline_states=[1,0])]))
    matches = review_index(dict(operation_comparison=dict(rows=[dict(operation_evidence=evidence)])))
    projected = matches['t',None,None,None]['operation_match']
    assert projected['preferred_candidate']['frame_id']==12
    assert [(r['frame_id'],r['status']) for r in projected['candidates']]==[(12,'normal'),(19,'jank')]

    rejected, = review.review_operation_frames(plan, {'grounded':False}, lambda:None)
    assert 'preferred_candidate' not in rejected
    assert [frame['frame_id'] for frame in rejected['admitted']]==[19,12]

    # The independently selected frame can be outside the saved ranking. It must
    # pass the same native tests, without getting an invented rank or preference.
    from perfsage.vnext.workbench_frame_handoff import saved_frame_references
    rows['t']['preanalysis_candidates'] = candidates[1:]
    rows['old'] = dict(far, source_id='b', side='baseline', vsync_id=19, frame_status='normal',
                       start_ns=150*ms, scope=dict(do_frame_start_ns=160*ms, do_frame_end_ns=165*ms))
    plan.candidates['t'] = 'old'
    plan.saved_operation_references = {'t':saved_frame_references(rows['t'], rows['old'], sources)}
    restored, = review.review_operation_frames(plan, None, lambda:None)
    assert restored['preanalysis_candidates'] == candidates[1:]
    assert [r['frame_id'] for r in restored['admitted']] == [12,19]
    assert restored['admitted'][1]['original_selection']
    assert 'preanalysis_rank' not in restored['admitted'][1]
    assert restored['decision'] == 'comparable_group'
    assert restored['preanalysis_progress'][-1]['original_selection']
    evidence['frame_review_snapshot']['rows'] = [restored]
    match = review_index(dict(operation_comparison=dict(rows=[dict(operation_evidence=evidence)])))
    assert match['t',None,None,None]['operation_match']['original_selection']['frame_id']==19
    rows['t']['comparison'] = dict(reference_scope='cross_execution')
    excluded, = review.review_operation_frames(plan, None, lambda:None)
    assert [r['frame_id'] for r in excluded['admitted']] == [12]


@pytest.mark.parametrize('platform', ['aosp','guest','harmony'])
def test_original_and_ranked_frame_share_one_draw_identity(platform):
    from perfsage.vnext.workbench_frame_handoff import saved_frame_references
    scope = dict(platform=platform)
    if platform=='harmony':
        scope.update(receive_vsync_start_ns=20, receive_vsync_end_ns=30)
    else:
        scope.update(do_frame_start_ns=20, do_frame_end_ns=30)
    original = dict(source_id='b', thread_id=2, start_ns=10, end_ns=30, vsync_id=8,
                    scope=scope, frame_status='normal')
    ranked = dict(source_id='b', thread_id=2, start_ns=20, end_ns=30, frame_id=8,
                  execution_id='e', rank=1, state=0)
    target = dict(preanalysis_candidates=[ranked])
    sources = {'b':dict(test_case_execution_id='e')}
    assert saved_frame_references(target,original,sources)==[ranked]
    other = dict(ranked, thread_id=3)
    target['preanalysis_candidates'] = [other]
    refs = saved_frame_references(target,original,sources)
    assert refs[0]==other and refs[1]['original_selection'] and refs[1]['start_ns']==20
    assert 'rank' not in refs[1]
    assert saved_frame_references(dict(target,comparison=dict(reference_scope='cross_execution')),
                                  original,sources)==[other]
