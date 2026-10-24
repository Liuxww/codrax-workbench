from copy import deepcopy
import hashlib
import json

import pytest

from native_asset_contract import verified_asset_view


def fixture(run,analysis=None):
    root=run/'native-unit-checkpoints';root.mkdir(parents=True)
    path=root/'unit.json'
    outcome=dict(schema='native-analysis-unit-result/1',unit_identity='unit',
        analysis_fingerprint='frozen',analysis=analysis or {'count':1},continuation={},
        receipt=dict(source_identities=[],run_id='run',unit_identity='unit'))
    data=json.dumps(outcome).encode();path.write_bytes(data)
    ref=dict(schema='native-analysis-unit-reference/1',path=str(path),
             sha256=hashlib.sha256(data).hexdigest(),unit_identity='unit')
    path.with_suffix('.reference.json').write_text(json.dumps(dict(ref,bytes=len(data),
        analysis_fingerprint='frozen',source_identities=[],run_id='run')))
    row=dict(section='/analysis/comparison_contract/frame_matching',status='available',unit_ref='unit',asset_ref=ref)
    return dict(comparison_contract={'frame_matching':{'matching_audit':dict(scope='unit_asset_references',
        unit_refs=[row],reserved_derived_bytes=100,reserved_string_bytes=20)}})


@pytest.mark.parametrize('fault',['digest','bytes','unit','section','outside','content'])
def test_invalid_matching_asset_never_becomes_comparable(tmp_path,fault):
    payload=fixture(tmp_path);row=payload['comparison_contract']['frame_matching']['matching_audit']['unit_refs'][0]
    ref=row['asset_ref']
    if fault=='digest':ref['sha256']='0'*64
    elif fault=='bytes':
        from pathlib import Path
        Path(ref['path']).write_bytes(b'{}')
    elif fault=='unit':row['unit_ref']='other'
    elif fault=='section':row['section']='/analysis/findings'
    elif fault=='outside':ref['path']=str(tmp_path/'outside.json')
    else:
        from pathlib import Path
        receipt=Path(ref['path']).with_suffix('.reference.json')
        value=json.loads(receipt.read_text());value['run_id']='other';receipt.write_text(json.dumps(value))
    with pytest.raises((AssertionError,ValueError)):
        verified_asset_view(payload,tmp_path)


@pytest.mark.parametrize('fault',['budget','string_budget','analysis','unknown_field','type'])
def test_asset_view_retains_budget_and_all_analysis_differences(tmp_path,fault):
    left=fixture(tmp_path/'a');right=fixture(tmp_path/'b',{'count':2} if fault=='analysis' else None)
    audit=right['comparison_contract']['frame_matching']['matching_audit']
    if fault=='budget':audit['reserved_derived_bytes']+=1
    elif fault=='string_budget':audit['reserved_string_bytes']+=1
    elif fault=='unknown_field':audit['new_business_field']='changed'
    elif fault=='type':audit['reserved_derived_bytes']=100.0
    a=verified_asset_view(left,tmp_path/'a');b=verified_asset_view(right,tmp_path/'b')
    assert json.dumps(a,sort_keys=True)!=json.dumps(b,sort_keys=True)


def test_verified_equivalent_assets_compare_without_mutating_result(tmp_path):
    left=fixture(tmp_path/'a');saved=deepcopy(left);right=fixture(tmp_path/'b')
    assert verified_asset_view(left,tmp_path/'a')==verified_asset_view(right,tmp_path/'b')
    assert left==saved
