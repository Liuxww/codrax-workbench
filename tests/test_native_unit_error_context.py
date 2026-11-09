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


@pytest.mark.parametrize('manifest', [None, {'sources': 7}])
def test_owned_finalization_type_error_keeps_stage_and_original_reason(tmp_path, manifest):
    data = request(tmp_path)
    data.update(final_frame_results=True, defer_frame_explanations=True)
    with native_unit.execute_owned(data) as owner:
        with pytest.raises(native_unit.NativeUnitRejected) as caught:
            owner.finalize_frames(manifest, lambda: False)
        message = str(caught.value)
        assert 'stage=finalize_frames' in message
        assert 'substage=compose_receipt' in message
        assert 'unit_identity=error-context-unit' in message
        assert 'value type mismatch:' in message
        assert message.split('value type mismatch:', 1)[1].strip()
        # A failed finalize consumes its outcome; the context must not change
        # the existing ownership/cleanup contract or permit a partial retry.
        with pytest.raises(native_unit.NativeUnitRejected, match='already consumed'):
            owner.finalize_frames(data['manifest'], lambda: False)


@pytest.mark.parametrize('cards_only', [False, True])
@pytest.mark.parametrize('lost', [False, True])
def test_owned_harmony_finalization_preserves_direct_frame_results(tmp_path, cards_only, lost):
    from test_native_oh_frame_diagnosis import pipeline_request

    data = pipeline_request(tmp_path, dependencies=True, lost=lost)
    data.update(final_frame_results=True, frame_cards_only=cards_only)
    expected = native_unit.execute(data)['analysis']['findings']
    assert expected
    with native_unit.execute_owned(dict(data, defer_frame_explanations=True)) as owner:
        actual = owner.finalize_frames(data['manifest'], lambda: False)['analysis']['findings']
    assert len(actual) == len(expected)
    for left, right in zip(actual, expected):
        for field in ('observation_id', 'primary_conclusion', 'hypotheses',
                      'native_frame_explanations', 'oh_frame_diagnosis', 'frame_result_complete'):
            assert left.get(field) == right.get(field), field
