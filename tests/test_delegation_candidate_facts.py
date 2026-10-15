"""Controlled delegation discovery shares the live policy without model IO."""
from copy import deepcopy
import pytest
from perfsage.vnext import codrax_runner as runner
from test_vnext_codrax import eligibility_finding


def test_disabled_model_still_records_same_semantic_candidate_audits(monkeypatch):
    config={'enabled':False,'max_deterministic_explained_ratio':.3,'min_residual_duration_ms':5}
    rows=[dict(eligibility_finding(10_000_000),observation_id='eligible'),
          dict(eligibility_finding(40_000_000),observation_id='explained'),
          dict(eligibility_finding(depth='shallow'),observation_id='shallow')]
    before=deepcopy(rows)
    def forbidden(*args,**kwargs):raise AssertionError('discovery must not perform model or source IO')
    monkeypatch.setattr(runner,'_execute',forbidden);monkeypatch.setattr(runner,'_stage_codrax_text_source',forbidden)
    value=runner.delegation_candidate_facts(rows,config)
    policy=runner.validate_config(config)
    assert [row['audit'] for row in value['records']]==[runner._delegation_eligibility(row,policy) for row in rows]
    assert [row['audit']['eligible'] for row in value['records']]==[True,False,False]
    assert value['source_readiness']=='requires_source_validation'
    assert rows==before and runner.validate_candidate_facts(value)==value


def test_baseline_is_not_a_delegation_candidate():
    row=dict(eligibility_finding(),side='baseline')
    assert runner.delegation_candidate_facts([row],{})['records']==[]


def test_discovery_does_not_resolve_optional_executable_paths(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('discovery must not inspect executable paths')
    monkeypatch.setattr(runner.Path,'resolve',forbidden)
    value=runner.delegation_candidate_facts([eligibility_finding()],{
        'enabled':True,'executables':[{'path':'unavailable-cli'}]})
    assert value['records'][0]['audit']['eligible']


def test_large_candidate_metadata_is_unavailable_not_empty_success():
    row=dict(eligibility_finding(),observation_id='x'*(7*1024*1024))
    value=runner.delegation_candidate_facts([row],{})
    assert value['status']=='unavailable' and value['records'] is None
    assert runner.validate_candidate_facts(value)==value


def test_candidate_identity_duplicates_are_rejected():
    value=runner.delegation_candidate_facts([eligibility_finding()],{})
    value['records']*=2
    with pytest.raises(ValueError,match='duplicate'):runner.validate_candidate_facts(value)


def test_resume_header_does_not_decode_candidate_metadata(tmp_path,monkeypatch):
    from perfsage.vnext.case_checkpoint import write_checkpoint,read_checkpoint_header
    from perfsage.vnext.result_store import ResultReader
    from test_case_population import checkpoint
    value=checkpoint();value['candidate_facts']=runner.delegation_candidate_facts([eligibility_finding()],{})
    path=tmp_path/'case.json';write_checkpoint(path,value)
    original=ResultReader.read
    def selected(self,keys=None):
        assert keys is not None and 'candidate_facts' not in keys and 'receipt' not in keys
        return original(self,keys)
    monkeypatch.setattr(ResultReader,'read',selected)
    header=read_checkpoint_header(path,include_metadata=False)
    assert header['fingerprint']=='frozen' and 'candidate_facts' not in header
