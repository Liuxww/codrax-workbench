"""Compact public source metadata from actual production native inventories."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_frame_matching_parity import _trace
from test_native_parallel_1_sources_scopes import _config, _source


def _execute(tmp_path, *, duration=.08, missing=False, provenance=False, grouped=False):
    sources=[]
    for side in ('target', 'baseline'):
        path=tmp_path/(side+'.ftrace')
        if not (missing and side=='target'):
            _trace(path, [(1, 1., duration if side=='target' else .01, ('BusinessPaint',))])
        source=_source(side,path,side=side)
        source['sha256']=hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else 'a'*64
        if grouped:
            source.update(test_case_name='case',test_case_execution_id='001',
                acquisition_group=dict(dataset_id='dataset',selection_id=side+'-A'))
        sources.append(source)
    config=_config('frame_duration');config['frame_platform']='aosp'
    manifest=dict(run_id='source-projection',config=config,sources=sources,metrics=[],
        local_scopes=[],comparison_context={})
    request=_request(manifest,'source-projection','source-projection',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'/source['source_id']))
        for source in sources]
    if provenance:
        request['input_assets'][0].update(archive_member='nested/capture.ftrace',
            adapter_caveats=['evidence_line_numbers_reference_extracted_trace_payload'])
    return native_unit.execute(request)['analysis']


@pytest.mark.parametrize('duration,skipped',[(.08,False),(.01,True)])
def test_source_inventory_includes_normal_frames_without_reanalysis(tmp_path,duration,skipped):
    result=_execute(tmp_path,duration=duration)
    target=next(row for row in result['sources'] if row['side']=='target')
    baseline=next(row for row in result['sources'] if row['side']=='baseline')
    assert target['status']==baseline['status']=='observed'
    assert target['frame_applications']==baseline['frame_applications']==['com.example.app']
    assert baseline['analysis_role']=='baseline_support'
    assert (target.get('root_cause_analysis_skipped')=='target_no_jank') is skipped
    assert (target.get('analysis_skipped')=='target_no_jank') is skipped
    for source in (target,baseline):
        assert source['extractor_backend']==source['scheduler_backend']==source['marker_backend']=='cpp_fact_store'
        assert source['archive_member'] is None
        assert source['adapter_caveats']==[]
        family=source['fact_family_coverage']['families']['functions']
        capability=source['fact_capabilities']['function_intervals']
        assert capability['count']==family['row_count']>0
        assert capability['status']=='observed'
        assert capability['complete']==family['complete']
        assert source['fact_capabilities']['binder_endpoint_pairs']['count'] is None
        assert source['fact_capabilities']['binder_endpoint_pairs']['status']=='unknown'


def test_source_archive_provenance_is_preserved(tmp_path):
    result=_execute(tmp_path,provenance=True)
    target=next(row for row in result['sources'] if row['side']=='target')
    assert target['archive_member']=='nested/capture.ftrace'
    assert target['adapter_caveats']==['evidence_line_numbers_reference_extracted_trace_payload']


def test_unavailable_source_never_acquires_empty_normal_capabilities(tmp_path):
    result=_execute(tmp_path,missing=True)
    target=next(row for row in result['sources'] if row['side']=='target')
    assert target['status']!='observed'
    assert not target.get('analysis_skipped')
    assert not target.get('root_cause_analysis_skipped')
    assert not target.get('frame_applications')
    assert not target.get('fact_capabilities')


def test_physical_execution_identity_is_published_for_source_and_finding(tmp_path):
    result=_execute(tmp_path,grouped=True)
    target=next(row for row in result['sources'] if row['side']=='target')
    baseline=next(row for row in result['sources'] if row['side']=='baseline')
    finding=next(row for row in result['findings'] if row['side']=='target' and row['metric_kind']=='jank')
    assert target['physical_execution_identity']!=baseline['physical_execution_identity']
    assert finding['physical_execution_identity']==target['physical_execution_identity']
    assert finding['result']['physical_execution_identity']==finding['physical_execution_identity']
