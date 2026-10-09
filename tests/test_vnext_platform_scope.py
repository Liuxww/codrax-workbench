import pytest
from perfsage.vnext.platform_scope import select_platform_metrics
from perfsage.vnext.jank_detection import detect


def test_explicit_platform_preserves_unknown_and_non_frame_facts():
    rows=[dict(source_id='trace',metric_kind='jank',scope=dict(platform=platform),record_id=str(i))
          for i,platform in enumerate(('aosp','android','harmony','openharmony',None,'unrecognized'))]
    rows.append(dict(source_id='trace',metric_kind='startup',scope=dict(platform='harmony')))
    aosp,summary=select_platform_metrics(rows,'aosp')
    assert [row.get('record_id') for row in aosp]==['0','1','4','5',None]
    assert summary['trace']['unclassified_platform_metrics']==2
    assert summary['trace']['metrics_outside_scope']==2
    harmony,_=select_platform_metrics(rows,'harmony')
    assert [row.get('record_id') for row in harmony]==['2','3','4','5',None]
    assert select_platform_metrics(rows,'all')==(rows,{})


def test_actual_aosp_detector_records_obey_scope():
    raw=dict(functions={'10':[dict(id=0,parent_id=None,name='Choreographer#doFrame 42',start_ns=100_000_000,end_ns=140_000_000)]})
    records=detect(raw,dict(source_id='trace',side='target'),dict(mode='frame_duration',refresh_hz=60))
    assert records
    assert select_platform_metrics(records,'aosp')[0]==records
    selected,summary=select_platform_metrics(records,'harmony')
    assert selected==[] and summary['trace']['metrics_outside_scope']==len(records)


def test_unknown_fence_platform_cannot_erase_observed_anomaly():
    fence=dict(source_id='trace',metric_kind='jank',metric_definition_id='present_fence',is_anomalous=True,scope={})
    for platform in ('aosp','harmony'):
        selected,summary=select_platform_metrics([fence],platform)
        assert selected==[fence] and summary['trace']['unclassified_platform_metrics']==1


def test_invalid_platform_rejected():
    with pytest.raises(ValueError):select_platform_metrics([],'guess')
