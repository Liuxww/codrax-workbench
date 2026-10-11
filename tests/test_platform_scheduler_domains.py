import pytest

from perfsage.analysis.priority import (
    AOSP_PRIORITY, HARMONY_PRIORITY, LINUX_PRIORITY, lower_priority,
    low_priority_threshold, scheduler_semantics,
)
from perfsage.vnext.platform_scope import source_platform, select_platform_metrics, validate_side_platforms


def test_guest_frames_use_host_scheduler_not_android_priority_domain():
    assert scheduler_semantics({'_analysis_platform':'guest'})==HARMONY_PRIORITY
    assert scheduler_semantics({'_analysis_platform':'harmony'})==HARMONY_PRIORITY
    assert scheduler_semantics({'_analysis_platform':'aosp','next_info':{'1':[]}})==AOSP_PRIORITY
    assert scheduler_semantics({})==LINUX_PRIORITY
    assert lower_priority(130,120,AOSP_PRIORITY)
    assert lower_priority(130,120,HARMONY_PRIORITY)
    assert not lower_priority(130,120,HARMONY_PRIORITY,blocker_semantics=AOSP_PRIORITY)


def test_android_threshold_does_not_leak_to_harmony():
    policy={'low_priority_threshold':120,'aosp_low_priority_threshold':125}
    assert low_priority_threshold(policy,AOSP_PRIORITY)==125
    assert low_priority_threshold(policy,HARMONY_PRIORITY) is None
    policy['harmony_low_priority_threshold']=130
    assert low_priority_threshold(policy,HARMONY_PRIORITY)==130


def test_cross_platform_selection_is_source_local():
    config={'frame_platform_by_side':{'target':'guest','baseline':'aosp'}}
    sources=[{'source_id':'t','side':'target'},{'source_id':'b','side':'baseline'}]
    platforms={s['source_id']:source_platform(config,s) for s in sources}
    rows=[dict(source_id=s,metric_kind='jank',scope=dict(platform=p,application='test.app'))
          for s in ('t','b') for p in ('aosp','harmony')]
    kept,summary=select_platform_metrics(rows,source_platforms=platforms)
    assert len(kept)==2 and all(r['scope']['platform']=='aosp' for r in kept)
    assert summary['t']['selected_platform']=='guest'
    assert summary['b']['selected_platform']=='aosp'
    with pytest.raises(ValueError):validate_side_platforms({'target':'guest'})
    with pytest.raises(ValueError):validate_side_platforms({'target':'guest','baseline':'other'})


def test_natural_language_cross_platform_draft_order():
    from perfsage.workbench.assistant import requested_side_platforms
    assert requested_side_platforms('对比卓易通和安卓应用的丢帧')==dict(target='guest',baseline='aosp')
    assert requested_side_platforms('比较AOSP和卓易通应用')==dict(target='aosp',baseline='guest')
    assert requested_side_platforms('卓易通应用丢帧分析') is None


def test_compact_hydration_keeps_platform_even_on_reuse():
    from perfsage.trace_pipeline_vnext import _hydrate_query_facts
    raw={'_analysis_platform':'guest'}
    queries=[dict(thread_id=1,start_time_us=100,end_time_us=200)]
    selected=_hydrate_query_facts(raw,queries,reader=lambda raw,windows: {})
    assert selected['_analysis_platform']=='guest'
    raw['_analysis_platform']='aosp'
    assert _hydrate_query_facts(raw,queries)['_analysis_platform']=='aosp'


def test_cross_platform_engine_still_pairs_aosp_application_frames(tmp_path,monkeypatch):
    from perfsage.vnext.engine import create_run,analyze_run
    from perfsage.vnext import legacy_frame_matching
    monkeypatch.setenv('PERFSAGE_DISABLE_NATIVE','1')
    calls=[]
    def match(self,target,baseline,selected,*events):
        calls.append((target,baseline))
        assert target[0]['_frame_platform']==baseline[0]['_frame_platform']=='aosp'
        return [dict(alignment=dict(matches=[dict(
            target_frame_key=target[0]['trace_path_id']+'::'+target[0]['function_name'],
            baseline_frame_key=baseline[0]['trace_path_id']+'::'+baseline[0]['function_name'],score=.9,quality='high')]))]
    monkeypatch.setattr(legacy_frame_matching.InteractionFrameMatcher,'match_target_frames',match)
    def trace(path,duration,number):
        path.write_text('test.app-10 ( 10) [000] .... 1.000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=10 next_prio=120\n'
            'test.app-10 ( 10) [000] .... 1.010000: print: B|10|Choreographer#doFrame %s\n' % number+
            'test.app-10 ( 10) [000] .... %.6f: print: E\n' % (1.01+duration),encoding='utf-8')
    target=tmp_path/'target.ftrace';baseline=tmp_path/'baseline.ftrace'
    trace(target,.05,101);trace(baseline,.01,202)
    from perfsage.vnext.configuration import load_configuration
    config=load_configuration()
    config['frame_platform_by_side']={'target':'guest','baseline':'aosp'}
    run=create_run([target],tmp_path/'work',baseline=[baseline],workers=1,backend='python',
        jank_mode='frame_duration',tool_dir=tmp_path/'no-tools',
        analysis_config=config)
    result=analyze_run(run,workers=1)
    assert calls
    assert result['comparison_contract']['frame_matching']['counts']['baseline_normal']==1
    findings=result['findings']
    contexts=[f['result']['resource_context']['priority_semantics'] for f in findings if f.get('result')]
    assert HARMONY_PRIORITY in contexts
