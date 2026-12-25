"""SYS catalogue -> selected facts through the production native unit."""
import copy
import ctypes
import hashlib
import json
import os

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config,_source
from test_native_frame_matching_m02 import actual_m02_candidate
from test_sys_native_facts import capture,sw


def request(tmp_path,paired,baseline_duration=20_000_000):
    config=_config();config['frame_platform']='aosp'
    config['thresholds']['frame_duration_ms']=33.3
    sources=[];assets=[]
    for side,duration in [('target',80_000_000)]+([('baseline',baseline_duration)] if paired else []):
        events=[(0,'sched_switch',1,sw(0,1))]
        for i in range(50):
            stamp=1_000_000+i*100_000
            events.extend([(stamp,'print',1,dict(buf='B|1|unrelated '+str(i))),
                           (stamp+50_000,'print',1,dict(buf='E'))])
        events.extend([(800_000_000,'sched_switch',1,sw(1,1)),
            (810_000_000,'cpu_frequency',1,dict(state=1000000,cpu_id=0)),
            (999_000_000,'print',1,dict(buf='B|1|Choreographer#doFrame 41')),
            (1_000_000_000,'print',1,dict(buf='E')),
            (1_000_000_000,'print',1,dict(buf='B|1|Choreographer#doFrame 42')),
            (1_001_000_000,'print',1,dict(buf='B|1|Work')),
            (1_000_000_000+duration-1_000_000,'print',1,dict(buf='E')),
            (1_000_000_000+duration,'print',1,dict(buf='E')),
            (1_200_000_000,'sched_switch',1,sw(1,0,'S')),
            (3_000_000_000,'cpu_frequency',1,dict(state=1000000,cpu_id=0))])
        path=capture(tmp_path/(side+'.sys'),events,names={1:'com.example.app',2:'RenderThread'},processes={1:1,2:1})
        source=_source(side,path,side=side,format='openharmony_sys',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        sources.append(source);assets.append(dict(source,cache_directory=str(tmp_path/(side+'-facts'))))
    manifest=dict(run_id='window-facts',config=config,sources=sources,metrics=[],local_scopes=[])
    result=_request(manifest,'unit','fp',native_unit.implementation_identity(),output_profile='report')
    result.update(input_assets=assets,final_frame_results=True,frame_cards_only=True)
    return result


def preview_with_verified_source_refs(finding):
    """Verify local handles before comparing their recorded targets across Stores."""
    preview=copy.deepcopy(finding['frame_trace_window'])
    source=finding['source_id']
    assert source and preview['source_id']==source
    for track in preview['tracks']:
        if track['kind']!='slice':continue
        tid=track['thread_id']
        refs={}
        for event in track['events']:
            index=event['source_call_index']
            assert event['source_id']==source and event['thread_id']==tid
            assert event['refkind']=='thread_function_index' and type(index) is int and index>=0
            prefix='' if str(tid)==str(preview['main_thread_key']) else f'{tid}:'
            assert event['id']==f'function:{prefix}{index}' and event['id'] not in refs
            line=event['source_line']
            end_line=None if event['open_end'] else event['source_end_line']
            assert type(line) is int and line>=0
            assert end_line is None or (type(end_line) is int and end_line>=0)
            start=event.get('original_start_ns',event['start_ns'])
            end=event.get('original_end_ns',event['end_ns'])
            assert event['start_ns']==max(start,preview['start_ns'])
            assert event['end_ns']==min(end,preview['end_ns'])
            assert event['clipped']==(start<preview['start_ns'] or end>preview['end_ns'])
            if not event['open_end']:assert end-start==event['duration_ns']
            refs[event['id']]=(source,tid,line,end_line,start,end)
        assert len(set(refs.values()))==len(refs)
        for event in track['events']:
            event['source_call_index']=refs[event['id']]
            parent=event.get('parent_event_id')
            if parent is not None:
                event['parent_source_ref']=refs[parent]
                assert refs[parent][4]<=event['source_call_index'][4]
                assert refs[parent][5]>=event['source_call_index'][5]
    return preview


def primary_with_verified_source_refs(finding):
    """Compact Store indexes differ; prove their original Trace identity."""
    functions={(row['thread_id'],row['id']):row
               for row in finding.get('native_frame_work_facts',{}).get('functions',[])}
    primary=copy.deepcopy(finding['primary_conclusion'])
    def verify(node):
        if isinstance(node,dict):
            for ref in node.get('source_call_refs',[]):
                function=functions[(ref['thread_id'],ref['source_call_id'])]
                assert ref['source_id']==finding['source_id']
                assert (ref['start_ns'],ref['end_ns'],ref['name'])==(
                    function['start_ns'],function['end_ns'],function['name'])
                lines=function['source_lines']
                assert len(lines)==2 and all(type(line) is int and line>=0 for line in lines)
                # Retain the reference in the comparison, identified by the
                # original begin/end event lines rather than compact indexes.
                ref['source_call_id']=lines
            for value in node.values():verify(value)
        elif isinstance(node,list):
            for value in node:verify(value)
    verify(primary)
    return primary


@pytest.mark.parametrize('paired',[False,True])
@pytest.mark.parametrize('window_ms',[200,500])
def test_selected_sys_keeps_frames_and_roots_without_fact_spill(tmp_path,paired,window_ms):
    full=request(tmp_path,paired)
    expected=native_unit.execute(full)
    assert list(tmp_path.glob('*-facts/facts.psfacts'))
    bounded=copy.deepcopy(full);bounded['frame_fact_window_ms']=window_ms
    for asset in bounded['input_assets']:asset['cache_directory']+='-window'
    actual=native_unit.execute(bounded)
    a=expected['analysis']['findings'];b=actual['analysis']['findings']
    assert len(a)==len(b)>0
    assert sum(row['side']=='target' and row['metric_kind']=='jank' for row in a)==1
    for old,new in zip(a,b):
        for key in ('start_ns','end_ns','metric_kind','count'):
            assert old.get(key)==new.get(key),key
        assert primary_with_verified_source_refs(old)==primary_with_verified_source_refs(new)
        if old['side']=='target' and old['metric_kind']=='jank':
            for finding,first in [(old,51),(new,1)]:
                preview_with_verified_source_refs(finding)
                track,=[t for t in finding['frame_trace_window']['tracks'] if t['kind']=='slice']
                assert [(e['source_call_index'],e['source_line'],e['source_end_line'])
                        for e in track['events']]==[(first,106,109),(first+1,107,108)]
        assert old['primary_conclusion']
        def comparison_semantics(value):
            if isinstance(value,dict):
                return {key:comparison_semantics(row) for key,row in value.items() if key!='source_call_ids'}
            if isinstance(value,list):return [comparison_semantics(row) for row in value]
            return value
        assert comparison_semantics(old.get('comparison'))==comparison_semantics(new.get('comparison'))
        for key in ('states_ns','unknown_ns','measurement','duration_ns'):
            assert old[key]==new[key],key
        def roots(finding):
            return [(row['mechanism'],row.get('function'),row['outcome'],row['impact_duration_ns'])
                    for row in finding['hypotheses']]
        assert roots(old)==roots(new)
    assert not list(tmp_path.glob('*-window/facts.psfacts'))


@pytest.mark.parametrize('slots',[1,2])
def test_shared_sys_catalogue_preserves_each_side_and_window_replay(tmp_path,slots):
    unit=request(tmp_path,True,baseline_duration=80_000_000)
    unit.update(execution_slots=slots,frame_fact_window_ms=200)
    original=native_unit.execute(unit)['analysis']['findings']
    # Only the acquired bytes are shared. Keep each original Trace path and
    # its derived trace_id in the manifest.
    unit['input_assets'][1]['path']=unit['input_assets'][0]['path']
    shared=native_unit.execute(unit)['analysis']['findings']
    assert {row['side'] for row in shared}=={'target','baseline'}
    assert len(original)==len(shared)
    for before,after in zip(original,shared):
        for key in ('source_id','side','metric_kind','start_ns','end_ns','states_ns','count'):
            assert before.get(key)==after.get(key),key
        assert primary_with_verified_source_refs(before)==primary_with_verified_source_refs(after)
    assert not list(tmp_path.glob('*-facts/facts.psfacts'))


@pytest.mark.parametrize('slots',[1,2])
def test_shared_sys_keeps_different_fact_windows_separate(tmp_path,slots):
    unit=request(tmp_path,True,baseline_duration=80_000_000)
    unit.pop('frame_cards_only')
    unit.pop('final_frame_results')
    unit.update(execution_slots=slots,frame_fact_window_ms=200)
    # This trace contains only AOSP frames. The first source selects no window.
    unit['manifest']['config']['frame_platform_by_side']=dict(target='harmony',baseline='aosp')
    unit['input_assets'][1]['path']=unit['input_assets'][0]['path']
    result=native_unit.execute(unit)
    counts={row['source_id']:row['diagnostics']['event_count']
            for row in result['diagnostics']['source_diagnostics']}
    assert counts['target']==0<counts['baseline']
    assert {row['side'] for row in result['analysis']['findings']}=={'baseline'}
    assert not list(tmp_path.glob('*-facts/facts.psfacts'))


@pytest.mark.parametrize('margin',[0,199,201,501])
def test_window_requires_supported_margin(tmp_path,margin):
    bounded=request(tmp_path,False);bounded['frame_fact_window_ms']=margin
    with pytest.raises(Exception,match='requires Trace mode and 200ms or 500ms'):
        native_unit.execute(bounded)


@pytest.mark.parametrize('kind',['startup','fence-gap'])
def test_frame_catalogue_window_request_cannot_enter_other_analysis_kinds(tmp_path,kind):
    bounded=request(tmp_path,False)
    bounded.pop('final_frame_results');bounded.pop('frame_cards_only')
    bounded.pop('output_profile')
    bounded.update(kind=kind,frame_fact_window_ms=500)
    with pytest.raises(Exception,match='requires Trace mode and 200ms or 500ms'):
        native_unit.execute(bounded)


def test_experimental_window_rejects_other_asset_formats(tmp_path):
    bounded=request(tmp_path,False);bounded['frame_fact_window_ms']=500
    bounded['input_assets'][0]['format']='trace_streamer_db'
    with pytest.raises(Exception,match='require native SYS or text ftrace inputs'):
        native_unit.execute(bounded)


def strict_store(path,windows,cancelled=0):
    lib=ctypes.CDLL(os.environ['PERFSAGE_NATIVE_LIBRARY'])
    pointer=ctypes.c_void_p;u64=ctypes.c_uint64;count=ctypes.c_size_t
    args=[pointer,u64,u64,u64,u64,pointer,pointer,count,pointer,ctypes.c_int,ctypes.POINTER(pointer)]
    lib.perfsage_sys_window_facts_build.argtypes=args+[pointer,count]
    lib.perfsage_sys_catalogue_build.argtypes=args
    lib.perfsage_sys_facts_error.restype=ctypes.c_char_p
    lib.perfsage_facts_free.argtypes=[pointer]
    for name in ('perfsage_facts_project','perfsage_facts_decode_statistics'):
        getattr(lib,name).restype=ctypes.c_int
    lib.perfsage_facts_project.argtypes=[pointer,pointer,count,ctypes.POINTER(pointer),ctypes.POINTER(count)]
    lib.perfsage_facts_decode_statistics.argtypes=[pointer,ctypes.POINTER(pointer),ctypes.POINTER(count)]
    raw=path.read_bytes();data=ctypes.create_string_buffer(raw)
    handle=pointer();cancel=ctypes.c_uint32(cancelled)
    request=(data,len(raw),len(raw),10000,1<<20,ctypes.byref(cancel),None,0,None,0,ctypes.byref(handle))
    if windows is None:
        code=lib.perfsage_sys_catalogue_build(*request)
    else:
        ranges=(ctypes.c_int64*(2*len(windows)))(*[v for row in windows for v in row])
        code=lib.perfsage_sys_window_facts_build(*request,ranges,len(windows))
    if code:raise RuntimeError(lib.perfsage_sys_facts_error().decode('utf8'))
    try:
        output=pointer();size=count()
        assert lib.perfsage_facts_project(handle,None,0,ctypes.byref(output),ctypes.byref(size))==0
        facts=json.loads(ctypes.string_at(output,size.value))
        assert lib.perfsage_facts_decode_statistics(handle,ctypes.byref(output),ctypes.byref(size))==0
        return facts,json.loads(ctypes.string_at(output,size.value))
    finally:lib.perfsage_facts_free(handle)


@pytest.mark.parametrize('wake',['sched_waking','sched_wakeup','sched_wakeup_new'])
def test_sys_catalogue_overwrites_scheduler_fields_after_damage(tmp_path,wake):
    rows=[(0,'sched_switch',1,dict(sw(0,123),prev_comm='',next_comm='process-A')),
          (10,wake,1,dict(pid=123,success=1)),(20,wake,1,dict(pid=124,success=2)),
          (30,'sched_switch',1,dict(sw(123,124),prev_comm='renamed',next_comm='process-B')),
          (40,wake,1,dict(pid=125,success=1)),
          (50,'sched_switch',1,dict(sw(124,125),prev_comm='',next_comm='process-C'))]
    facts,_=strict_store(capture(tmp_path/'identity.sys',rows),None)
    assert [facts['thread_names'][tid] for tid in ('123','124','125')]==['renamed','process-B','process-C']
    assert facts['quality']==[dict(line=3,reason='invalid wakeup success')]
    assert facts['trace_integrity']['status']=='loss_observed' and facts['states']=={}


def test_disjoint_windows_keep_only_intersecting_closed_scheduler_states(tmp_path):
    # Both endpoints of each visible state are outside the selected windows.
    events = [
        (0, 'sched_switch', 0, sw(0, 1)),
        (10, 'sched_switch', 1, sw(1, 0, 'S')),
        (20, 'print', 1, dict(buf='B|1|outside')),
        (220, 'sched_wakeup', 0, dict(pid=1)),
        (230, 'sched_switch', 0, sw(0, 1)),
        (240, 'print', 1, dict(buf='E')),
        (510, 'sched_switch', 1, sw(1, 0, 'S')),
    ]
    ms = 1_000_000
    path = capture(tmp_path/'cross.sys', [(t*ms, kind, tid, fields) for t, kind, tid, fields in events])
    base = 1_000_000_000
    windows = [(base+100*ms, base+200*ms), (base+400*ms, base+500*ms)]
    selected, _ = strict_store(path, windows)
    entire, _ = strict_store(path, [(base, base+511*ms)])
    expected = [row for row in entire['states']['1']
                if any(row[0] < end and start < row[1] for start, end in windows)]
    assert [row[2] for row in expected] == ['sleep', 'running']
    assert selected['states']['1'] == expected
    assert not selected['functions']


def test_strict_decoder_skips_outside_payload_and_separates_windows(tmp_path):
    rows=[(0,'print',1,dict(buf='B|1|outside')),
          (110_000_000,'sched_switch',1,sw(0,1)),
          (120_000_000,'print',1,dict(buf='B|1|first')),
          (130_000_000,'print',1,dict(buf='E')),
          (190_000_000,'sched_switch',1,sw(1,0,'S')),
          (200_000_000,'print',1,dict(buf='B|1|excluded-at-end')),
          (210_000_000,'print',1,dict(buf='E')),
          (410_000_000,'print',1,dict(buf='B|1|second')),
          (420_000_000,'print',1,dict(buf='E')),
          (490_000_000,'sched_switch',1,sw(0,1))]
    path=capture(tmp_path/'strict.sys',rows)
    facts,stats=strict_store(path,[(1_100_000_000,1_200_000_000),(1_400_000_000,1_500_000_000)])
    assert stats['skipped_outside_windows']==3
    assert stats['payload_attempts']==7
    assert [row['name'] for row in facts['functions']['1']]==['first','second']
    assert facts['states']['1']==[[1_110_000_000,1_190_000_000,'running',2,5,0]]


@pytest.mark.parametrize('aliases', [('str','buffer','buf'),('buf','buffer','str'),('str','buffer'),('str',)])
def test_sys_marker_body_preserves_alias_priority(tmp_path,aliases):
    winner=next(key for key in ('buf','buffer','str') if key in aliases)
    path=capture(tmp_path/'aliases.sys',[
        (10_000,'print',1,{key:'B|1|'+key for key in aliases}),
        (20_000,'print',1,{key:'E' for key in aliases}),
    ])
    facts,_=strict_store(path,[(1_000_000_000,1_000_030_000)])
    assert [row['name'] for row in facts['functions']['1']]==[winner]


def test_strict_skip_still_honors_cancellation(tmp_path):
    path=capture(tmp_path/'cancel.sys',[(0,'print',1,dict(buf='B|1|outside'))])
    with pytest.raises(RuntimeError,match='cancelled'):strict_store(path,[],cancelled=1)


def test_strict_empty_selection_builds_no_facts(tmp_path):
    path=capture(tmp_path/'empty.sys',[(0,'print',1,dict(buf='B|1|outside'))])
    facts,stats=strict_store(path,[])
    assert stats['payload_attempts']==0 and stats['skipped_outside_windows']==1
    assert facts['functions']=={} and facts['states']=={}


def test_unmatched_baseline_keeps_its_own_analysis_and_overview_counts(tmp_path):
    from contextlib import nullcontext
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext.frame_card_report import compose
    full=request(tmp_path,True,baseline_duration=80_000_000)
    path=tmp_path/'baseline.sys';path.write_bytes(path.read_bytes().replace(b'Work',b'Lost'))
    sha=hashlib.sha256(path.read_bytes()).hexdigest()
    full['input_assets'][1]['sha256']=sha;full['manifest']['sources'][1]['sha256']=sha
    bounded=copy.deepcopy(full);bounded['frame_fact_window_ms']=500
    for asset in bounded['input_assets']:asset['cache_directory']+='-window'
    reports=[];baseline_roots=[]
    for name,query in [('full',full),('window',bounded)]:
        outcome=native_unit.execute(query)
        if name=='window':
            counts=outcome['analysis']['frame_count_summary']
            assert sum(row['count'] for row in counts if row['side']=='baseline')==1
            baseline=[row for row in prepare(outcome,query['manifest'])['analysis']['findings']
                      if row['side']=='baseline' and row.get('metric_kind')=='jank']
            assert len(baseline)==1
            assert baseline[0].get('frame_result_complete') is True
        folder=tmp_path/name;folder.mkdir()
        final=prepare(outcome,query['manifest'])
        baseline=[row for row in final['analysis']['findings']
                  if row['side']=='baseline' and row.get('metric_kind')=='jank']
        baseline_roots.append([{key:cause.get(key) for key in
            ('root_cause_id','root_cause','impact_duration_ns')}
            for cause in baseline[0]['frame_card']['target']['analysis_results']])
        if name=='window':
            baseline=[row for row in final['analysis']['findings']
                      if row['side']=='baseline' and row.get('metric_kind')=='jank']
            assert baseline[0]['frame_card']['target']['analysis_results']
        ref=completed_frames.save(folder,query,final,nullcontext,lambda:False)
        report=compose(query['manifest'],[ref],'fp',query['implementation'],cancelled=lambda:False)
        try:reports.append(copy.deepcopy(report['overview']))
        finally:report['findings'].close()
    assert reports[0]==reports[1]
    assert baseline_roots[0]==baseline_roots[1]


@pytest.mark.parametrize('layout,expected', [
    ('extended','100,258,2,1,2,9,35'),
    ('compact','100,258,2,1,2'),
    ('explicit','ff,512,1,0,1'),
])
def test_sys_switch_ninfo_reaches_incoming_thread_facts(tmp_path,layout,expected):
    from perfsage.sys_trace import iter_event_records

    # Two little-endian words. The first byte is NUL, so string decoding loses the mask.
    fields=dict(prev_tid=1,next_tid=2,pprio=20,nprio=21,pstate=1)
    fields['ninfo[8]']=0x0469588100000100
    if layout=='compact':
        fields['cg']='foreground'
    if layout=='explicit':
        fields['next_info']=expected
    path=capture(tmp_path/'switch.sys',[(10_010,'sched_switch',1,fields)])
    path.write_bytes(path.read_bytes().replace(b'long ninfo[8]',b'char ninfo[8]'))
    for backend in ('python','cpp'):
        [(line,record)]=iter_event_records(path,backend=backend)
        assert record[6]['next_info']==expected
        assert 'next_info='+expected in record[5].split()
    facts,_=strict_store(path,[(1_000_000_000,1_000_020_000)])
    # The fact clock truncates the 10 ns remainder while retaining the original record.
    assert facts['next_info']=={'2':[[1_000_010_000,expected,line]]}
