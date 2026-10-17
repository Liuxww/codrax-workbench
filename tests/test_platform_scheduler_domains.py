import pytest

from perfsage.vnext.platform_scope import source_platform, select_platform_metrics, validate_side_platforms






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




