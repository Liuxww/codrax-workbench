import pytest
from perfsage.vnext.case_checkpoint import ReceiptReference
from perfsage.vnext.artifact_io import write_json


def test_receipt_reference_retains_only_budget_counters_and_checks_identity(tmp_path):
    path=tmp_path/'case.json'
    checkpoint={'fingerprint':'engine','batch_id':'case',
        'receipt':{'investigation':{'codrax_summary':{'submitted':2,'cache_hits':3,
            'total_target_jank':40,'frames':list(range(10000))},'findings':list(range(10000))}}}
    write_json(path,checkpoint)
    ref=ReceiptReference.from_checkpoint(path,checkpoint)
    assert ref.delegation=={'submitted':2,'cache_hits':3,'total_target_jank':40}
    assert ref.load()==checkpoint['receipt']
    checkpoint['fingerprint']='changed'
    write_json(path,checkpoint)
    with pytest.raises(ValueError,match='identity changed'):ref.load()


def test_receipt_reference_keeps_explicit_admitted_zero_without_fallback(tmp_path):
    checkpoint={'fingerprint':'engine','batch_id':'case','receipt':{'investigation':{
        'codrax_summary':{'admitted':0,'submitted':5,'cache_hits':2}}}}
    ref=ReceiptReference.from_checkpoint(tmp_path/'case.json',checkpoint)
    assert ref.delegation['admitted']==0


def test_indexed_receipt_header_does_not_read_bulk_evidence(tmp_path,monkeypatch):
    from perfsage.vnext.case_checkpoint import write_checkpoint,read_checkpoint_header
    from perfsage.vnext.result_store import ResultReader
    path=tmp_path/'case.json'
    checkpoint=dict(schema='case-checkpoint/1',fingerprint='engine',batch_id='case',reusable=True,
        receipt={'investigation':{'codrax_summary':{'admitted':0,'submitted':5,'total_target_jank':20},
                                  'findings':[{'result':{'functions':[{'name':'work','payload':'x'*1000}]*10}}]*100}})
    write_checkpoint(path,checkpoint)
    original=ResultReader._read_span;spans=[]
    def read(self,stream,span):spans.append(span);return original(self,stream,span)
    monkeypatch.setattr(ResultReader,'_read_span',read)
    header=read_checkpoint_header(path)
    assert header['reusable'] and header['delegation']['admitted']==0
    ref=ReceiptReference.from_header(path,header)
    assert ref.delegation['submitted']==5
    index=ResultReader(path)._record_index()
    assert index['fields']['receipt'] not in spans
    assert ref.load()==checkpoint['receipt']


def test_indexed_receipt_rejects_replaced_identity(tmp_path):
    from perfsage.vnext.case_checkpoint import write_checkpoint,read_checkpoint_header
    path=tmp_path/'case.json'
    checkpoint={'fingerprint':'engine','batch_id':'case','receipt':{'investigation':{'codrax_summary':{}}}}
    write_checkpoint(path,checkpoint)
    ref=ReceiptReference.from_header(path,read_checkpoint_header(path))
    checkpoint['batch_id']='different';write_checkpoint(path,checkpoint)
    with pytest.raises(ValueError,match='identity changed'):ref.load()
