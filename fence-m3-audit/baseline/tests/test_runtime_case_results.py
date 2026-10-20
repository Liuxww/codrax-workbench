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
