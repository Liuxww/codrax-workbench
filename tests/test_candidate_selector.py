import pytest
from perfsage.candidate_selector import CandidateSelector


class Model:
    def __init__(self,result): self.result=result; self.calls=0
    def generate_json(self,messages):
        self.calls+=1
        return self.result


def test_valid_selection_uses_existing_json_client():
    model=Model({'selected_step':'b'})
    assert CandidateSelector(model)({'observation':'wait'},[{'id':'a'},{'id':'b'}])=='b'
    assert model.calls==1


def test_invented_step_and_extra_root_cause_rejected():
    for result in ({'selected_step':'invented'},{'selected_step':'a','cause':'claimed'}):
        with pytest.raises(ValueError): CandidateSelector(Model(result))({},[{'id':'a'},{'id':'b'}])


def test_clear_path_does_not_reach_model_and_large_payload_not_sent():
    model=Model({'selected_step':'a'})
    with pytest.raises(ValueError): CandidateSelector(model)({},[{'id':'a'}])
    with pytest.raises(ValueError): CandidateSelector(model,max_evidence_chars=10)({},[{'id':'a'},{'id':'b'}])
    assert model.calls==0


def test_abstention_allowed():
    assert CandidateSelector(Model({'selected_step':None}))({},[{'id':'a'},{'id':'b'}]) is None
