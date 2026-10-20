"""Real native ABI validation and jank envelopes; no fake callable."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.native_execution import _request


TRACE = '''com.demo.app-10 ( 10) [000] .... 1.000000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=10 next_prio=120
com.demo.app-10 ( 10) [000] .... 1.001000000: print: B|10|Choreographer#doFrame 42
com.demo.app-10 ( 10) [000] .... 1.002000000: print: B|10|measure
com.demo.app-10 ( 10) [000] .... 1.101000000: print: E
com.demo.app-10 ( 10) [000] .... 1.121000000: print: E
com.demo.app-10 ( 10) [000] .... 1.122000000: sched_switch: prev_pid=10 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120
idle-0 ( 0) [000] .... 1.200000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=11 next_prio=120
'''


def request(tmp_path):
    trace = tmp_path / 'jank.ftrace'
    trace.write_text(TRACE, encoding='utf-8')
    config = load_configuration()
    config['jank_detection']['mode'] = 'frame_duration'
    for name in ('trace_streamer', 'llm', 'codrax'):
        config[name] = {'enabled': False}
    source = dict(source_id='jank-source', path=str(trace), format='text_ftrace',
                  sha256=hashlib.sha256(trace.read_bytes()).hexdigest(),
                  side='target', status='observed')
    manifest = dict(run_id='error-context', config=config, sources=[source],
                    metrics=[], local_scopes=[])
    result = _request(manifest, 'error-context-unit', 'error-context-fingerprint',
                      native_unit.implementation_identity())
    result['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    return result


def test_explicit_configuration_error_keeps_stage_and_original_reason(tmp_path):
    data = request(tmp_path)
    # A scalar where the native mode configuration must be an object.
    data['manifest']['config']['jank_detection'] = 7
    with pytest.raises(native_unit.NativeUnitRejected,
                       match=r'^native unit stage=plan_scopes: range_policy.jank_detection must be an object$'):
        native_unit.execute(data)


def test_jank_wait_context_is_published_after_result_envelope_exists(tmp_path):
    result = native_unit.execute(request(tmp_path))
    findings = result['analysis']['findings']
    assert findings
    for finding in findings:
        assert finding['result']['kernel_wait_context'] == finding['kernel_wait_context']
        assert finding['result']['primary_conclusion'] == finding['primary_conclusion']
