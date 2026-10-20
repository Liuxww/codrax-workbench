"""PREPARED_NOT_RUN: actual new C ABI only; no reducer oracle or frozen updates."""
import copy
import hashlib
import json
import os
from pathlib import Path
import pytest
from perfsage import native_unit
from test_native_startup_host_replay_a01 import new_exact_candidate

@pytest.fixture(autouse=True)
def exact_v05_combination():
    lib=Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).resolve()
    binding=json.loads(lib.with_suffix(lib.suffix+'.build.json').read_text('utf8'))
    popkey,expected=next((p,h) for p,h in binding['sources'].items() if Path(p).name=='unit_population.cpp')
    pop=Path(popkey)
    assert hashlib.sha256(pop.read_bytes()).hexdigest()==expected
    assert expected=='df8c3b4df2df1257c118bcb7475e566a981969fa01c38ca3b9ab4312faa8a33d'
    text=pop.read_text('utf8')
    assert 'const V* receipt=nullptr;const V* analysis=nullptr;' in text
    assert 'receipt_index.push_back(legacy_startup_receipt(*accepted_receipts[index]));' in text
    yield

def receipt(unit,recorded=False):
    payload=dict(schema='native-analysis-unit-population-receipt/1',analysis_status='partial',complete=False)
    if recorded:
        payload['startup_calculations']=dict(startups=[dict(row=1,marker='old-row',startup_evidence=dict(schema='startup-evidence/1'))],
            startup_evidence_summary=dict(schema='startup-evidence-summary/1'))
    return dict(schema='native-analysis-unit-receipt/1',unit_identity=unit,analysis_fingerprint='a01-v05',
                kind='startup',source_identities=[],payload=payload)

def reduce(refs,**kw):
    return native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=refs,
        frozen_input=dict(kind='startup',analysis_fingerprint='a01-v05')),**kw)

@pytest.mark.parametrize('n',[1,8193])
def test_main_seen_is_not_optional_table_limit_and_projection_is_legacy(n):
    refs=[receipt('unit-%d'%i,recorded=i==0) for i in range(n)]
    result=reduce(refs)
    assert result['unit_count']==n and len(result['receipt_index'])==n
    assert [r['unit_identity'] for r in result['receipt_index']]==[r['unit_identity'] for r in refs]
    startup=result['receipt_index'][0]['payload']['startup_calculations']
    assert 'startup_evidence_summary' not in startup
    assert startup['startups']==[dict(row=1,marker='old-row')]
    assert result['analysis_depth_summary']['complete'] is False
    assert result['analysis_depth_summary']['counts'] is None

@pytest.mark.parametrize('key',['short','legal-'+'x'*4096,42,True])
def test_placeholder_fill_and_legal_identity_replay(key):
    r=receipt(key,recorded=True)
    a=reduce([r]);b=reduce([r]*8193)
    assert a['unit_count']==b['unit_count']==1
    assert a['receipt_index']==b['receipt_index']
    assert a['analysis_depth_summary']['counts'] is b['analysis_depth_summary']['counts'] is None

@pytest.mark.parametrize('variant',['missing','null'])
def test_identical_missing_and_explicit_null_analysis_each_replay(variant):
    r=dict(schema='native-analysis-unit-receipt/1',receipt=receipt('one',True))
    if variant=='null':r['analysis']=None
    a=reduce([r]);b=reduce([r]*8193)
    assert a['receipt_index']==b['receipt_index'] and b['unit_count']==1

def test_missing_analysis_is_not_explicit_null():
    r=dict(schema='native-analysis-unit-receipt/1',receipt=receipt('one',True))
    other=dict(r,analysis=None)
    with pytest.raises(native_unit.NativeUnitRejected,match='conflicting duplicate analysis unit receipt'):
        reduce([r]*8192+[other])

@pytest.mark.parametrize('bad',['fingerprint','payload','missing_payload'])
def test_original_duplicate_and_identity_error_order(bad):
    r=receipt('one',True);other=copy.deepcopy(r)
    if bad=='fingerprint':other['analysis_fingerprint']='different'
    elif bad=='payload':other['payload']['changed']=True
    else:other.pop('payload')
    expected='receipt identity or payload is incomplete' if bad=='missing_payload' else 'conflicting duplicate analysis unit receipt'
    messages=[]
    for refs in ([r,other],[r]*8192+[other]):
        with pytest.raises(native_unit.NativeUnitRejected,match=expected) as caught:reduce(refs)
        messages.append(str(caught.value))
    assert messages[0]==messages[1]

def test_cancel_never_returns_a_published_result():
    with pytest.raises(native_unit.NativeUnitCancelled):
        reduce([receipt('unit-%d'%i,True) for i in range(64)],cancelled=lambda:True)
