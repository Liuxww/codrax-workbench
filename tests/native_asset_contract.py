"""Compare referenced analysis after verifying its original storage receipt.

Only the exact matching-audit reference location is adapted. Budget counters
and all other result fields remain unchanged for the existing comparison.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from perfsage.vnext.native_checkpoints import _load_outcome


def verified_asset_view(payload,run):
    value=deepcopy(payload)
    audit=value.get('comparison_contract',{}).get('frame_matching',{}).get('matching_audit')
    if audit is None:return value
    assert audit['scope']=='unit_asset_references'
    for index,row in enumerate(audit['unit_refs']):
        assert row['section']=='/analysis/comparison_contract/frame_matching'
        assert row['status']=='available'
        ref=row['asset_ref'];unit=row['unit_ref']
        assert ref['schema']=='native-analysis-unit-reference/1'
        assert ref['unit_identity']==unit and Path(unit).name==unit
        path=Path(ref['path'])
        assert path.resolve()==(Path(run)/'native-unit-checkpoints'/(unit+'.json')).resolve()
        receipt=json.loads(path.with_suffix('.reference.json').read_text(encoding='utf8'))
        assert all(receipt[key]==ref[key] for key in ('schema','path','sha256','unit_identity'))
        outcome=_load_outcome(receipt)  # bytes, digest and frozen receipt identities
        # Compare all saved analysis, not just the matching subsection. Resume
        # continuation identities are verified by the persisted storage receipt.
        from test_workbench_execution import semantic_projection
        analysis=semantic_projection(outcome['analysis'])
        local_audit=analysis.get('comparison_contract',{}).get('frame_matching',{}).get('matching_audit')
        token='verified-unit-'+str(index)
        if local_audit is not None:
            assert local_audit['unit_ref']==unit
            local_audit['unit_ref']=token
        row['unit_ref']=token
        ref['unit_identity']=token
        ref['path']=token+'.json'
        ref['sha256']=hashlib.sha256(json.dumps(analysis,sort_keys=True,allow_nan=False).encode()).hexdigest()
        ref['verified_analysis']=analysis
    return value
