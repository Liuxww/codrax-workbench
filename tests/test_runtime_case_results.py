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


@pytest.mark.parametrize('problem',[None,'duplicate','domain','mixed','empty'])
def test_reference_index_is_ordered_bounded_and_isolated(tmp_path,problem):
    from perfsage.vnext.case_checkpoint import write_checkpoint
    from perfsage.runtime.contracts import encode
    objects=LocalArtifactStore(tmp_path/'objects');entries=[]
    for identity in ('z-last-name','a-first-name'):
        path=tmp_path/(identity+'.json')
        write_checkpoint(path,dict(schema='case-checkpoint/1',batch_id=identity,fingerprint='frozen',reusable=True,
            receipt=dict(investigation=dict(codrax_summary={}))))
        with path.open('rb') as stream:ref=objects.put(stream,schema_version='codrax-case-receipt/1',access_domain='project')
        entries.append(dict(ref=asdict(ref),batch_id=identity,fingerprint='frozen',visibility='internal'))
    if problem=='duplicate':entries.append(entries[0])
    if problem=='empty':entries=[]
    ref=objects.put(BytesIO(encode(entries).encode()),schema_version='codrax-case-receipt-index/1',
        access_domain='foreign' if problem=='domain' else 'project')
    value=dict(case_receipts_ref=asdict(ref),case_receipts=entries[:1] if problem=='mixed' else [])
    if problem:
        with pytest.raises((ValueError,PermissionError)):validate_case_receipts(objects,value,'project')
    else:
        assert [row.batch_id for row in validate_case_receipts(objects,value,'project')]==['z-last-name','a-first-name']


@pytest.mark.parametrize('order',[(0,1),(1,0),(0,)],ids=('complete','reversed','missing'))
def test_multi_receipt_requires_exact_frozen_source_order(tmp_path,order):
    from types import SimpleNamespace
    from perfsage.runtime.contracts import ObjectRef,WorkUnit,CommitRef,encode,content_digest
    from perfsage.runtime.case_results import CommittedCaseResults
    from perfsage.vnext.case_checkpoint import write_checkpoint
    objects=LocalArtifactStore(tmp_path/'objects')
    raw=ObjectRef('absent-raw','0'*64,'codrax-trace-source/1','project')
    inputs=[dict(source_id='s%d'%index,side='target',ref=asdict(raw)) for index in range(2)]
    request=objects.put(BytesIO(encode(dict(inputs=inputs)).encode()),schema_version='codrax-trace-unit/3',access_domain='project')
    entries=[]
    for index,row in enumerate(inputs):
        path=tmp_path/('receipt%d.json'%index)
        checkpoint=dict(schema='case-checkpoint/1',batch_id='b%d'%index,fingerprint='frozen',reusable=True,
            receipt=dict(investigation=dict(codrax_summary={}),facts=dict(sources=[
                dict(source_id=row['source_id'],side=row['side'],sha256=raw.checksum)])))
        write_checkpoint(path,checkpoint)
        with path.open('rb') as stream:ref=objects.put(stream,schema_version='codrax-case-receipt/1',access_domain='project')
        entries.append(dict(ref=asdict(ref),batch_id=checkpoint['batch_id'],fingerprint='frozen',visibility='internal'))
    index=objects.put(BytesIO(encode([entries[n] for n in order]).encode()),schema_version='codrax-case-receipt-index/1',access_domain='project')
    result=objects.put(BytesIO(encode(dict(case_receipts=[],case_receipts_ref=asdict(index))).encode()),
        schema_version='codrax-engine-result-set/1',access_domain='project')
    unit=WorkUnit('task',1,'case','plan/1','trace-analysis',(request,))
    commit=CommitRef('commit',unit.unit_id,content_digest([asdict(result)]),(result,))
    repository=SimpleNamespace(result_snapshot=lambda _:(SimpleNamespace(request_ref=request,request_revision=1),((unit,commit),)))
    values=CommittedCaseResults(repository,objects).receipts('task')
    if order==(0,1):
        assert [row['facts']['sources'][0]['source_id'] for row in values]==['s0','s1']
    else:
        with pytest.raises(ValueError,match='population|omit'):list(values)


@pytest.mark.parametrize('problem',[None,'provenance','projection','domain'])
def test_population_projection_is_bound_and_verified_at_publication(tmp_path,problem):
    from copy import deepcopy
    from perfsage.runtime.contracts import encode
    from perfsage.vnext.case_checkpoint import write_checkpoint,read_checkpoint_header
    from test_case_population import checkpoint
    objects=LocalArtifactStore(tmp_path/'objects');path=tmp_path/'case.json'
    write_checkpoint(path,checkpoint());header=read_checkpoint_header(path)
    with path.open('rb') as stream:ref=objects.put(stream,schema_version='codrax-case-receipt/1',access_domain='project')
    entry=dict(ref=asdict(ref),batch_id=header['batch_id'],fingerprint=header['fingerprint'],visibility='internal')
    record=dict(receipt_ref=asdict(ref),batch_id=header['batch_id'],fingerprint=header['fingerprint'],
        population=deepcopy(header['model_population']))
    if problem=='provenance':record['fingerprint']='different'
    if problem=='projection':record['population']['target_jank']=100
    small=objects.put(BytesIO(encode(record).encode()),schema_version='codrax-case-population/1',
        access_domain='foreign' if problem=='domain' else 'project')
    entry['population_ref']=asdict(small)
    if problem:
        with pytest.raises((ValueError,PermissionError)):validate_case_receipts(objects,dict(case_receipts=[entry]),'project')
    else:
        assert validate_case_receipts(objects,dict(case_receipts=[entry]),'project')[0].model_population['target_jank']==7


@pytest.mark.parametrize('problem',[None,'provenance','projection','domain'])
def test_candidate_projection_requires_verified_receipt_and_domain(tmp_path,problem):
    from copy import deepcopy
    from perfsage.runtime.contracts import encode
    from perfsage.vnext.case_checkpoint import write_checkpoint,read_checkpoint_header
    from perfsage.vnext.codrax_runner import delegation_candidate_facts
    from test_case_population import checkpoint
    from test_vnext_codrax import eligibility_finding
    objects=LocalArtifactStore(tmp_path/'objects');path=tmp_path/'candidates.json'
    value=checkpoint();value['candidate_facts']=delegation_candidate_facts([dict(eligibility_finding(),source_id='target')],{})
    write_checkpoint(path,value);header=read_checkpoint_header(path)
    with path.open('rb') as stream:ref=objects.put(stream,schema_version='codrax-case-receipt/1',access_domain='project')
    entry=dict(ref=asdict(ref),batch_id=header['batch_id'],fingerprint=header['fingerprint'],visibility='internal')
    record=dict(receipt_ref=asdict(ref),batch_id=header['batch_id'],fingerprint=header['fingerprint'],
        candidates=deepcopy(header['candidate_facts']))
    if problem=='provenance':record['fingerprint']='changed'
    if problem=='projection':record['candidates']['records'][0]['count']=100
    small=objects.put(BytesIO(encode(record).encode()),schema_version='codrax-case-candidates/1',
        access_domain='foreign' if problem=='domain' else 'project')
    entry['candidates_ref']=asdict(small)
    if problem:
        with pytest.raises((ValueError,PermissionError)):validate_case_receipts(objects,dict(case_receipts=[entry]),'project')
    else:assert len(validate_case_receipts(objects,dict(case_receipts=[entry]),'project'))==1
