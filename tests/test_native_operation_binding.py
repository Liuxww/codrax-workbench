"""Operation catalog qualification and frame assignment through the production ABI."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.local_tools import apply_scopes
from test_native_parallel_1_sources_scopes import _config,_source
from test_native_frame_report_parity import joint_trace


def execute(tmp_path,sources,operations):
    config=_config();config['frame_platform']='guest'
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




@pytest.mark.parametrize('mutation',['side','execution','directory','foreign_source','clock','boundary','ambiguous'])
def test_unmatched_operation_is_explained_and_does_not_erase_known_case(tmp_path,mutation):
    desc,stamp=source(tmp_path,'a',clock=mutation!='clock')
    row=operation(desc,stamp,source_id=desc['source_id']);operations=[row]
    if mutation=='side':row['side']='baseline'
    elif mutation=='execution':row['test_case_execution_id']='wrong'
    elif mutation=='directory':row['data_directory']=str(tmp_path/'wrong')
    elif mutation=='foreign_source':row['source_id']='foreign'
    elif mutation=='boundary':row['end_us']=stamp+50_000
    elif mutation=='ambiguous':operations.append(dict(row,operation_name='另一个操作'))
    analysis=execute(tmp_path,[desc],operations)['analysis']
    observations=analysis['operation_frame_observations']
    assert observations['unscoped']==1
    finding=analysis['findings'][0]
    assert finding['scope']['test_case_name']=='播放'
    assert not finding['scope'].get('operation_name')
    expected='clock_anchor_unavailable' if mutation=='clock' else 'frame_crosses_operation_boundary' if mutation=='boundary' else \
             'ambiguous_operation' if mutation=='ambiguous' else 'operation_source_mismatch'
    assert finding['operation_alignment']['reason']==expected
    assert observations['alignment'][0]['reasons']=={expected:1}


def test_operation_tie_uses_latest_start_like_python_and_deduplicates_records(tmp_path):
    desc,stamp=source(tmp_path,'a')
    old=operation(desc,stamp,source_id='a')
    newer=dict(old,start_us=old['start_us']+1000,end_us=old['end_us']+1000,operation_name='更近的操作')
    analysis=execute(tmp_path,[desc],[old,newer,deepcopy(newer)])['analysis']
    assert analysis['operation_frame_observations']['unscoped']==0
    assert analysis['findings'][0]['scope']['operation_name']=='更近的操作'
    assert analysis['operation_frame_inventory']['operation_count']==2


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
def test_operation_type_conflicts_match_python_ambiguity_without_changing_business_identity(tmp_path,conflicting):
    desc,stamp=source(tmp_path,'type-conflict')
    first=operation(desc,stamp,source_id=desc['source_id'],operation_type='tap')
    second=dict(first,operation_type='swipe' if conflicting else 'tap')
    records=[first,second]
    analysis=execute(tmp_path,[desc],records)['analysis']
    rows=analysis['operation_frame_observations']['rows']
    oracle=deepcopy(rows)
    for row in oracle:row.pop('scope',None)
    apply_scopes(oracle,analysis['sources'],records)
    assert [row['operation_alignment']['reason'] for row in rows]==[
        row['operation_alignment']['reason'] for row in oracle]
    assert analysis['operation_frame_inventory']['operation_count']==(2 if conflicting else 1)
    if conflicting:
        assert analysis['operation_frame_observations']['unscoped']==1
        assert all(not row['scope'].get('operation_name') for row in rows)
        assert all(row['scope']['test_case_name']=='播放' for row in rows)
    else:
        assert analysis['operation_frame_observations']['unscoped']==0
        assert rows[0]['scope']['operation_type']=='tap'


def test_capture_local_operation_ids_do_not_split_complete_cross_version_business_identity(tmp_path):
    target,stamp=source(tmp_path,'target-id')
    baseline,base_stamp=source(tmp_path,'baseline-id',side='baseline')
    records=[operation(target,stamp,source_id=target['source_id'],operation_id='target-record-17'),
             operation(baseline,base_stamp,source_id=baseline['source_id'],operation_id='baseline-record-92')]
    from perfsage.vnext.target_admission import operation_key
    assert operation_key(records[0])==operation_key(records[1])
    analysis=execute(tmp_path,[target,baseline],records)['analysis']
    assert analysis['operation_frame_observations']['unscoped']==0
    matching=analysis['comparison_contract']['frame_matching']
    assert matching['counts']==dict(baseline_jank=1,baseline_normal=0,unmatched=0)
    references=matching['baseline_references']
    assert len(references)==1 and references[0]['source_id']==baseline['source_id']
    keys={row['operation_id'] for row in analysis['operation_frame_inventory']['operations']}
    assert len(keys)==1
