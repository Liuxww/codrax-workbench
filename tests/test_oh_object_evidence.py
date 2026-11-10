from perfsage.analysis.results import wait_evidence_text


def test_native_object_text_appended_to_existing_function_evidence():
    detail = {'name': 'H:JSView: ExecuteRerender', 'exclusive_running_ns': 15419000,
              'calls': 15, 'object_evidence': '原生对象绑定说明'}
    text = wait_evidence_text({'function_detail': detail})
    assert text == 'H:JSView: ExecuteRerender：Running 15.42 ms，调用 15 次；原生对象绑定说明'
    assert detail['exclusive_running_ns'] == 15419000


def test_no_object_evidence_keeps_existing_text():
    assert wait_evidence_text({'function_detail': {'name': 'doWork',
        'exclusive_running_ns': 2000000, 'calls': 2}}) == 'doWork：Running 2.00 ms，调用 2 次'


def test_saved_frame_evidence_keeps_impact_override_and_native_object_text():
    from perfsage.vnext.legacy_report_adapter import _hypothesis_detail
    h = {'mechanism': 'function_load', 'status': 'supported', 'function_detail': {
        'name': 'rerender', 'exclusive_running_ns': 3000000, 'calls': 2,
        'object_evidence': '本窗口观测对象贡献'}}
    assert _hypothesis_detail(h, impact_override_ns=1000000) == (
        'rerender：Running 3.00 ms，调用 2 次，影响时长 1.00 ms；本窗口观测对象贡献')
