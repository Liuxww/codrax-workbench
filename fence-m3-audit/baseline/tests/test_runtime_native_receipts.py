"""Transport native outcome references without decoding/recomputing analysis."""
from dataclasses import asdict
from io import BytesIO
import json
import pytest
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import ObjectRef,encode
from perfsage.runtime.case_results import validate_case_receipts,NativeReceiptReference
from perfsage.runtime.source_materialization import read_descriptor


def saved(objects):
    raw=encode(dict(schema='native-analysis-unit-result/1',unit_identity='unit')).encode()
    ref=objects.put(BytesIO(raw),schema_version='codrax-native-unit-outcome/1',access_domain='project')
    metadata=dict(schema='native-analysis-unit-reference/1',unit_identity='unit',analysis_fingerprint='fp',
        run_id='run',sha256=ref.checksum,bytes=len(raw),implementation=dict(abi=1,artifact_sha256='a'*64),
        source_identities=[dict(source_id='source',side='target',sha256='b'*64)])
    entry=dict(ref=asdict(ref),batch_id='unit',fingerprint='fp',visibility='internal',native_reference=metadata)
    return entry,ref


def test_native_receipt_restores_only_verified_locator(tmp_path):
    objects=LocalArtifactStore(tmp_path/'objects');entry,ref=saved(objects)
    result=validate_case_receipts(objects,dict(case_receipts=[entry]),'project')
    assert isinstance(result[0],NativeReceiptReference)
    value=result[0].load()
    assert value['sha256']==ref.checksum and value['schema']=='native-analysis-unit-reference/1'
    assert 'facts' not in value and 'analysis' not in value
    assert value['path']==str(objects.local_read_path(ref,access_domain='project'))


@pytest.mark.parametrize('field,value',[('sha256','c'*64),('unit_identity','other'),
    ('analysis_fingerprint','other'),('source_identities',[]),('implementation',None),('path','outside.json')])
def test_native_metadata_tamper_is_rejected(tmp_path,field,value):
    objects=LocalArtifactStore(tmp_path/'objects');entry,_=saved(objects)
    entry['native_reference'][field]=value
    with pytest.raises(ValueError):validate_case_receipts(objects,dict(case_receipts=[entry]),'project')


def test_real_delivery_accepts_native_order_and_preserves_unit_metadata(tmp_path):
    from perfsage.runtime.analysis_child import deliver_assets
    objects=LocalArtifactStore(tmp_path/'objects');entry,ref=saved(objects)
    run=tmp_path/'engine'/'run';root=run/'native-unit-checkpoints';root.mkdir(parents=True)
    outcome=root/'unit.json'
    outcome.write_bytes(objects.local_read_path(ref,access_domain='project').read_bytes())
    (run/'import.json').write_text('{"config":{"workers":2}}',encoding='utf-8')
    (run/'analysis.json').write_text('{"status":"succeeded"}',encoding='utf-8')
    (run/'report.html').write_text('report',encoding='utf-8')
    metadata=dict(entry['native_reference'],path=str(outcome))
    (run/'case-receipts.json').write_text(json.dumps(dict(schema='native-analysis-unit-order/1',
        analysis_fingerprint='fp',implementation=metadata['implementation'],receipts=[metadata])),encoding='utf-8')
    request=objects.put(BytesIO(b'{}'),schema_version='codrax-trace-unit/3',access_domain='project')
    delivered=deliver_assets(objects,request,tmp_path/'engine','run','completed',
        {'analysis.json':str(run/'analysis.json'),'report.html':str(run/'report.html')},2)
    manifest=read_descriptor(objects,delivered,access_domain='project')
    assert manifest['case_receipts'][0]['ref']['schema_version']=='codrax-native-unit-outcome/1'
    restored=validate_case_receipts(objects,manifest,'project')[0].load()
    assert restored['source_identities']==metadata['source_identities']
    assert restored['run_id']=='run' and restored['sha256']==ref.checksum
