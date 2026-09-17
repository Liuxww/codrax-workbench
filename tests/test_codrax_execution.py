import pytest
from perfsage.analysis_state import AnalysisState
from perfsage.codrax_execution import CodraxFrameHandler


def test_validation_retry_reuses_raw_call(tmp_path):
    calls=[]; validations=[]
    def analyze(plan,row): calls.append(1); return {'raw_claim':'untrusted'}
    def validate(raw,plan,row):
        validations.append(1)
        if len(validations)==1: raise RuntimeError('validation unavailable')
        return dict(frame_key=plan['frame_key'],status='phenomenon',root_causes=[],evidence=[],summary='未能确认根因')
    handler=CodraxFrameHandler(AnalysisState(tmp_path/'s.db','test'),analyze,validate)
    with pytest.raises(RuntimeError): handler({'frame_key':'a'},{})
    result=handler({'frame_key':'a'},{})
    assert len(calls)==1 and len(validations)==2
    assert result['status']=='phenomenon' and result['root_causes']==[]


def test_wrong_frame_postvalidation_is_rejected(tmp_path):
    handler=CodraxFrameHandler(AnalysisState(tmp_path/'s.db','test'),lambda *_:'raw',
        lambda *_:dict(frame_key='wrong',status='explained',root_causes=['x'],evidence=['y']))
    with pytest.raises(ValueError,match='frame_key'):handler({'frame_key':'a'},{})


def test_validator_upgrade_reuses_raw_but_reruns_validation(tmp_path):
    calls=[]; validations=[]
    def analyze(*_):calls.append(1);return 'raw'
    def validate(raw,plan,row):
        validations.append(1)
        return dict(frame_key=plan['frame_key'],status='explained',root_causes=['confirmed'],evidence=['measured'])
    state=AnalysisState(tmp_path/'s.db','test')
    for version in ['1','1','2']:
        CodraxFrameHandler(state,analyze,validate,validation_version=version)({'frame_key':'a'},{})
    assert len(calls)==1 and len(validations)==2
