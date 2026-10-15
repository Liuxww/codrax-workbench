"""Population facts survive a disabled model without changing old delegation."""
from copy import deepcopy
import pytest
from perfsage.vnext.case_population import measure,validate
from perfsage.vnext.case_checkpoint import checkpoint_header,write_checkpoint,read_checkpoint_header,ReceiptReference


def checkpoint():
    return dict(schema='case-checkpoint/1',fingerprint='frozen',batch_id='batch',reusable=True,
        receipt=dict(investigation=dict(codrax_summary={'enabled':False}),facts=dict(
            sources=[dict(source_id='target',side='target',sha256='0'*64,status='observed'),
                     dict(source_id='baseline',side='baseline',sha256='1'*64,status='not_analyzed')],
            metrics=[dict(side='target',metric_kind='jank',count=7),
                     dict(side='target',metric_kind='jank_control',count=100),
                     dict(side='baseline',metric_kind='jank',count=10)])))


def test_population_is_independent_from_model_and_legacy_budget():
    value=checkpoint();original=deepcopy(value)
    header=checkpoint_header(value)
    assert header['delegation']['total_target_jank']==0
    assert header['model_population']['target_jank']==7
    assert header['model_population']['complete'] is True
    assert header['model_population']['target_sources']==[['target','0'*64]]
    assert value==original


@pytest.mark.parametrize('status,skipped,detection,complete',[
    ('observed','target_no_jank','complete',True),('observed',None,'unconfirmed',False),
    ('unsupported',None,None,False),('failed',None,None,False)])
def test_measured_zero_is_not_confused_with_unmeasured(status,skipped,detection,complete):
    facts=checkpoint()['receipt']['facts'];facts['metrics']=[]
    facts['sources'][0].update(status=status,analysis_skipped=skipped,target_detection_status=detection)
    result=measure(facts)
    assert result['target_jank']==0 and result['complete']==complete
    assert result['unmeasured_source_ids']==([] if complete else ['target'])


def test_new_population_header_is_read_without_loading_large_receipt(tmp_path,monkeypatch):
    path=tmp_path/'receipt.json';value=checkpoint();write_checkpoint(path,value)
    from perfsage.vnext.result_store import ResultReader
    original=ResultReader.read
    def bounded(self,keys=None):
        assert keys is not None and 'receipt' not in keys
        return original(self,keys)
    monkeypatch.setattr(ResultReader,'read',bounded)
    header=read_checkpoint_header(path)
    assert header['model_population']['target_jank']==7
    reference=ReceiptReference.from_header(path,header)
    header['model_population']['target_sources'][0][0]='changed'
    assert reference.model_population['target_sources'][0][0]=='target'


def test_missing_historical_measurement_is_unknown_not_zero(tmp_path):
    value=checkpoint();value['receipt'].pop('facts')
    path=tmp_path/'legacy.json';write_checkpoint(path,value)
    reference=ReceiptReference.from_header(path,read_checkpoint_header(path))
    assert reference.model_population is None


def test_malformed_population_cannot_claim_complete():
    population=measure(checkpoint()['receipt']['facts'])
    population.update(unmeasured_source_ids=['target'])
    with pytest.raises(ValueError,match='completeness'):validate(population)
    population['complete']=False;population['target_jank']=-1
    with pytest.raises(ValueError,match='count'):validate(population)
