"""Startup evidence must retain its source while later sources are scanned."""
from copy import deepcopy
import hashlib
import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_r13_startup_evidence import raw


@pytest.mark.parametrize('workers', [1, 4])
def test_startup_evidence_survives_source_eviction_and_verified_recovery(tmp_path, workers):
    sources=[]
    for index in range(8):
        path=raw(tmp_path/('startup-%d.ftrace' % index))
        with path.open('a',encoding='utf-8') as stream:
            stream.write('\n# distinct physical source %d\n' % index)
        sources.append(_source('startup-%d' % index,path,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    config=_config(startup=dict(application='com.example.app',synthetic=False,stop_at_first_frame=True))
    manifest=dict(run_id='startup-source-lease',config=config,sources=sources,
                  metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'startup-source-lease','startup-source-lease',
                     native_unit.implementation_identity(),kind='startup')
    request.update(execution_slots=workers,input_assets=[dict(source,
        cache_directory=str(tmp_path/'facts'/source['source_id'])) for source in sources])
    before=deepcopy(request)
    original=native_unit.execute(request)
    assert request==before
    rows=original['analysis']['startup_calculations']['startups']
    assert {row['source_id'] for row in rows}=={source['source_id'] for source in sources}
    retained=[row for row in rows if 'startup_evidence' in row]
    summary=original['analysis']['startup_calculations']['startup_evidence_summary']
    assert 0<len(retained)<len(rows)
    assert summary['retained']==len(retained)
    assert summary['omitted']==len(rows)-len(retained) and summary['budget_limited'] is True
    for row in retained:
        evidence=row['startup_evidence']
        assert evidence['pre_main']['status']=='observed'
        assert evidence['pre_main']['entries'][0][0]=='ActivityThreadMain'
        assert evidence['launch_measurement']['outcome']=='completed-cold'
    # Visit retained sources first so subsequent admissions exceed the four
    # resident slots before their startup evidence is read.
    retained_ids={row['source_id'] for row in retained}
    ordered=sorted(sources,key=lambda source:source['source_id'] not in retained_ids)
    manifest=dict(manifest,sources=ordered)
    request=_request(manifest,'startup-source-lease','startup-source-lease',
                     native_unit.implementation_identity(),kind='startup')
    request.update(execution_slots=workers,input_assets=deepcopy(original['continuation']['assets']))
    reordered=native_unit.execute(request)
    reordered_rows=reordered['analysis']['startup_calculations']['startups']
    assert len(reordered_rows)==len(rows)
    indices={source['source_id']:index for index,source in enumerate(ordered)}
    for initial,current in zip(rows,reordered_rows):
        expected=dict(initial,observation=dict(initial['observation'],
            source_index=indices[initial['source_id']]))
        assert current==expected
    assert reordered['analysis']['startup_calculations']['startup_evidence_summary']==summary
    recovered=dict(request,input_assets=deepcopy(reordered['continuation']['assets']))
    replay=native_unit.execute(recovered)
    for key in ('startups','startup_evidence_summary'):
        assert replay['analysis']['startup_calculations'][key]==reordered['analysis']['startup_calculations'][key]
