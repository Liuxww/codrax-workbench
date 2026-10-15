from dataclasses import asdict
from io import BytesIO
import pytest
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.case_results import validate_case_receipts


@pytest.mark.parametrize('problem',['missing','foreign','visibility','identity'])
def test_invalid_case_receipt_is_not_accepted(tmp_path,problem):
    objects=LocalArtifactStore(tmp_path/'objects')
    ref=objects.put(BytesIO(b'{}'),schema_version='codrax-case-receipt/1',access_domain='foreign' if problem=='foreign' else 'project')
    value=dict(case_receipts=[dict(ref=asdict(ref),batch_id='batch',fingerprint='frozen',visibility='report' if problem=='visibility' else 'internal')])
    if problem=='missing':objects._path(ref).unlink()
    with pytest.raises((ValueError,PermissionError,FileNotFoundError,KeyError)):
        validate_case_receipts(objects,value,'project')


def test_receipt_header_must_match_committed_manifest(tmp_path):
    from perfsage.vnext.case_checkpoint import write_checkpoint
    objects=LocalArtifactStore(tmp_path/'objects')
    path=tmp_path/'receipt.json'
    checkpoint=dict(schema='case-checkpoint/1',batch_id='batch',fingerprint='frozen',reusable=True,
        receipt=dict(investigation=dict(codrax_summary={})))
    write_checkpoint(path,checkpoint)
    with path.open('rb') as stream:ref=objects.put(stream,schema_version='codrax-case-receipt/1',access_domain='project')
    value=dict(case_receipts=[dict(ref=asdict(ref),batch_id='batch',fingerprint='frozen',visibility='internal')])
    reference=validate_case_receipts(objects,value,'project')[0]
    assert reference.load()==checkpoint['receipt']
    value['case_receipts'][0]['fingerprint']='other'
    with pytest.raises(ValueError,match='identity'):validate_case_receipts(objects,value,'project')
