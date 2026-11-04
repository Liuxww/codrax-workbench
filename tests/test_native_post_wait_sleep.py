"""Keep observed main waits after postAndWait responsibility accounting."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request

from test_native_parallel_1_sources_scopes import _source, _config
from test_native_report_chain_repairs import _blocking_trace


@pytest.mark.parametrize('wakeup', [True, False])
@pytest.mark.parametrize('worker_calls', [True, False])
def test_delegated_main_sleep_still_investigates_original_wait(tmp_path, wakeup, worker_calls):
    path = _blocking_trace(tmp_path / 'wait.ftrace', wakeup)
    # Repeated population clues select the production deep-investigation path.
    original = path.read_text(encoding='utf8')
    if not worker_calls:
        original = ''.join(line for line in original.splitlines(keepends=True)
                           if not ('ResourceWorker-202' in line and 'print:' in line))
    repeated = re.sub(r'(\d+\.\d{9}):', lambda m: f'{float(m[1]) + .2:.9f}:', original)
    repeated = repeated.replace('doFrame 42', 'doFrame 43').replace('DrawFrames 42', 'DrawFrames 43')
    path.write_text(original + repeated, encoding='utf8')
    source = _source('wait', path, platform='all', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config()
    config['frame_platform'] = 'aosp'
    manifest = dict(run_id='wait', config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'wait', 'wait', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    analysis = native_unit.execute(request)['analysis']
    finding = next(f for f in analysis['findings'] + analysis['validation_findings']
                   if f['thread_id'] == 100 and f.get('frame_responsibility_status') == 'linked')
    assert finding['frame_responsibility_status'] == 'linked'
    assert finding['states_ns']['sleep'] == 0
    assert finding['frame_display_states_ns']['sleep'] > 0
    investigation = finding.get('sleep_investigation') or {}
    assert investigation.get('segments'), investigation
    assert investigation['top_blocker']['thread_id'] == (202 if wakeup else 101)
    if wakeup:
        worker = investigation['top_blocker']
        assert worker['thread_id'] == 202
        if not worker_calls:
            result = worker['result']
            assert result['primary_conclusion']['mechanism'] == 'thread_high_load'
            assert result['primary_conclusion']['causal_claim'] is False
            assert result['blocker_state_observation']['selected_states'] == ['running']
