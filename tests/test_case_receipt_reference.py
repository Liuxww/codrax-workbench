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
