"""Publication advice cannot upgrade missing native evidence into proof."""
from copy import deepcopy

from perfsage.vnext.publication_metadata import native_limitations,source_collection_advice


def test_limitations_preserve_order_and_distinguish_converter_diagnostics():
    rows=[dict(thread_selection={'truncated':True},
               result={'wakeup_source_graph':{'status':'budget_exhausted'}})]
    saved=dict(sources=[],findings=rows,present_fence_quality=[{'status':'partial'}],
               fragment_inventory={'status':'budget_exhausted'},
               io_conversion={'enabled':True,'requested':0,'status':'failed'})
    config={'present_fence':{'adapter':{'event_names':['present']}},
            'jank_detection':{'mode':'external'}}
    result=native_limitations(saved,config)
    assert result[-5:]==['io_file_identity_conversion_failed','present_fence_trace_adapter_partial',
        'unlabelled_fragment_materialization_budget_exhausted','metric_thread_investigation_budget_truncated',
        'wakeup_graph_budget_exhausted_frontier_saved']


def test_missing_and_partial_source_coverage_remain_explicit():
    result=dict(sources=[dict(source_id='missing'),dict(source_id='partial',
        fact_family_coverage=dict(families=dict(scheduler=dict(complete=False,status='partial'))))],
        findings=[],limitations=['existing_native_caveat'])
    before=deepcopy(result)
    limitations=native_limitations(result,{'jank_detection':{'mode':'frame_duration'}})
    assert limitations[:3]==['existing_native_caveat','native_fact_family_coverage_unavailable',
                             'native_fact_family_coverage_partial']
    assert 'text_ftrace_subset' not in limitations
    assert 'lock_owner_not_supported' not in limitations
    assert result==before


def test_complete_saved_inventory_is_used_without_trace_queries():
    result=dict(sources=[dict(source_id='a')],findings=[],fragment_inventory=dict(sources=[
        dict(identity=dict(source_id='a'),fact_family_coverage=dict(families=dict(
            scheduler=dict(complete=True,status='available_empty'))))]))
    limitations=native_limitations(result,{'jank_detection':{'mode':'frame_duration'}})
    assert not any(row.startswith('native_fact_family_coverage_') for row in limitations)
    assert 'io_file_identity_conversion_not_configured' in limitations


def test_collection_advice_is_not_evidence_and_preserves_source_identity():
    source=dict(source_id='a',side='baseline',fact_format='openharmony_sys',
                fact_family_coverage=dict(families={}))
    before=deepcopy(source)
    projected=source_collection_advice([source])[0]
    assert projected['dfx_evidence_requirements']
    assert projected['source_id']=='a' and projected['side']=='baseline'
    assert projected['fact_family_coverage']==source['fact_family_coverage']
    assert 'validation_complete' not in projected
    assert source==before
