"""Operation catalog qualification and frame assignment through the production ABI."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config,_source
from test_native_frame_report_parity import joint_trace


def execute(tmp_path,sources,operations,*,windowed=False):
    config=_config();config['frame_platform']='guest'
    if windowed:config['frame_fact_window_ms']=500
    manifest=dict(run_id='operation-binding',config=config,sources=sources,metrics=[],
                  local_scopes=operations,comparison_context={})
    request=_request(manifest,'operation-binding','operation-binding',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'/source['source_id']))
                             for source in sources]
    return native_unit.execute(request)


def source(tmp_path,key,second=0,side='target',execution='run1',clock=True):
    directory=tmp_path/side/('播放_'+execution);path=directory/'hitrace'/(key+'.ftrace')
    path.parent.mkdir(parents=True,exist_ok=True)
    joint_trace(path,post_wait=False,render_identity=999)
    capture=datetime(2026,10,16,9,0,second,tzinfo=timezone(timedelta(hours=8)))
    unix_us=int(capture.timestamp())*1_000_000
    desc=_source(key,path,side=side,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                 data_directory=str(directory),case_directory=str(directory),test_case_name='播放',
                 test_case_execution_id=execution,business_identity_required=True)
    if clock:desc['capture_name']='record_trace_202610160900%02d@123-456.sys'%second
    return desc,unix_us


def operation(desc,unix_us,name='点击播放',**extra):
    return dict(side=desc['side'],data_directory=desc['data_directory'],test_case_name='播放',
                test_case_execution_id=desc['test_case_execution_id'],operation_name=name,
                operation_index=1,start_us=unix_us+5_000,end_us=unix_us+200_000,
                time_domain='unix',**extra)




@pytest.mark.parametrize('mutation',['side','execution','directory','foreign_source','clock','ambiguous'])
def test_unmatched_operation_is_explained_and_does_not_erase_known_case(tmp_path,mutation):
    desc,stamp=source(tmp_path,'a',clock=mutation!='clock')
    row=operation(desc,stamp,source_id=desc['source_id']);operations=[row]
    if mutation=='side':row['side']='baseline'
    elif mutation=='execution':row['test_case_execution_id']='wrong'
    elif mutation=='directory':row['data_directory']=str(tmp_path/'wrong')
    elif mutation=='foreign_source':row['source_id']='foreign'
    elif mutation=='ambiguous':operations.append(dict(row,operation_name='另一个操作'))
    analysis=execute(tmp_path,[desc],operations)['analysis']
    assert 'operation_page_enabled' not in analysis
    assert 'operation_frame_observations' not in analysis
    finding=analysis['findings'][0]
    assert finding['scope']['test_case_name']=='播放'
    assert not finding['scope'].get('operation_name')
    expected='clock_anchor_unavailable' if mutation=='clock' else \
             'ambiguous_operation' if mutation=='ambiguous' else 'operation_source_mismatch'
    assert finding['operation_alignment']['reason']==expected
    assert finding['scope']['operation_binding_reason']==expected


@pytest.mark.parametrize('side',['target','baseline'])
@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('start_us,end_us,matched',[
    (1_000_000,1_050_000,True),  # Start included; frame ends after the operation.
    (990_000,1_000_000,False),   # End excluded.
    (1_000_001,1_050_000,False), # Frame starts before the operation.
])
def test_operation_contains_frame_start_only(tmp_path,side,windowed,start_us,end_us,matched):
    desc,stamp=source(tmp_path,'a',side=side)
    row=operation(desc,stamp)
    row.update(start_us=start_us,end_us=end_us,time_domain='trace')
    analysis=execute(tmp_path,[desc],[row],windowed=windowed)['analysis']
    finding=next(row for row in analysis['findings'] if row.get('metric_kind')=='jank')
    assert finding['start_ns']==1_000_000_000
    if matched:assert finding['end_ns']>end_us*1000
    assert finding['operation_alignment']['status']==('matched' if matched else 'unmatched')
    assert finding['scope'].get('operation_name')==('点击播放' if matched else None)
    if not matched:
        assert finding['operation_alignment']['reason']=='frame_outside_operation_intervals'


@pytest.mark.parametrize('side',['target','baseline'])
def test_unix_operation_allows_frame_to_finish_after_operation(tmp_path,side):
    desc,stamp=source(tmp_path,'a',side=side)
    row=operation(desc,stamp)
    row['end_us']=stamp+50_000
    finding=execute(tmp_path,[desc],[row])['analysis']['findings'][0]
    assert finding['operation_alignment']['status']=='matched'
    assert finding['scope']['operation_name']=='点击播放'


@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('original_name',[False,True])
def test_ftrace_underscore_filename_binds_unix_operations(tmp_path,windowed,original_name):
    from pathlib import Path
    desc,_=source(tmp_path,'underscore',clock=False)
    name='record_20260920205235_device.ftrace'
    if original_name:
        # The prepared local path may be opaque; the original name is frozen.
        desc['capture_name']=name
    else:
        path=Path(desc['path']);renamed=path.with_name(name);path.rename(renamed)
        desc['path']=str(renamed)
    stamp=int(datetime(2026,9,20,20,52,35,tzinfo=timezone(timedelta(hours=8))).timestamp())*1000000
    finding=execute(tmp_path,[desc],[operation(desc,stamp)],windowed=windowed)['analysis']['findings'][0]
    assert finding['operation_alignment']['status']=='matched'
    assert finding['scope']['operation_name']=='点击播放'


@pytest.mark.parametrize('name',[
    'record_20260920205235_device.FTRACE',
    'record_20261016090000@20260920205235.ftrace',
    'record_20260920205235_device.sys',
    'record_20260230205235_device.ftrace',
    'record_20260920245235_device.ftrace',
    'record_20260920205235_20260920205236_device.ftrace',
    'record_120260920205235_device.ftrace',
    'record_20260920205235.ftrace',
    '20260920205235_device.ftrace',
    'record@20260920205235_device.ftrace',
])
def test_native_filename_clock_agrees_with_python_and_rejects_ambiguity(tmp_path,name):
    from perfsage.trace_clock import filename_capture_time
    desc,stamp=source(tmp_path,'clock-parity',clock=False)
    desc['capture_name']=name
    analysis=execute(tmp_path,[desc],[operation(desc,stamp)])['analysis']
    clock=analysis['fragment_inventory']['sources'][0]['identity']['clock_alignment']
    capture=filename_capture_time(name)
    assert clock['capture']==capture
    assert clock['status']==('aligned' if capture else 'wall_clock_anchor_missing')
    if capture is None:
        assert analysis['findings'][0]['operation_alignment']['reason']=='clock_anchor_unavailable'


def test_operation_tie_uses_latest_start_like_python_and_deduplicates_records(tmp_path):
    desc,stamp=source(tmp_path,'a')
    old=operation(desc,stamp,source_id='a')
    newer=dict(old,start_us=old['start_us']+1000,end_us=old['end_us']+1000,operation_name='更近的操作')
    analysis=execute(tmp_path,[desc],[old,newer,deepcopy(newer)])['analysis']
    assert analysis['findings'][0]['operation_alignment']['status']=='matched'
    assert analysis['findings'][0]['scope']['operation_name']=='更近的操作'
    assert 'operation_frame_inventory' not in analysis


def test_shorter_operation_wins_even_when_frame_finishes_in_next_operation(tmp_path):
    desc,stamp=source(tmp_path,'a')
    outer=operation(desc,stamp)
    outer.update(start_us=990_000,end_us=1_200_000,time_domain='trace')
    short=dict(outer,operation_name='短操作',operation_index=2,start_us=1_000_000,end_us=1_050_000)
    following=dict(outer,operation_name='后续操作',operation_index=3,start_us=1_050_000,end_us=1_200_000)
    finding=execute(tmp_path,[desc],[outer,short,following])['analysis']['findings'][0]
    assert finding['operation_alignment']['status']=='matched'
    assert finding['scope']['operation_name']=='短操作'


def test_opaque_acquired_path_reuses_existing_python_directory_identity(tmp_path):
    from perfsage.vnext.engine import create_run
    import json
    acquired=tmp_path/'acquired';acquired.mkdir()
    path=joint_trace(acquired/'opaque.ftrace',post_wait=False,render_identity=999)
    config=_config();config['frame_platform']='guest'
    case=tmp_path/'original'/'播放_run17'
    config['source_contexts']={str(path.resolve()):dict(case_directory=str(case),
        data_directory=str(tmp_path/'acquired'),business_identity_required=True,operation_files=[])}
    run=create_run([str(path)],tmp_path/'workspace',analysis_config=config,workers=1)
    desc=json.loads((run/'import.json').read_text(encoding='utf-8'))['sources'][0]
    assert desc['test_case_name']=='播放'
    assert desc['test_case_execution_id']=='run17'


@pytest.mark.parametrize("conflicting",[False,True])
def test_operation_type_conflicts_preserve_ambiguity_without_changing_business_identity(tmp_path,conflicting):
    desc,stamp=source(tmp_path,'type-conflict')
    first=operation(desc,stamp,source_id=desc['source_id'],operation_type='tap')
    second=dict(first,operation_type='swipe' if conflicting else 'tap')
    records=[first,second]
    analysis=execute(tmp_path,[desc],records)['analysis']
    rows=analysis['findings']
    expected_reason='ambiguous_operation' if conflicting else 'matched'
    assert all(row['operation_alignment']['reason']==expected_reason for row in rows)
    assert 'operation_frame_inventory' not in analysis
    if conflicting:
        assert all(not row['scope'].get('operation_name') for row in rows)
        assert all(row['scope']['test_case_name']=='播放' for row in rows)
    else:
        assert rows[0]['scope']['operation_type']=='tap'


def test_capture_local_operation_ids_do_not_split_complete_cross_version_business_identity(tmp_path):
    target,stamp=source(tmp_path,'target-id')
    baseline,base_stamp=source(tmp_path,'baseline-id',side='baseline')
    records=[operation(target,stamp,source_id=target['source_id'],operation_id='target-record-17'),
             operation(baseline,base_stamp,source_id=baseline['source_id'],operation_id='baseline-record-92')]
    from perfsage.vnext.target_admission import operation_key
    assert operation_key(records[0])==operation_key(records[1])
    analysis=execute(tmp_path,[target,baseline],records)['analysis']
    assert all(row['operation_alignment']['status']=='matched' for row in analysis['findings'])
    matching=analysis['comparison_contract']['frame_matching']
    assert matching['counts']==dict(baseline_jank=1,baseline_normal=0,unmatched=0)
    references=matching['baseline_references']
    assert len(references)==1 and references[0]['source_id']==baseline['source_id']
    assert 'operation_frame_inventory' not in analysis


def test_directory_catalog_applies_to_all_captures_and_execution_ids_and_keeps_all_sources(tmp_path,monkeypatch):
    pairs=[source(tmp_path,'a',0),source(tmp_path,'b',10),source(tmp_path,'c',20,execution='run2'),
           source(tmp_path,'d',30,side='baseline'),source(tmp_path,'e',40,side='baseline')]
    sources=[desc for desc,_ in pairs];operations=[operation(desc,stamp) for desc,stamp in pairs]
    result=execute(tmp_path,sources,operations);analysis=result['analysis']
    observations=analysis['findings']
    assert {row['source_id'] for row in observations}=={row['source_id'] for row in sources}
    assert all(row['scope']['operation_name']==operations[0]['operation_name'] for row in observations)
    assert all(row['scope']['test_case_name']=='播放' for row in analysis['findings'])
    assert all(row['scope']['operation_name']=='点击播放' for row in analysis['findings'])
    assert all(row['operation_alignment']['status']=='matched' for row in analysis['findings'])
    targets=[row for row in analysis['findings'] if row['side']=='target' and
             row['scope']['test_case_execution_id']=='run1']
    assert targets
    by_id={row['observation_id']:row for row in analysis['findings']}
    for target in targets:
        # The old frame matcher chooses one measured physical reference. An
        # operation cohort is the candidate population, not a second measured
        # reference contributing to this frame's state/function difference.
        reference_ids=target['comparison']['baseline_observation_ids']
        assert len(reference_ids)==1
        reference=by_id[reference_ids[0]]
        assert reference['side']=='baseline'
        assert reference['source_id'] in {'d','e'}
        assert reference['scope']['test_case_execution_id']=='run1'
        assert target['comparison']['frame_match']['baseline_observation_id']==reference_ids[0]
    baseline_rows=[row for row in observations if row['side']=='baseline']
    assert {row['source_id'] for row in baseline_rows}=={'d','e'}
    assert len({tuple(row.get(k) for k in ('source_id','thread_id','start_ns','end_ns')) for row in baseline_rows})==2
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.legacy_report_adapter import adapt
    projected=trace_result(analysis,dict(run_id='operation-binding',sources=sources,config=_config(),
                                       metrics=[],local_scopes=operations,comparison_context={}))
    def reject_python_analysis(*args,**kwargs):
        raise AssertionError('Native operation reporting must not rerun Python analysis')
    with monkeypatch.context() as guard:
        guard.setattr(native_unit,'execute',reject_python_analysis)
        guard.setattr(native_unit,'reduce',reject_python_analysis)
        report=adapt(projected)
    assert len(report['frame']['items'])==3
    assert all(row['test_scene_name']=='播放' and row['atom_scene_operation']=='点击播放'
               for row in report['frame']['items'])
    restored=execute(tmp_path,sources,operations)
    def binding_snapshot(rows):
        fields=('source_id','observation_id','side','thread_id','start_ns','end_ns','metric_kind','scope','operation_alignment')
        return [(tuple(row.get(key) for key in fields),
                 [(h.get('mechanism'),h.get('status')) for h in row.get('hypotheses',[])]) for row in rows]
    assert binding_snapshot(restored['analysis']['findings'])==binding_snapshot(observations)
