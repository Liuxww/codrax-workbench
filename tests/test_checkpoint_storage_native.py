"""Storage projection parity through the actual native execute/reduce ABI."""
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import os
from pathlib import Path

import pytest
from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_checkpoints import _save_outcome, _encode, _resume_state
from test_native_frame_matching_parity import _trace
from test_native_parallel_1_sources_scopes import _config, _source


pytestmark=pytest.mark.skipif(not os.environ.get('PERFSAGE_NATIVE_LIBRARY'),reason='explicit native library required')


def test_pruned_single_write_receipt_has_identical_native_reduction_and_required_resume_state(tmp_path):
    sources=[]
    for index,side in enumerate(('target','target','baseline','baseline','target')):
        path=tmp_path/('trace-%d.ftrace'%index)
        _trace(path,[(index,1.,.032,['bindTexture'])])
        sources.append(_source('source-%d'%index,path,side=side,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    config=_config('frame_duration');config['frame_platform']='aosp'
    manifest=dict(run_id='storage-native',config=config,sources=sources,metrics=[],local_scopes=[],comparison_context={})
    implementation=native_unit.implementation_identity()
    request=_request(manifest,'unit','storage-fingerprint',implementation)
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'/source['source_id'])) for source in sources]
    outcomes=[]
    for slots in (24,4):
        outcomes.append(native_unit.execute(dict(request,execution_slots=slots)))
    # ControlView.workers only bounds existing source loading; rules, evidence,
    # matching, counters and budgets must remain identical under the new cap.
    assert outcomes[0]['analysis']==outcomes[1]['analysis']
    assert outcomes[0]['receipt']==outcomes[1]['receipt']
    assert outcomes[0]['continuation']==outcomes[1]['continuation']
    original=outcomes[1]
    compact=_save_outcome(tmp_path/'compact',request,original,nullcontext,lambda:False)
    # Use the same canonical file path: path-string reservations are part of
    # the existing matching audit, not a storage-codec difference.
    saved_bytes=Path(compact['path']).read_bytes()
    legacy=dict(compact)
    raw=_encode(original)
    legacy.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    results=[]
    for reference,content in ((legacy,raw),(compact,saved_bytes)):
        Path(reference['path']).write_bytes(content)
        results.append(native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=[reference],
            execution_slots=2,frozen_input=dict(manifest=manifest,kind='trace',
                analysis_fingerprint='storage-fingerprint',implementation=implementation,excluded_sources=[]))))
    def differences(left,right,path=()):
        if type(left) is not type(right):return [(path,'type')]
        if isinstance(left,dict):
            if left.keys()!=right.keys():return [(path,'keys')]
            return [row for key in left for row in differences(left[key],right[key],path+(key,))]
        if isinstance(left,list):
            if len(left)!=len(right):return [(path,'length')]
            return [row for index,(a,b) in enumerate(zip(left,right)) for row in differences(a,b,path+(index,))]
        return [] if left==right else [(path,left,right)]
    changes=differences(results[0],results[1])
    # Physical receipt SHA changes intentionally when unused diagnostics are
    # removed. Only exact links to that verified asset may differ; all business
    # evidence, rules, matching, budget accounting and counters remain equal.
    assert changes
    normalized=deepcopy(results[0])
    for path,before,after in changes:
        assert path[-2:]==('asset_ref','sha256'), path
        assert before==legacy['sha256'] and after==compact['sha256']
        target=normalized
        for key in path[:-1]:target=target[key]
        assert target['path']==compact['path']
        target[path[-1]]=after
    assert normalized==results[1]
    assert _resume_state(compact)==dict(previous=original['continuation'],completed_analysis=original['analysis'])
    assert compact['bytes']<legacy['bytes']
    # Corrupt bytes never bypass the same native integrity validator.
    target=Path(compact['path']);data=bytearray(target.read_bytes());data[len(data)//2]^=1;target.write_bytes(data)
    with pytest.raises(native_unit.NativeUnitRejected,match='integrity'):
        native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=[compact],execution_slots=2,
            frozen_input=dict(manifest=manifest,kind='trace',analysis_fingerprint='storage-fingerprint',
                implementation=implementation,excluded_sources=[])))
