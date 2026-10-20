"""PREPARED_NOT_RUN. Actual C ABI and formal reducer; no Python analysis oracle."""
from contextlib import nullcontext
import copy
import hashlib
import json
import os
from pathlib import Path
import pytest
from perfsage import native_unit
from perfsage.vnext.native_checkpoints import _save_outcome
from test_r13_review_repair import author


@pytest.fixture(autouse=True)
def new_exact_candidate():
    library=Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).resolve()
    binding=json.loads(library.with_suffix(library.suffix+'.build.json').read_text('utf8'))
    assert hashlib.sha256(library.read_bytes()).hexdigest()==binding['artifact_sha256']
    assert native_unit.implementation_identity()==dict(abi=1,artifact_sha256=binding['artifact_sha256'])
    assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in binding['sources'].items())
    population=next(Path(p) for p in binding['sources'] if Path(p).name=='unit_population.cpp').read_text('utf8')
    assert 'startup_capture_host_prior' in population and 'startup_seen_advance' in population
    assert 'startup_evidence_units.capture(reference,startup_capture_prior' in population
    yield
    assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in binding['sources'].items())


def fixture(tmp_path):
    request=author.request(tmp_path,author.raw(tmp_path/'startup.ftrace'))
    outcome=native_unit.execute(request)
    saved=_save_outcome(tmp_path/'checkpoints',request,outcome,nullcontext,lambda:False)
    embedded=dict(schema='native-analysis-unit-receipt/1',receipt=outcome['receipt'],analysis=outcome['analysis'])
    return request,outcome,saved,embedded


def reduce(request,refs,*,cancelled=lambda:False):
    return native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=refs,
        frozen_input=dict(manifest=request['manifest'],kind='startup',
            analysis_fingerprint=request['analysis_fingerprint'],implementation=request['implementation'])),cancelled=cancelled)


def startup_projection(result):
    calculation=result['startup_calculations']
    return calculation.get('startup_evidence_summary'),calculation['startups']


@pytest.mark.parametrize('entry',['file','embedded'])
def test_one_vs_8193_identical_references_preserves_recorded_r13(tmp_path,entry):
    request,_,saved,embedded=fixture(tmp_path)
    reference=saved if entry=='file' else embedded
    single=reduce(request,[reference]);replay=reduce(request,[reference]*8193)
    assert startup_projection(single)==startup_projection(replay)
    assert single['startup_calculations']['startup_evidence_summary']['retained']==1
    assert len(replay['startup_calculations']['startups'])==1


def test_legal_long_embedded_key_keeps_replay_and_existing_root_scope(tmp_path):
    request,_,_,reference=fixture(tmp_path)
    reference=copy.deepcopy(reference)
    reference['receipt']['unit_identity']='legal-old-unit-key-'+'x'*4096
    reference['analysis']['unit_identity']=reference['receipt']['unit_identity']
    single=reduce(request,[reference]);replay=reduce(request,[reference]*8193)
    # Original R13 requires small unit identity for retained attachment ownership;
    # long legacy keys remain legal main inputs, with identical unknown metadata.
    assert startup_projection(single)==startup_projection(replay)
    for key in ('findings','metrics','groups','scope_views'):
        assert single.get(key)==replay.get(key)


@pytest.mark.parametrize('bad',['payload_missing','same_key_changed_content','other_unit_same_source'])
def test_future_placeholder_never_bypasses_or_reorders_original_rejection(tmp_path,bad):
    request,_,_,reference=fixture(tmp_path)
    changed=copy.deepcopy(reference)
    if bad=='payload_missing':
        changed['receipt'].pop('payload')
        expected='receipt identity or payload is incomplete'
    elif bad=='same_key_changed_content':
        changed['receipt']['payload']['host_test_changed']=True
        expected='conflicting duplicate analysis unit receipt'
    else:
        changed['receipt']['unit_identity']='another-legal-unit'
        expected='source identity occurs in multiple analysis units'
    messages=[]
    for refs in ([reference,changed],[reference]*8192+[changed]):
        with pytest.raises(native_unit.NativeUnitRejected) as caught:reduce(request,refs)
        messages.append(str(caught.value))
        assert expected in messages[-1]
    assert messages[0]==messages[1]


def test_more_than_8192_unique_legal_embedded_units_are_not_a_main_unit_limit():
    refs=[]
    for n in range(8193):
        # Minimal payload follows the formal native population producer contract.
        # Missing depth/work receipts remain unknown; do not invent coverage.
        payload=dict(schema="native-analysis-unit-population-receipt/1",
            analysis_status="partial",complete=False)
        if n==0:
            payload['startup_calculations']=dict(startups=[],startup_evidence_summary=dict(schema='startup-evidence-summary/1'))
        refs.append(dict(schema='native-analysis-unit-receipt/1',unit_identity='unit-%d'%n,
            analysis_fingerprint='a01-replay',kind='startup',source_identities=[],payload=payload))
    result=native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=refs,
        frozen_input=dict(kind='startup',analysis_fingerprint='a01-replay')))
    assert result['unit_count']==8193
    assert result['analysis_depth_summary']['complete'] is False
    assert result['analysis_depth_summary']['counts'] is None


def test_cancelled_replay_does_not_publish_a_partial_global_result(tmp_path):
    request,_,_,reference=fixture(tmp_path)
    with pytest.raises(native_unit.NativeUnitCancelled):
        reduce(request,[reference]*8193,cancelled=lambda:True)
