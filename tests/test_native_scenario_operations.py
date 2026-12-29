"""Operation boundaries must survive catalogue release and report checkpoints."""
import hashlib
import io
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.checkpoint_codec import decode
from perfsage.vnext.native_execution import _request
from test_native_frame_matching_parity import _trace
from test_native_parallel_1_sources_scopes import _config, _source


def marker(t, name, kind='Start', thread='sh', pid=66666):
    return (f'{thread}-777 (777) [001] .... {t:.9f}: print: B|{pid}|'
            f'TestScenarios_{kind}_PerformanceDynamic#Different#0010_0002&{name}\n'
            f'{thread}-777 (777) [001] .... {t+.000001:.9f}: print: E|{pid}\n')


def capture(tmp_path, sid, points, *, at=2, execution='007', side='target', aligned=True, first=.9):
    path=tmp_path/(sid+'.ftrace')
    _trace(path, [(1, at, .08, ['measure'])])
    lines=(path.read_text(encoding='utf8').replace('0.900000000:',f'{first:.9f}:')+''.join(points)).splitlines(True)
    path.write_text(''.join(sorted(lines,key=lambda line:float(line.split(':')[0].split()[-1]))),encoding='utf8')
    return _source(sid,path,side=side,execution_id=execution,data_directory=str(tmp_path),
                   sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                   clock_alignment=dict(status='aligned',offset_ns=1000000000,uncertainty_ns=0) if aligned else None)


def analyze(tmp_path,sources,steps=(),windowed=True):
    config=_config()
    config['thresholds']['frame_duration_ms']=33.3
    manifest=dict(run_id='scenario',config=config,sources=sources,metrics=[],local_scopes=list(steps),comparison_context={})
    req=_request(manifest,'scenario','scenario',native_unit.implementation_identity(),output_profile='report')
    req.update(final_frame_results=True,frame_cards_only=True,
               input_assets=[dict(s,cache_directory=str(tmp_path/'facts'/s['source_id'])) for s in sources])
    if windowed:
        req['frame_fact_window_ms']=200
    with native_unit.execute_owned(req) as result:
        stream=io.BytesIO()
        result.write_checkpoint(stream.write,cancelled=lambda:False)
    return decode(json.loads(stream.getvalue()))['analysis']


@pytest.mark.parametrize('windowed',[True,False])
def test_scenario_priority_far_from_frame_and_end_does_not_cut(tmp_path,windowed):
    name='首页-3、浏览，上下滑动5次'
    s=capture(tmp_path,'one',[marker(1,name),marker(1.2,name,'End'),marker(1.4,'wrong',thread='shx'),
                              marker(1.5,'wrong',pid=66667),marker(3,'B'),marker(4,'B','End')])
    step=dict(side='target',test_case_name='QQ 启动',test_case_execution_id='007',operation_name='external',
              start_us=1500000,end_us=2300000,time_domain='trace',operation_index=1)
    result=analyze(tmp_path,[s],[step],windowed)
    catalog=result['scenario_catalog']
    a,b=catalog['scopes']
    assert catalog['removed']==[0] and catalog['conflicts']
    assert (a['operation_name'],a['start_ns'],a['end_ns'])==(name,1000000000,3000000000)
    assert a['marker_evidence']['end']['timestamp_ns']==1200000000
    assert b['operation_window_basis']=='marker_end'
    frame,=result['findings']
    assert frame['scope']['operation_name']==name
    assert frame['scope']['test_case_execution_id']=='007'
    assert frame['scope']['test_case_name']=='QQ 启动'


def test_marker_suffix_keeps_original_proof_and_binds_one_operation(tmp_path):
    source=capture(tmp_path,'one',[marker(1,'首页\u3000'),marker(3,'首页','End')])
    result=analyze(tmp_path,[source])
    scope,=result['scenario_catalog']['scopes']
    assert scope['operation_name']=='首页'
    assert scope['marker_evidence']['start']['operation_name']=='首页\u3000'
    assert result['findings'][0]['scope']['operation_name']=='首页'


@pytest.mark.parametrize('target,expected',[
    ('17、点击上一页','unbound'), ('19、点击暂停','matched'), ('19、点击播放','missing'),
    ('19、点击暂停2','missing'), ('19秒、点击暂停','missing')])
def test_catalog_gap_preserves_ordinals_and_compares_action_text(tmp_path,target,expected):
    a=capture(tmp_path,'a',[marker(1,target),marker(3,target,'End')])
    b=capture(tmp_path,'b',[marker(1,'16、打开'),marker(1.3,'16、打开','End'),
                            marker(1.8,'20、点击暂停'),marker(3,'20、点击暂停','End')],side='baseline')
    steps=[dict(side='baseline',test_case_name='QQ 启动',test_case_execution_id='007',
                operation_name=label,operation_index=index,time_domain='trace',start_us=start,end_us=end)
           for index,label,start,end in [(16,'16、打开',1000000,1300000),(17,'17、点击上一页',1300000,1750000),
                                         (20,'20、点击暂停',1800000,3000000)]]
    result=analyze(tmp_path,[a,b],steps)
    catalog=result['scenario_catalog']
    assert catalog['unbound']==[1]
    assert [(s['operation_index'],s['operation_name']) for s in catalog['scopes'] if s['side']=='baseline']==[
        (16,'16、打开'),(20,'20、点击暂停')]
    row,=result['comparison_contract']['frame_matching']['rows']
    if expected=='matched':
        assert row['correspondence_use']=='matched'
        ref,=result['comparison_contract']['frame_matching']['baseline_references']
        assert ref['scope']['operation_index']==20
        assert ref['scope']['operation_name']=='20、点击暂停'
    else:
        assert row['status']=='unmatched' and not row.get('preanalysis_candidates')
        if expected=='unbound':
            assert row['comparison_exclusion']=='operation_unbound'
            assert '未绑定' in row['reason_summary'] and '覆盖' in row['reason_summary']
        else:
            assert '缺少同名操作' in row['reason_summary']
            assert row['comparison_exclusion']=='missing_operation'
        matching=result['comparison_contract']['frame_matching']
        assert matching['counts']['unmatched']==0
        assert matching['counts']['excluded']==matching['target_jank_frames']==1
        assert matching['comparable_frame_count']==0
        assert matching['comparison_exclusions']=={row['comparison_exclusion']: 1}
        assert not any((finding.get('frame_attribution_difference') or {}).get('status')=='new_frame'
                       for finding in result['findings'])


def test_catalog_repeated_action_needs_distinct_occurrence_evidence(tmp_path):
    source=capture(tmp_path,'a',[marker(1,'滑动'),marker(3,'滑动','End')])
    steps=[dict(side='target',test_case_name='QQ 启动',test_case_execution_id='007',
                operation_name=f'{i}、滑动',operation_index=i,time_domain='trace',start_us=start,end_us=end)
           for i,start,end in [(7,1000000,2000000),(8,2000000,3000000)]]
    result=analyze(tmp_path,[source],steps)
    row,=result['scenario_catalog']['scopes']
    assert row['operation_index']==7 and row['operation_name']=='7、滑动'
    assert row['marker_evidence']['start']['operation_name']=='滑动'
    assert result['scenario_catalog']['unbound']==[1]
    frame,=result['findings']
    assert frame['scope']['operation_index']==7


def test_boundary_repeated_name_and_unclosed_tail(tmp_path):
    s=capture(tmp_path,'one',[marker(1,'A'),marker(2,'A'),marker(3,'last')])
    result=analyze(tmp_path,[s])
    assert [r['operation_index'] for r in result['scenario_catalog']['scopes']]==[1,2]
    assert result['scenario_catalog']['incomplete'][0]['operation_name']=='last'
    assert str(result['findings'][0]['scope']['operation_index'])=='2'


def test_last_stepinfo_and_no_start(tmp_path):
    step=dict(side='target',test_case_name='QQ 启动',test_case_execution_id='007',operation_name='A',
              start_us=950000,end_us=2600000,time_domain='trace',operation_index=1)
    s=capture(tmp_path,'one',[marker(1,'A')])
    result=analyze(tmp_path,[s],[step])
    a,=result['scenario_catalog']['scopes']
    assert (a['operation_window_basis'],a['end_ns'])==('stepinfo_end',2600000000)
    end=capture(tmp_path,'end',[marker(1,'A','End')])
    result=analyze(tmp_path,[end],[step])
    assert 'scenario_catalog' not in result
    assert result['findings'][0]['scope']['operation_name']=='A'


def test_capture_prefix_preserves_the_same_step_at_the_first_start(tmp_path):
    source=capture(tmp_path,'one',[marker(1,'A')])
    step=dict(side='target',test_case_name='QQ 启动',test_case_execution_id='007',operation_name='A',
              start_us=800000,end_us=2600000,time_domain='trace',operation_index=16)
    result=analyze(tmp_path,[source],[step])
    prefix,last=result['scenario_catalog']['scopes']
    assert prefix['operation_index']==last['operation_index']==16
    assert prefix['end_ns']==last['start_ns']==1000000000
    assert last['operation_window_basis']=='stepinfo_end' and last['end_ns']==2600000000
    assert result['findings'][0]['scope']['operation_index']==16


@pytest.mark.parametrize('other',[{},dict(side='baseline'),dict(execution='008'),dict(aligned=False)])
def test_cross_source_start_boundary_requires_same_execution_side_and_clock(tmp_path,other):
    a=capture(tmp_path,'first',[marker(1,'A')],at=1.1)
    b=capture(tmp_path,'second',[marker(3,'B'),marker(4,'B','End')],**other)
    result=analyze(tmp_path,[b,a])
    catalog=result['scenario_catalog']
    owners={r['source_id'] for r in catalog['scopes'] if r['operation_name']=='A'}
    assert owners==(set() if other else {'first','second'})
    if not other:
        assert {r['scope']['operation_name'] for r in result['findings']}=={'A'}


@pytest.mark.parametrize('names', [('trace_20261218120000@a','trace_20261218120003@b'),
                                   ('trace_20261218120000_a','trace_20261218120003_b')])
def test_filename_seconds_and_later_missing_clock(tmp_path,names):
    a=capture(tmp_path,names[0],[marker(1,'A')],at=1.1,aligned=False)
    b=capture(tmp_path,names[1],[marker(4,'B')],first=2.9,at=3,aligned=False)
    c=capture(tmp_path,'unknown',[],first=5,at=6,aligned=False)
    result=analyze(tmp_path,[c,b,a])
    assert {r['source_id'] for r in result['findings'] if r['scope'].get('operation_name')=='A'}==set(names)


def test_matching_end_proves_continuity_across_two_captures(tmp_path):
    a=capture(tmp_path,'a',[marker(1,'A')],at=1.1)
    b=capture(tmp_path,'b',[],first=2,at=2.1,aligned=False)
    c=capture(tmp_path,'c',[],first=3,at=3.1,aligned=False)
    d=capture(tmp_path,'d',[marker(4.1,'A','End'),marker(5,'B')],first=4,at=4.5,aligned=False)
    result=analyze(tmp_path,[d,b,c,a])
    assert {r['source_id'] for r in result['findings'] if r['scope'].get('operation_name')=='A'}=={'a','b','c','d'}


@pytest.mark.parametrize('previous', ['aligned', 'marker_pair', 'missing'])
def test_capture_prefix_prefers_previous_start_over_shifted_stepinfo(tmp_path,previous):
    # Only the previous capture has A_Start. Shifted StepInfo covers
    # the capture start and the frame at 21219.351.
    offset=1797512175463687343
    points=[marker(21227,'B'),marker(21230,'B','End')]
    if previous=='marker_pair':
        points.insert(0,marker(21226.903,'A','End'))
    current=capture(tmp_path,'current',points,first=21219.097,at=21219.351)
    current['clock_alignment']['offset_ns']=offset
    sources=[current]
    if previous!='missing':
        prior=capture(tmp_path,'prior',[marker(21200.615,'A')],first=21200,at=21201,
                      aligned=previous=='aligned')
        if previous=='aligned':
            prior['clock_alignment']['offset_ns']=offset
        sources.append(prior)
    step=dict(side='target',test_case_name='QQ 启动',test_case_execution_id='007',operation_name='shifted',
              start_us=offset//1000+21210000000,end_us=offset//1000+21226903000,
              time_domain='unix',operation_index=1)
    result=analyze(tmp_path,sources,[step])
    prefix,second=[s for s in result['scenario_catalog']['scopes'] if s['source_id']=='current']
    frame,=[f for f in result['findings'] if f['source_id']=='current']
    expected='shifted' if previous=='missing' else 'A'
    assert frame['scope']['operation_name']==prefix['operation_name']==expected
    assert (prefix['operation_index'],second['operation_index'])==(1,2)
    assert prefix['end_ns']==second['start_ns']==21227000000000
    if previous=='missing':
        assert prefix['operation_window_basis']=='stepinfo_to_first_start'
    else:
        assert prefix['operation_window_basis']=='next_start'
        assert prefix['marker_evidence']['start']['source_id']=='prior'
        assert prefix['marker_evidence']['next_start']['source_id']=='current'


def test_stepinfo_carry_in_until_first_start(tmp_path):
    b=capture(tmp_path,'b',[marker(4,'B'),marker(5,'B','End')],first=2,at=3)
    step=dict(side='target',test_case_name='QQ 启动',test_case_execution_id='007',operation_name='A',
              start_us=1000000,end_us=2500000,time_domain='trace',operation_index=1)
    result=analyze(tmp_path,[b],[step])
    assert result['findings'][0]['scope']['operation_name']=='A'
    assert [(s['operation_name'],s['operation_index'],s['end_ns']) for s in result['scenario_catalog']['scopes']]==[
        ('A',1,4000000000),('B',2,5000000000)]


@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('basis',['live','stepinfo_to_first_start','next_start'])
def test_operation_window_covers_earlier_capture(tmp_path,windowed,basis):
    # The StepInfo is active at the start of the later Trace only.
    early=capture(tmp_path,'4df695',[],first=8711.8391,at=8749.79797)
    path=Path(early['path'])
    path.write_text(path.read_text().replace('doFrame 1','doFrame 957314'))
    early['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    later=capture(tmp_path,'d9962723',[marker(8755.245742,'B'),marker(8757,'B','End')]
                  if basis=='live' else [],first=8753,at=8754.1)
    before=capture(tmp_path,'before',[],first=8710,at=8711)
    other=capture(tmp_path,'other',[],first=8748,at=8749.7,execution='008')
    unaligned=capture(tmp_path,'unaligned',[],first=8755.1,at=8755.2,aligned=False)
    step=dict(side='target',source_id='d9962723',test_case_name='QQ 启动',test_case_execution_id='007',
              operation_name='A',start_us=8734798403,end_us=8755245742,time_domain='trace',operation_index=1)
    if basis!='live':
        step.update(catalog_origin='trace_scenarios/1',operation_window_basis=basis,
                    start_ns=8734798403000,end_ns=8755245742000)
    result=analyze(tmp_path,[later,early,other,before,unaligned],[step],windowed)
    by_id={r['source_id']:r for r in result['findings']}
    assert {sid for sid,r in by_id.items() if r['scope'].get('operation_name')=='A'}=={'4df695','d9962723'}
    first=by_id['4df695']
    assert first['scope']['operation_start_us']==8734798403
    assert first['scope']['operation_end_us']==8755245742
    if basis=='live':
        scopes=[s for s in result['scenario_catalog']['scopes'] if s['operation_name']=='A']
        assert {s['source_id'] for s in scopes}=={'4df695','d9962723'}
        assert all(s['marker_evidence']['next_start']['source_id']=='d9962723' for s in scopes)


@pytest.mark.parametrize('other,expected', [
    ((1.,2.),'A'),          # The other window excludes the frame start.
    ((1.5,2.5),'B'),        # Shorter interval wins.
    ((2.,4.),'B'),          # Same duration, latest start wins.
    ((1.,3.),None),         # Same bounds but a distinct operation.
])
def test_cross_capture_preserves_window_ties(tmp_path,other,expected):
    a=capture(tmp_path,'early',[],at=2)
    b=capture(tmp_path,'later',[],at=2.2)
    step=dict(side='target',source_id='later',test_case_name='QQ 启动',test_case_execution_id='007',
              operation_name='A',operation_window_basis='next_start',operation_index=1,
              start_us=1000000,end_us=3000000,time_domain='trace')
    local=dict(step,source_id='early',operation_name='B',operation_index=2,
               start_us=int(other[0]*1e6),end_us=int(other[1]*1e6))
    result=analyze(tmp_path,[a,b],[step,local])
    row,=[r for r in result['findings'] if r['source_id']=='early']
    assert row['scope'].get('operation_name')==expected
    if expected is None:
        assert row['operation_alignment']['reason']=='ambiguous_operation'


def test_mismatched_end_cannot_bridge_unaligned_sources(tmp_path):
    a=capture(tmp_path,'a',[marker(1,'A')],at=1.1)
    b=capture(tmp_path,'b',[marker(3,'other','End'),marker(4,'B')],first=2,at=2.1,aligned=False)
    result=analyze(tmp_path,[a,b])
    assert not result['scenario_catalog']['scopes']


def test_ambiguous_stepinfo_cannot_fill_prefix(tmp_path):
    b=capture(tmp_path,'b',[marker(4,'B')],first=2,at=3)
    steps=[dict(side='target',test_case_name='QQ 启动',test_case_execution_id='007',operation_name=name,
                start_us=1000000,end_us=3500000,time_domain='trace',operation_index=i)
           for i,name in enumerate(['A','other'],1)]
    result=analyze(tmp_path,[b],steps)
    assert not result['scenario_catalog']['scopes']


def test_scenario_report_uses_effective_catalog_without_stepinfo(tmp_path):
    from perfsage.vnext import tasks
    from perfsage.vnext.result_store import read_result

    folder=tmp_path/'PerformanceDynamic_DHDoujisu_0010_007'/'hitrace'
    folder.mkdir(parents=True)
    s=capture(folder,'one',[marker(1,'A'),marker(3,'B'),marker(4,'B','End')])
    cfg=_config()
    cfg.update(workers=1,frame_fact_window_ms=200)
    cfg['thresholds']['frame_duration_ms']=33.3
    task=tasks.submit_trace_task(tmp_path/'jobs','scenario',[s['path']],configuration=cfg)
    saved=tasks.execute_task(tmp_path/'jobs',task['run_id'])
    assert saved['status']=='completed',saved
    result=read_result(Path(saved['artifacts']['analysis.json']))
    assert [s['operation_name'] for s in result['effective_operation_scopes']]==['A','B']
    overview=result['overview']
    execution,=overview['operation_execution_coverage']['operation_index_coverage']
    assert execution['test_case_name']=='PerformanceDynamic_DHDoujisu_0010'
    assert execution['test_case_execution_id']=='007'
    assert execution['operation_indices']==[1,2]
    row,=overview['operation_comparison']['rows']
    assert row['atom_scene_operation']=='A' and row['target_count']==1


def test_report_retains_unbound_catalog_entry_without_claiming_trace_coverage(tmp_path,monkeypatch):
    from perfsage.vnext import run_admission, tasks
    from perfsage.vnext.result_store import read_result

    folder=tmp_path/'PerformanceDynamic_DHDoujisu_0010_007'/'hitrace'
    folder.mkdir(parents=True)
    s=capture(folder,'one',[marker(1,'A'),marker(1.8,'C'),marker(3,'C','End')])
    def catalog(run,sources,*args,**kwargs):
        source,=sources
        steps=[dict(side='target',test_case_name='PerformanceDynamic_DHDoujisu_0010',test_case_execution_id='007',
                    operation_name=name,operation_index=index,time_domain='trace',start_us=begin,end_us=end,
                    source_id=source['source_id'],data_directory=source['data_directory'])
               for index,name,begin,end in [(16,'A',1000000,1300000),(17,'B',1300000,1750000),(20,'C',1800000,3000000)]]
        return dict(scopes=steps,jank=[],status=dict(scope_catalog=dict(status='succeeded',records=len(steps))))
    monkeypatch.setattr(run_admission,'collect_local_tools',catalog)
    cfg=_config()
    cfg.update(workers=1,frame_fact_window_ms=200)
    cfg['thresholds']['frame_duration_ms']=33.3
    task=tasks.submit_trace_task(tmp_path/'jobs','scenario',[s['path']],configuration=cfg)
    saved=tasks.execute_task(tmp_path/'jobs',task['run_id'])
    assert saved['status']=='completed',saved
    result=read_result(Path(saved['artifacts']['analysis.json']))
    scopes={s['operation_index']:s for s in result['effective_operation_scopes']}
    assert set(scopes)=={16,17,20}
    assert scopes[17]['operation_name']=='B' and scopes[17]['operation_window_basis']=='stepinfo_unbound'
    assert 'start_us' not in scopes[17] and 'end_us' not in scopes[17]
    assert scopes[17]['marker_evidence']['step']['start_us']==1300000
    assert scopes[20]['operation_name']=='C' and scopes[20]['start_ns']==1800000000
    execution,=result['overview']['operation_execution_coverage']['operation_index_coverage']
    assert execution['operation_indices']==[16,17,20]
    source,=result['sources']
    assert {name for _,_,name in source['report_operations']}=={'A','C'}


def test_unaligned_capture_keeps_its_own_stepinfo(tmp_path):
    a=capture(tmp_path,'first',[marker(1,'A'),marker(3,'A','End')])
    b=capture(tmp_path,'second',[],aligned=False)
    step=dict(side='target',test_case_name='QQ 启动',test_case_execution_id='007',operation_name='external',
              start_us=1500000,end_us=2300000,time_domain='trace',operation_index=1)
    result=analyze(tmp_path,[a,b],[step])
    assert {r['source_id']:r['scope']['operation_name'] for r in result['findings']}=={
        'first':'A','second':'external'}


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_binary_marker_uses_emitter_name_and_not_application_pid(tmp_path,platform):
    from test_sys_native_facts import capture as binary, sw
    path=binary(tmp_path/'markers.sys',[
        (0,'sched_switch',1,sw(0,1)),
        (100,'print',777,dict(buf='B|66666|TestScenarios_Start_id&A&B')),
        (200,'print',777,dict(buf='E')),
        (1000000,'print',1,dict(buf='B|1|Choreographer#doFrame 1')),
        (81000000,'print',1,dict(buf='E')),
        (91000000,'print',777,dict(buf='B|66666|TestScenarios_End_id&A&B')),
        (92000000,'print',777,dict(buf='E')),
        (100000000,'sched_switch',1,sw(1,0,'S'))],
        names={1:'com.example.app',777:'sh'},processes={1:1,777:777})
    source=_source('sys',path,execution_id='007',format='openharmony_sys',platform=platform,
                   sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    result=analyze(tmp_path,[source])
    row,=result['scenario_catalog']['scopes']
    assert row['operation_name']=='A&B'
    assert row['marker_evidence']['start']['tid']==777
