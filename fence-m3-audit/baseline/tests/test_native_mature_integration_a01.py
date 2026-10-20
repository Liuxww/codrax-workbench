"""A01 integration-only tests; production execute/save/reduce, no fallback."""
import copy
from contextlib import nullcontext
import json
import pytest
from perfsage import native_unit
from perfsage.vnext.native_checkpoints import _save_outcome
from test_native_work_evidence_u02 import request


def reduced(tmp_path, requests):
    references=[]
    for index,value in enumerate(requests):
        outcome=native_unit.execute(value)
        references.append(_save_outcome(tmp_path/('receipt-'+str(index)),value,outcome,nullcontext,lambda:False))
    sources=[source for value in requests for source in value['manifest']['sources']]
    frozen=dict(manifest=dict(requests[0]['manifest'],sources=sources),kind='trace',
        analysis_fingerprint=requests[0]['analysis_fingerprint'],implementation=native_unit.implementation_identity())
    return native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=references,frozen_input=frozen))


def test_global_rejects_same_source_owned_by_different_units(tmp_path):
    first=request(tmp_path)
    second=copy.deepcopy(first);second['unit_identity']='u02-second-unit'
    with pytest.raises(native_unit.NativeUnitRejected,match='source.*unit|unit.*source'):
        reduced(tmp_path,[first,second])


def test_distinct_source_units_preserve_global_observation_counts(tmp_path):
    values=[]
    for i in range(2):
        directory=tmp_path/str(i);directory.mkdir();value=request(directory)
        value['unit_identity']='u02-unit-'+str(i)
        for container in ('input_assets',):
            for source in value[container]:source['source_id']='source-'+str(i)
        for source in value['manifest']['sources']:source['source_id']='source-'+str(i)
        values.append(value)
    result=reduced(tmp_path,values)
    assert result['analysis_depth_summary']['counts']['eligible']==2
    assert len(result['analysis_depth_summary']['unit_summaries'])==2
    assert result['work_evidence_summary']['storage']=='immutable_unit_receipts'
    assert 'segments' not in result['work_evidence_summary']


def test_actual_summary_pair_is_bounded_and_missing_population_stays_unknown(tmp_path):
    outcome=native_unit.execute(request(tmp_path,unknown=True,many=300))
    pair={name:outcome['analysis'][name] for name in ('analysis_depth_summary','work_evidence_summary')}
    assert len(json.dumps(pair,separators=(',',':'),ensure_ascii=False).encode())<=1024*1024
    depth=pair['analysis_depth_summary']
    assert depth['complete'] is False
    if depth['population_coverage']['status']!='complete':
        assert depth['counts'] is None
        assert depth['count_lower_bounds']['supported'] is None


@pytest.mark.parametrize('shape',['empty_array','null','scalar'])
def test_explicit_malformed_comparison_wrapper_is_rejected(tmp_path,shape):
    value=request(tmp_path)
    value['manifest']['manifest']={'empty_array':[],'null':None,'scalar':'invalid'}[shape]
    with pytest.raises(native_unit.NativeUnitRejected,match='comparison manifest must be an object'):
        native_unit.execute(value)


def test_direct_and_wrapped_history_preserve_all_except_two_known_mode_audit_leaves(tmp_path):
    from perfsage.vnext.catalog import Catalog
    from perfsage.vnext.history_snapshots import freeze_history,frozen_history_catalog
    selected=['published-history']
    catalog=Catalog(tmp_path/'catalog.sqlite');catalog.create(selected[0],{},'{}')
    catalog.stage(selected[0],'analyze','succeeded','registered-analysis')
    catalog.stage(selected[0],'complete','succeeded','registered-report')
    history=tmp_path/'history';history.mkdir()
    freeze_history(history,'u02-fingerprint',selected,catalog.selected_problem_revisions,nullcontext,
        result_refs={selected[0]:None},read_revision_catalog=catalog.selected_problem_revision_snapshot)
    value=request(tmp_path)
    value['manifest']['config']['history_runs']=selected
    value['manifest']['selected_history']=[]
    value['manifest']['selected_history_catalog']=frozen_history_catalog(history)
    for source in value['input_assets']:source.pop('cache_directory',None)
    wrapped=copy.deepcopy(value);wrapped['manifest']['manifest']=copy.deepcopy(value['manifest'])
    direct_result=native_unit.execute(value);wrapped_result=native_unit.execute(wrapped)
    assert direct_result['analysis']['history_reviews']['status']=='checked'
    # This older operation consumer still reads mode from a nested config.
    # Assert the ENTIRE difference, rather than dropping either large object.
    def full_diff(left,right,path=''):
        if type(left) is not type(right):return [(path,left,right)]
        if isinstance(left,dict):
            result=[]
            for name in sorted(set(left)|set(right)):
                child=path+'/'+name
                if name not in left or name not in right:result.append((child,left.get(name),right.get(name)))
                else:result.extend(full_diff(left[name],right[name],child))
            return result
        if isinstance(left,list):
            if len(left)!=len(right):return [(path+'/length',len(left),len(right))]
            return [item for i,(a,b) in enumerate(zip(left,right)) for item in full_diff(a,b,path+'/'+str(i))]
        return [] if left==right else [(path,left,right)]
    expected=[('/operation_frame_inventory/operation_frame_observations/mode','native','frame_duration'),
              ('/operation_frame_observations/mode','native','frame_duration')]
    assert full_diff(direct_result['analysis'],wrapped_result['analysis'])==expected
    assert full_diff(direct_result['receipt'],wrapped_result['receipt'])==[
        ('/payload'+path,a,b) for path,a,b in expected]

