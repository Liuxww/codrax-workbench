"""Actual C++ reduce and continuation after lossless disk deduplication."""
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path

import pytest
from perfsage import native_unit
from perfsage.result_retention import clean_completed_run
from perfsage.vnext.native_checkpoints import _save_outcome,_load_outcome,_encode,durable_outcome
from test_native_window_oracle_parity import _bounded_dependency_request,_continue_request,_source_for

pytestmark=pytest.mark.skipif(not os.environ.get('PERFSAGE_NATIVE_LIBRARY'),reason='explicit built native library required')


def _long_dependency_request(tmp_path):
    request=_bounded_dependency_request(tmp_path)
    path=Path(request['manifest']['sources'][0]['path'])
    text=path.read_text(encoding='utf8')
    import re
    # Current Fence policy deliberately skips root solving for short frames.
    # Keep the same scheduling chain but use a real 94ms long frame.
    text=re.sub(r'1\.(\d{6}):',lambda match:'%.6f:'%(1+int(match[1])/1000),text)
    path.write_text(text,encoding='utf8')
    source=_source_for(path)
    request['manifest']['sources']=[source]
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    request['rows'][0].update(start_us=1_001_000,end_us=1_095_000)
    return request


def test_continuation_reopens_original_trace_after_completed_run_cleanup(tmp_path):
    request=_long_dependency_request(tmp_path)
    root=tmp_path/'run';root.mkdir()
    source=request['manifest']['sources'][0]
    request['input_assets'][0]['cache_directory']=str(root/'native-facts'/source['source_id'])
    original=native_unit.execute(request)
    ref=_save_outcome(root/'native-unit-checkpoints',request,original,nullcontext,lambda:False)
    compact=json.loads(Path(ref['path']).read_bytes())
    assert compact['checkpoint_codec']['receipt_payload_from_analysis']
    restored=_load_outcome(ref)
    assert restored==durable_outcome(original)
    needed=_continue_request(request,restored)
    assert all(asset['format']=='native_facts' for asset in needed['input_assets'])
    raw_request=dict(needed,input_assets=[source])
    expected=native_unit.execute(raw_request)
    # Cleanup can also reclaim a different completed unit's fact copy.
    other=dict(source_id='done',side='target',sha256='done')
    done=root/'native-facts/done';done.mkdir();(done/'facts.psfacts').write_bytes(b'completed facts'*100)
    frames=root/'completed-frames';frames.mkdir();(frames/'frame.sqlite').write_bytes(b'completed frame work')
    order=dict(schema='native-analysis-unit-order/1',receipts=[ref,dict(schema='native-analysis-unit-reference/1',
        source_identities=[other],continuation_observation_ids=[])])
    (root/'native-unit-order.json').write_text(json.dumps(order))
    (root/'import.json').write_text(json.dumps(dict(sources=[source,other])))
    (root/'analysis.json').write_text(json.dumps(original['analysis']))
    (root/'report.html').write_text('published')
    result_bytes=(root/'analysis.json').read_bytes()
    receipt=clean_completed_run(root,'completed')
    assert set(receipt['removed'])=={'completed-frames','native-facts/done','native-facts/'+source['source_id']}
    assert all(not Path(asset['path']).exists() for asset in needed['input_assets'])
    actual=native_unit.execute(raw_request)
    from test_checkpoint_subtrees import without_computation_stopwatch
    for key in ('analysis','receipt','continuation'):
        assert without_computation_stopwatch(actual[key])==without_computation_stopwatch(expected[key])
    assert (root/'analysis.json').read_bytes()==result_bytes


@pytest.mark.parametrize('keys',[['absent'],['window_calculations','window_calculations'],[1]])
def test_native_reader_rejects_invalid_shared_references_after_valid_hash(tmp_path,keys):
    request=_bounded_dependency_request(tmp_path)
    value=native_unit.execute(request)
    ref=_save_outcome(tmp_path/'checkpoints',request,value,nullcontext,lambda:False)
    raw=json.loads(Path(ref['path']).read_bytes())
    raw['checkpoint_codec']['receipt_payload_from_analysis']=keys
    data=_encode(raw);Path(ref['path']).write_bytes(data)
    ref.update(bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
    with pytest.raises(native_unit.NativeUnitRejected,match='shared-field'):
        native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=[ref],execution_slots=2,
            frozen_input=dict(manifest=request['manifest'],kind=request['kind'],
                analysis_fingerprint=request['analysis_fingerprint'],implementation=request['implementation'],excluded_sources=[])))
