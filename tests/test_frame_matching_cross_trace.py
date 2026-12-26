"""Reuse admitted light frames across capture boundaries; no new fact queries."""
from pathlib import Path
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_result_projection import trace_result
from test_native_frame_matching_parity import _trace
from test_native_parallel_1_sources_scopes import _config, _source
from test_native_frame_matching_m02 import actual_m02_candidate, isolated_marker_history


def split_case(tmp_path, *, missing_target=True, missing_baseline=False, late=False, reverse=False, shifted_clocks=False):
    """One logical execution; target splits 2+3 events, baseline splits 4+1."""
    sources=[];scopes=[]
    delta=5.0 if late else .1
    target=[('t-prefix',[1,2]),('t-suffix',[3,4,5])]
    baseline=[('b-prefix',[1,2,3,4]),('b-suffix',[5])]
    for side,parts in (('target',target),('baseline',baseline)):
        for sid,actions in parts:
            if (side=='target' and missing_target and sid=='t-prefix' or
                    side=='baseline' and missing_baseline and sid=='b-prefix'):
                continue
            frames=[]
            for action in actions:
                start=1.+(action-1)*10
                if late and side=='baseline' and action==4:start-=1
                frames.append((action,start,.001,('ACTION_DOWN','ACTION_MOVE','ACTION_UP')))
                cost=.08 if side=='target' and action==4 else .01
                marker=('TargetOnly',) if side=='target' else ('BaselineOnly',)
                frames.append((100+action,start+delta,cost,marker))
                if late and action==4:
                    frames.append((200+action,start+2,.02,('BaselineOnly',)))
                    if side=='baseline':frames.append((300+action,start+6,.01,('BaselineOnly',)))
            shift=(100 if side=='target' else 200) if shifted_clocks and sid.endswith('suffix') else 0
            frames=[(identity,start+shift,cost,markers) for identity,start,cost,markers in frames]
            path=tmp_path/(sid+'.ftrace');_trace(path,frames)
            sources.append(_source(sid,path,side=side,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
            scopes.append(dict(source_id=sid,side=side,application_name='com.example.app',test_case_name='case',
                test_case_execution_id='A',operation_index=1,operation_name='swipe-five',
                start_us=900000+shift*1000000,end_us=60000000+shift*1000000,time_domain='trace'))
    if reverse:sources.reverse();scopes.reverse()
    config=_config('frame_duration');config['frame_platform']='aosp'
    manifest=dict(run_id='split',config=config,sources=sources,metrics=[],local_scopes=scopes,comparison_context={})
    request=_request(manifest,'split-unit','split-fingerprint',native_unit.implementation_identity())
    request['input_assets']=[dict(s,cache_directory=str(tmp_path/'facts'/s['source_id'])) for s in sources]
    return manifest,request


def execute_split(tmp_path,**options):
    manifest,request=split_case(tmp_path,**options)
    outcome=native_unit.execute(request)
    analysis=trace_result(outcome['analysis'],manifest)
    return outcome,analysis,analysis['comparison_contract']['frame_matching']


@pytest.mark.parametrize('missing_target',[False,True])
@pytest.mark.parametrize('reverse',[False,True])
def test_event_four_survives_different_capture_boundaries(tmp_path,missing_target,reverse):
    _,_,matching=execute_split(tmp_path,missing_target=missing_target,reverse=reverse)
    row,=matching['rows']
    assert row['baseline_frame_ref']['source_id']=='b-prefix'
    assert row['baseline_frame_ref']['start_ns']==31_100_000_000
    assert matching['counts']['unmatched']==0


def test_event_relative_five_second_fallback(tmp_path):
    _,_,matching=execute_split(tmp_path,late=True)
    row,=matching['rows']
    assert row['baseline_frame_ref']['start_ns']==35_000_000_000
    assert row['similarity_components'].get('event_relative_distance_us',1e99)<1000


def test_existing_operation_time_mapping_handles_capture_clock_offsets(tmp_path):
    _,_,matching=execute_split(tmp_path,shifted_clocks=True)
    row,=matching['rows']
    assert row['baseline_frame_ref']['source_id']=='b-prefix'
    assert row['baseline_frame_ref']['start_ns']==31_100_000_000
    detail=matching['matching_audit']['groups'][0]['algorithm_detail']
    assert detail['target_sequence_count']==1 and detail['baseline_sequence_count']==1
    lane,=[s for s in matching['drawing_stages'] if 'target_points' in s]
    assert (lane['target_source'],lane['baseline_source'])==('t-suffix','b-prefix')
    assert (lane['target_origin_ns'],lane['baseline_origin_ns'])==(100900000000,900000000)
    assert lane['target_points'].count(';')==6
    assert lane['baseline_points'].count(';')==10
    assert [c['origin_ns'] for c in lane['captures']['baseline']]==[900000000,200900000000]


def test_missing_baseline_segment_cannot_borrow_the_next_swipe(tmp_path):
    _,_,matching=execute_split(tmp_path,missing_baseline=True)
    row,=matching['rows']
    assert row['status']=='unmatched'
    assert row['sub_reason']=='event_position_mismatch' and not row.get('baseline_observation_id')
    assert matching['counts']['unmatched']==1


def test_reference_fallback_cannot_reuse_baseline_frame(tmp_path):
    from test_native_frame_matching_m02 import one_pair
    _,_,matching=one_pair(tmp_path,operations=True,
        target=[(41,1.,.08,('TargetOnly',)),(42,1.2,.08,('TargetOnly',)),(43,1.4,.08,('TargetOnly',))],
        baseline=[(901,1.,.01,('BaselineOnly',))])
    matched=[row for row in matching['rows'] if row.get('baseline_observation_id')]
    assert len(matched)==1
    assert matching['counts']['unmatched']==2
    assert len({row['baseline_observation_id'] for row in matched})==len(matched)


@pytest.mark.parametrize('late,expected',[(False,16),(True,19)])
def test_light_candidate_population_is_not_expanded(tmp_path,late,expected):
    outcome,_,matching=execute_split(tmp_path,missing_target=False,late=late)
    population=matching['matching_audit']['population']
    assert population['matching_feature_scope']['candidate_frames']==expected
    # The provided normal prefix remains in the directory, but its fact
    # demand is not expanded just to recover event history.
    assert population['matching_feature_scope']['directory_frames']==expected+4
    assert outcome['diagnostics']['additional_scope_request_counts']['baseline_frame_reference']==1


def scale_case(tmp_path,count=300,platform='aosp',*,jank=True):
    """Two target fragments and three baseline fragments of one light thread."""
    sources=[];scopes=[]
    for side,parts in (('target',2),('baseline',3)):
        for part in range(parts):
            frames=[]
            for i in range(count*part//parts,count*(part+1)//parts):
                start=1.+i*.15
                if i%50==0:frames.append((1000+i,start-.01,.001,('ACTION_DOWN','ACTION_MOVE','ACTION_UP')))
                frames.append((i,start,.05 if jank and side=='target' and i%50==1 else .01,('Work'+str(i%7),)))
            sid=side+str(part);path=tmp_path/(sid+'.ftrace');_trace(path,frames)
            if platform=='harmony':
                path.write_text(path.read_text().replace('Choreographer#doFrame ','H:ReceiveVsync name:WM_app vsyncId:'))
            sources.append(_source(sid,path,side=side,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
            scopes.append(dict(source_id=sid,side=side,application_name='com.example.app',test_case_name='case',
                test_case_execution_id='A',operation_index=1,operation_name='scroll',start_us=900000,end_us=60000000,time_domain='trace'))
    config=_config('frame_duration');config['frame_platform']=platform
    manifest=dict(run_id='scale',config=config,sources=sources,metrics=[],local_scopes=scopes,comparison_context={})
    request=_request(manifest,'scale-unit','scale-fingerprint',native_unit.implementation_identity())
    request['input_assets']=[dict(s,cache_directory=str(tmp_path/'facts'/s['source_id'])) for s in sources]
    return manifest,request


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_drawing_lanes_join_captures_on_the_operation_clock(tmp_path,platform,monkeypatch):
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext import operation_radar
    manifest,request=scale_case(tmp_path,platform=platform)
    request.update(output_profile='report',final_frame_results=True,frame_cards_only=True)
    result=native_unit.execute(request)
    matching=result['analysis']['comparison_contract']['frame_matching']
    pairs={(r['target_thread_identity']['source_id'],r['baseline_thread_identity']['source_id'])
           for r in matching['rows']}
    spans=[s for s in matching['drawing_stages'] if 'target_points' in s]
    assert len(pairs)==4
    span,=spans
    alignment,=matching['operation_alignment']
    assert {tuple(pair) for pair in alignment['capture_pairs']} == pairs
    for side,n in [('target',2),('baseline',3)]:
        points=[int(p.split(',')[0]) for p in span[side+'_points'].split(';') if p]
        assert len(points)==306 and points==sorted(set(points))
        captures=span['captures'][side]
        assert [p['source_id'] for p in captures]==[side+str(i) for i in range(n)]
        assert all(p['start_us']<=p['first_us']<p['end_us'] for p in captures)
        assert len(span['events'][side])>=6
        clock=alignment[side]
        assert clock['frames']==306==sum(stage[5] for stage in clock['stages'])
        assert clock['events']==span['events'][side]
        assert [part['source_id'] for part in clock['captures']]==[side+str(i) for i in range(n)]
        assert all(part['frames']==sum(s[5] for s in part['stages']) for part in clock['captures'])
    analysis=prepare(result,manifest)['analysis']
    clocks={p['source_id']:p for side in ('target','baseline') for p in alignment[side]['captures']}
    assert {r['source_id'] for r in analysis['user_operation_replays']
            if r['stage_basis']=='operation_alignment'}==set(clocks)
    # A physical query may only use a pair the matcher actually selected.
    monkeypatch.setattr(operation_radar,'collect_operation_captures',lambda *args,**kw:[{},{}])
    monkeypatch.setattr(operation_radar,'uncached_summary_executor',lambda inputs:
                        lambda req,**kw:req['operation_behavior'][0]['operation_alignment'])
    for t in ('target0','target1'):
        for b in ('baseline0','baseline1','baseline2'):
            rows=operation_radar.align_operation_events(None,t,b,{t:{},b:{}},'com.example.app',
                lambda:None,behavior=True,operation_alignment=[alignment])
            if (t,b) in pairs:
                row,=rows
                assert (row['target'],row['baseline'])==(clocks[t],clocks[b])
            else:
                assert rows==[]
    cards=[f['frame_card'] for f in analysis['findings'] if f['side']=='target' and f.get('frame_card')]
    assert len(cards)==6
    assert len(analysis['drawing_series'])==1
    for card in cards:
        binding=card['drawing_timeline']
        series=analysis['drawing_series'][binding['series_id']]
        assert len(binding['positions'])==2
        for side,stamp in zip(('target','baseline'),binding['positions']):
            assert stamp in {int(p.split(',')[0]) for p in series[side].split(';') if p}


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_no_requested_jank_still_joins_the_operation_captures(tmp_path,platform):
    _,request=scale_case(tmp_path,count=60,platform=platform,jank=False)
    request.update(output_profile='report',final_frame_results=True,frame_cards_only=True)
    result=native_unit.execute(request)
    matching=result['analysis']['comparison_contract']['frame_matching']
    assert not matching['rows']
    clock,=matching['operation_alignment']
    for side,n in [('target',2),('baseline',3)]:
        assert clock[side]['frames']==62==sum(s[5] for s in clock[side]['stages'])
        assert {p['source_id'] for p in clock[side]['captures']}=={side+str(i) for i in range(n)}


def test_capture_coverage_does_not_require_a_callback_or_cross_executions(tmp_path):
    manifest,request=split_case(tmp_path,missing_target=False)
    for name,execution,index in [('idle','A',1),('another-run','B',1),('repeated','A',2)]:
        path=tmp_path/(name+'.ftrace')
        _trace(path,[(17,16.,.01,('Idle',))])
        path.write_text(path.read_text().replace('Choreographer#doFrame','NotAFrame'))
        source=_source(name,path,side='target',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        manifest['sources'].append(source)
        manifest['local_scopes'].append(dict(manifest['local_scopes'][0],source_id=name,
                                            test_case_execution_id=execution,operation_index=index))
        request['input_assets'].append(dict(source,cache_directory=str(tmp_path/'facts'/name)))
    request['manifest']=manifest
    result=native_unit.execute(request)
    matching=result['analysis']['comparison_contract']['frame_matching']
    head,=[s for s in matching['drawing_stages'] if 'captures' in s]
    assert sorted((row['execution_id'],row['operation_ordinal']) for row in matching['operation_alignment'])==[
        ('A',1),('A',2),('B',1)]
    parts={part['source_id']:part for part in head['captures']['target']}
    assert set(parts)=={'t-prefix','idle','t-suffix'}
    assert 'first_us' not in parts['idle']
    assert parts['idle']['end_us']>parts['idle']['start_us']
    assert head['target_points'].count(';')==10


@pytest.mark.parametrize('platform',['aosp','guest'])
@pytest.mark.parametrize('owners,other_pid,joined',[
    pytest.param(('org.com.example.app',None),False,True,id='full_then_short'),
    pytest.param((None,'org.com.example.app'),False,True,id='short_then_full'),
    pytest.param(('org.com.example.app','net.com.example.app'),False,False,id='different_package'),
    pytest.param(('org.com.example.app',None),True,False,id='different_pid')])
def test_drawing_lanes_keep_only_compatible_window_owners(tmp_path,platform,owners,other_pid,joined):
    """Only the second capture has a jank. The recorded comm is 15 bytes in both."""
    from perfsage.vnext.frame_card_records import prepare
    sources=[];scopes=[]
    for side in ('target','baseline'):
        for part,owner in enumerate(owners):
            sid=side+str(part)
            path=tmp_path/(sid+'.ftrace')
            start=6. if part else 1.
            markers=['ACTION_DOWN','ACTION_MOVE','ACTION_UP'] if part else []
            if owner:
                markers.append('notifyContentCapture(START) for {'+owner+'/org.shared.Page}')
            _trace(path,[(10*part,start,.008,markers),
                         (10*part+1,start+.1,.075 if part and side=='target' else .008,('Work',)),
                         (10*part+2,start+.2,.008,('Rest',))])
            if not part and other_pid:
                content=path.read_text().replace('100 (100)','200 (200)').replace('B|100|','B|200|')
                path.write_text(content.replace('pid=100','pid=200'))
            sources.append(_source(sid,path,side=side,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
            scopes.append(dict(source_id=sid,side=side,application_name='com.example.app',test_case_name='case',
                test_case_execution_id='A',operation_index=1,operation_name='scroll',start_us=900000,end_us=7000000,time_domain='trace'))
    config=_config('frame_duration');config['frame_platform']=platform
    manifest=dict(run_id='window',config=config,sources=sources,metrics=[],local_scopes=scopes,comparison_context={})
    request=_request(manifest,'window-unit','window-fingerprint',native_unit.implementation_identity())
    request['input_assets']=[dict(s,cache_directory=str(tmp_path/'facts'/s['source_id'])) for s in sources]
    request.update(output_profile='report',final_frame_results=True,frame_cards_only=True)
    result=native_unit.execute(request)
    matching=result['analysis']['comparison_contract']['frame_matching']
    row,=matching['rows']
    assert row['baseline_frame_ref']['source_id']=='baseline1'
    analysis=prepare(result,manifest)['analysis']
    card,=[f['frame_card'] for f in analysis['findings'] if f['side']=='target' and f.get('frame_card')]
    binding=card['drawing_timeline']
    lane=analysis['drawing_series'][binding['series_id']]
    assert binding['positions']==[5_200_000,5_200_000]
    for side in ('target','baseline'):
        points=[int(p.split(',')[0]) for p in lane[side].split(';') if p]
        assert points==([100_000,200_000,300_000] if joined else [])+[5_100_000,5_200_000,5_300_000]
        if joined:
            assert [c['source_id'] for c in lane['captures'][side]]==[side+'0',side+'1']


def test_unmatched_frame_binds_only_its_own_capture_context():
    from perfsage.vnext.frame_card_records import drawing_timelines
    stages=[dict(target_source='t',baseline_source=side,target_tid=1,baseline_tid=2,
                 target_origin_ns=0,baseline_origin_ns=0,target_points='100,4;200,7;',
                 baseline_points=points,unmatched_target_us=offsets)
            for side,points,offsets in [('early','50,3;',[]),('late','210,3,1;',[200])]]
    analysis={'comparison_contract':{'frame_matching':{
        'drawing_stages':stages,'rows':[{'target_observation_id':'lost'}]}}}
    baseline=dict(side='baseline',metric_kind='jank',source_id='late',thread_id=2,
                  start_ns=220000,scope={'do_frame_start_ns':210000})
    series,links=drawing_timelines(analysis,{'lost':dict(source_id='t',thread_id=1,
        scope={'receive_vsync_start_ns':200000}), 'right':baseline,
        'other-source':dict(baseline,source_id='early'),'other-thread':dict(baseline,thread_id=3)})
    assert links['lost']['positions']==[200]
    assert series[links['lost']['series_id']]['baseline']=='210,3,1;'
    lane=series[links['lost']['series_id']]
    assert lane['baseline_jank_cards']=={'210':'right'}
    assert (lane['baseline_source'],lane['baseline_tid'])==('late',2)


def test_unmatched_late_capture_uses_its_clock_and_full_baseline():
    from perfsage.vnext.frame_card_records import drawing_timelines
    captures=dict(target=[dict(source_id='a',origin_ns=0),dict(source_id='b',origin_ns=1000000)],
                  baseline=[dict(source_id='c',origin_ns=0),dict(source_id='d',origin_ns=2000000)])
    head=dict(target_source='a',baseline_source='c',target_tid=1,baseline_tid=2,
              target_origin_ns=0,baseline_origin_ns=0,captures=captures,
              target_points='100,4,1;200,7,1;',baseline_points='50,3,1;210,3,1;')
    matching=dict(drawing_stages=[head],rows=[dict(target_observation_id=k) for k in ('a','b')])
    by_id={k:dict(source_id=k,thread_id=1,scope=dict(do_frame_start_ns=t))
           for k,t in [('a',100000),('b',1200000)]}
    by_id.update({k:dict(source_id=k,thread_id=2,side='baseline',metric_kind='jank',
                         scope=dict(receive_vsync_start_ns=t)) for k,t in [('c',50000),('d',2210000)]})
    series,links=drawing_timelines(dict(comparison_contract=dict(frame_matching=matching)),by_id)
    lane,=series.values()
    assert links['a']['series_id']==links['b']['series_id']
    assert links['b']['positions']==[200]
    assert lane['baseline_jank_cards']=={'50':'c','210':'d'}


def test_global_uniqueness_across_capture_parts(tmp_path):
    manifest,request=scale_case(tmp_path)
    outcome=native_unit.execute(request);matching=trace_result(outcome['analysis'],manifest)['comparison_contract']['frame_matching']
    matched=[r['baseline_observation_id'] for r in matching['rows'] if r.get('baseline_observation_id')]
    assert len(matched)==6 and len(set(matched))==6
    assert matching['matching_audit']['population']['matching_feature_scope']['candidate_frames']==612


@pytest.mark.parametrize('query,expected,near_edge',[(1.1,1.1,True),(6.,11.,False),(10.9,20.9,True)])
def test_bidirectional_u_shaped_time_and_progress(query,expected,near_edge,tmp_path):
    sources=[];scopes=[]
    gesture=('ACTION_DOWN','ACTION_MOVE','ACTION_UP')
    for side in ('target','baseline'):
        stop=11. if side=='target' else 21.
        times=[1.1,6.,10.9] if side=='target' else [1.1,1.2,6.,11.,20.8,20.9]
        frames=[(1,1.,.001,gesture),(2,stop,.001,gesture)]
        frames += [(100+i,t,.08 if side=='target' and t==query else .01,
                    ('TargetOnly',) if side=='target' else ('BaselineOnly',)) for i,t in enumerate(times)]
        path=tmp_path/(side+'.ftrace');_trace(path,frames)
        sources.append(_source(side,path,side=side,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        scopes.append(dict(source_id=side,side=side,application_name='com.example.app',test_case_name='case',
            test_case_execution_id='A',operation_index=1,operation_name='phase',
            start_us=900000,end_us=int((stop+1)*1000000),time_domain='trace'))
    config=_config('frame_duration');config['frame_platform']='aosp'
    manifest=dict(run_id='bidirectional',config=config,sources=sources,metrics=[],local_scopes=scopes,comparison_context={})
    request=_request(manifest,'bidirectional','bidirectional',native_unit.implementation_identity())
    request['input_assets']=[dict(s,cache_directory=str(tmp_path/'facts'/s['source_id'])) for s in sources]
    result=native_unit.execute(request)
    matching=trace_result(result['analysis'],manifest)['comparison_contract']['frame_matching']
    row,=matching['rows']
    assert row['baseline_frame_ref']['start_ns']==round(expected*1e9)
    weight=row['similarity_components']['event_time_weight']
    assert weight>.5 if near_edge else weight<.1
    if query==10.9:assert row['similarity_components']['next_event_distance_us']<1
