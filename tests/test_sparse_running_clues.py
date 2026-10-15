"""Sparse markers give leads, not invented native/kernel/GPU attribution."""
import pytest
from perfsage.analysis import running_clues
from perfsage.analysis.decision_kernel import supports
from perfsage.analysis.pipeline import analyze_observation
from perfsage.analysis.results import _hypothesis_title,wait_evidence_text


@pytest.fixture(autouse=True)
def require_kernel():
    if not supports('perfsage_sparse_running_clue'):pytest.skip('sparse Running kernel unavailable')


def top(name,running=40_000):
    return dict(name=name,running_ns=running,calls=1)


@pytest.mark.parametrize('name,family',[
    ('MediaCodec::configure#native','media_codec'),('H:OH_VideoDecoder_PushInputBuffer','media_codec'),
    ('OMXNodeInstance::emptyBuffer','media_codec'),('C2SoftAvcDec::process','media_codec'),
    ('CCodec::queue','media_codec'),('eglSwapBuffers','graphics_api'),
    ('H:vkQueueSubmit2','graphics_api'),('Texture upload(98)','graphics_api'),
    ('dequeueBuffer - SurfaceView','graphics_buffer'),('OH_NativeWindow_NativeWindowRequestBuffer','graphics_buffer'),
    ('AHardwareBuffer_allocate','graphics_buffer'),('doDecode','image_decode'),
    ('SkCodec::getPixels','image_decode'),('OH_ImageDecoder_DecodeToPixelmap','image_decode'),
    ('AudioTrack::write','native_audio'),('OH_AudioRenderer_Start','native_audio')])
def test_supported_identifier_families(name,family):
    row=top(name);clue=running_clues.observe([row],row,80_000_000,40_000,8_000_000)
    assert clue['family']==family and clue['covered_running_ns']==40_000
    assert clue['unexplained_running_ns']==79_960_000 and clue['causal_claim'] is False
    assert clue['status']=='candidate' and clue['impact_duration_ns'] is None


@pytest.mark.parametrize('name',[
    'NotMediaCodec','MediaCodecFactoryFake','GPU statistics','native business','measure',
    'doFrame 123','Binder transaction','decodeImageOnClick','fake_eglSwapBuffers','glDrawUnknown',
    '中文MediaCodec中文'])
def test_generic_or_incidental_names_are_not_mechanism_evidence(name):
    row=top(name)
    clue=running_clues.observe([row],row,80_000_000,40_000,8_000_000)
    assert clue is None or (clue['family']=='trace_marker' and clue['causal_claim'] is False)


def test_gate_uses_all_exclusive_groups_and_absolute_running():
    row=top('MediaCodec::configure')
    clue=running_clues.observe([row,top('work',800_000)],row,80_000_000,40_000,8_000_000)
    assert clue['covered_running_ns']==840_000
    assert running_clues.observe([row],row,500_000,40_000,1_000_000) is None
    assert running_clues.observe([row],row,80_000_000,40_000,40_000) is None
    assert running_clues.observe([row],row,80_000_000,0,8_000_000) is None
    assert running_clues.observe([top('work',-1)],row,80_000_000,40_000,8_000_000) is None
    assert running_clues.observe([row],row,10**18,40_000,8_000_000) is None
    boundary=top('eglSwapBuffers',800_000)
    assert running_clues.observe([boundary],boundary,80_000_000,800_000,8_000_000)


def test_below_threshold_inflate_is_a_marker_not_a_high_load_root():
    row=top('inflate',9_000_000)
    clue=running_clues.observe([row],row,254_000_000,9_000_000,25_400_000)
    assert clue['family']=='trace_marker' and clue['marker']=='inflate'
    assert clue['unexplained_running_ns']==245_000_000
    assert clue['impact_duration_ns'] is None and clue['causal_claim'] is False
    assert running_clues.observe([row],row,254_000_000,9_000_000,9_000_000) is None


@pytest.mark.parametrize('name',['measure','layout','traversal','draw','doFrame','doFrame 123','Choreographer#doFrame 4','Binder transaction','H:ReceiveVsync 3','H:OnVsyncEvent'])
def test_generic_phase_wrappers_are_not_special_markers(name):
    row=top(name)
    assert running_clues.observe([row],row,80_000_000,40_000,8_000_000) is None


def blocker_case(name='MediaCodec::configure#native'):
    return dict(states_ns={'sleep':80_000_000},sleep_investigation=dict(
        segments=[dict(start_ns=0,end_ns=80_000_000)],top_blocker=dict(
            thread_id=20,thread_name='codec-worker',contribution_ns=80_000_000,
            representative_segment=dict(blocked_function='draw'),
            result=dict(states_ns={'running':80_000_000},functions=[dict(id=1,name=name,
                start_ns=0,end_ns=40_000,complete=True,states_ns={'running':40_000})]))))


def test_sleep_chain_preserves_primary_and_exposes_mechanism_lead():
    observation=dict(observation_id='sparse-blocker',thread_id=10,start_ns=0,end_ns=80_000_000)
    hypotheses,_,optimization=analyze_observation(observation,blocker_case())
    primary=hypotheses[0];nested=primary['sleep_detail']['root_cause']
    assert primary['status']=='insufficient' and primary['mechanism']=='synchronous_wait'
    assert _hypothesis_title(primary)=='draw被codec-worker阻塞，阻塞线程根因待确认'
    assert nested['running_clue']['family']=='media_codec' and nested['function_detail'] is None
    assert '函数证据覆盖 0.05%' in primary['reason']
    assert '音视频编解码' in wait_evidence_text(primary)
    assert primary['sleep_detail']['analysis_diagnostic']['running_clue']==nested['running_clue']
    assert optimization is None


def test_pair_clue_does_not_explain_regression():
    from perfsage.analysis.paired import investigate_pair
    result=blocker_case()['sleep_investigation']['top_blocker']['result']
    target=dict(observation_id='target',thread_id=20,start_ns=0,end_ns=80_000_000,result=result)
    baseline=dict(observation_id='baseline',thread_id=20,start_ns=0,end_ns=40_000_000,
                  result=dict(states_ns={'running':40_000_000},functions=[]))
    output=investigate_pair(target,baseline,constraints={},policy={})
    assert not output['causes'] and output['explained_ns']==0


def test_no_catalog_hit_leaves_original_result_unchanged(monkeypatch):
    observation=dict(observation_id='no-hit',thread_id=10,start_ns=0,end_ns=80_000_000)
    expected=analyze_observation(observation,blocker_case('work'))
    monkeypatch.setattr(running_clues,'observe',lambda *args:None)
    assert analyze_observation(observation,blocker_case('work'))==expected


def test_native_mechanism_aggregates_all_small_known_markers_not_just_top_one():
    rows=[top('inflate',9_000_000),top('doDecode',600_000),top('SkCodec::getPixels',600_000)]
    cause=running_clues.mechanism(rows,254_000_000,1_000_000)
    assert cause['root_cause_id']=='image_decode' and cause['impact_duration_ms']==1.2
    assert cause['investigation_detail']['marker_count']==2
    assert running_clues.mechanism(rows[:1],254_000_000,1_000_000) is None
    assert running_clues.mechanism(rows[1:2],254_000_000,1_000_000) is None
    for row in rows:row['running_delta_ns']=-1
    assert running_clues.mechanism(rows,254_000_000,1_000_000,paired=True) is None
