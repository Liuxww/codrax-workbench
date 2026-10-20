from copy import deepcopy
import logging
from perfsage.vnext.report_units import duration_text_ms
from perfsage.vnext.legacy_report_adapter import adapt, _hypothesis_detail
from perfsage.vnext.root_cause_report import project_root_cause_evidence
from perfsage.vnext.saved_core_evidence_report import project_saved_core_evidence
from test_vnext_single_dataset_report import _result


def test_explicit_platform_preserved_without_function_name_guess():
    result=_result()
    for finding, platform in zip(result['findings'], ('harmony','aosp')):
        finding['scope']['platform']=platform
        finding['scope']['do_frame_vsync_id']=123
        finding['result']['android_frame_scope']={'main_thread_id':1,'render_thread_id':2,'thread_states':[]}
    before=deepcopy(result)
    frames=adapt(result)['frame']['items']
    assert [x['target']['platform'] for x in frames]==['harmony','aosp']
    assert result==before
    result['findings'][0]['scope'].pop('platform')
    result['findings'][0]['top_function']='ReceiveVsync3054'
    assert 'platform' not in adapt(result)['frame']['items'][0]['target']


def test_scope_directory_has_separate_exact_app_identity():
    from test_root_cause_report import fixture
    result,frames=fixture()
    frames[0]['app_name']='app / delimiter'
    view=project_root_cause_evidence(result,{},frame_items=frames)
    assert view['scope_views']['application'][0]['app_name']=='app / delimiter'
    assert view['samples']['one']['app_name']=='app / delimiter'


def test_structured_cpu_duration_ms_not_raw_reason_or_default_zero():
    cause=dict(status='supported',mechanism='cpu_scheduling_delay',observed_ns=26209000,
        candidate_impact_ns=26209000,impact_duration_ns=26209000,
        reason='state 26209000 ns; candidate 26209000 ns')
    before=deepcopy(cause)
    text=_hypothesis_detail(cause)
    assert 'Runnable 状态时长 26.21 ms' in text
    assert '影响时长 26.21 ms' in text and '候选' not in text and ' ns' not in text
    assert cause==before
    assert '0.00' not in _hypothesis_detail({'status':'supported','mechanism':'cpu_scheduling_delay'})
    assert duration_text_ms('TID 123; 2 s, 123 us, 29 ns, file123s')=='TID 123; 2000 ms, 0.123 ms, 0.000029 ms, file123s'


def test_internal_collection_logged_compact_not_private_payload(caplog):
    caplog.set_level(logging.INFO)
    view=project_saved_core_evidence({},gap_collection_status={'status':'not_configured','reason':'private words',
        'source_path':'secret','payload':'X'*10000})
    assert view['gap_collection']['status']=='not_configured'
    assert 'stage=report_gap_collection status=not_configured' in caplog.text
    assert 'secret' not in caplog.text and 'private words' not in caplog.text and len(caplog.text)<1500
