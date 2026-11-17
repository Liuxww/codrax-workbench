"""A target logical thread must not cherry-pick different baseline threads."""
from test_native_frame_matching_m02 import actual_m02_candidate, isolated_marker_history
from test_native_cleanup_matching_sync import execute,frame
import pytest


def test_one_target_group_uses_one_baseline_logical_thread(tmp_path):
    result=execute(tmp_path,
        [frame(41,1.2,.08,('AlphaWork',)),frame(42,1.5,.08,('BetaWork',))],
        [frame(901,1.2,.01,('AlphaWork',),tid=300),
         frame(902,1.5,.01,('UnrelatedBeta',),tid=300),
         frame(903,1.2,.01,('UnrelatedAlpha',),tid=400),
         frame(904,1.5,.01,('BetaWork',),tid=400)])
    matching=result['analysis']['comparison_contract']['frame_matching']
    rows=matching['rows']
    assert len(rows)==2 and matching['counts']['unmatched']==0
    assert len({row['baseline_frame_ref']['thread_id'] for row in rows})==1
    assert len({row['baseline_observation_id'] for row in rows})==2


def test_whole_thread_count_precedes_individual_similarity(tmp_path):
    result=execute(tmp_path,
        [frame(41,1.2,.08,('AlphaWork',)),frame(42,1.5,.08,('BetaWork',))],
        [frame(901,1.2,.01,('AlphaWork','BetaWork'),tid=300),
         frame(902,1.2,.01,('UnrelatedAlpha',),tid=400),
         frame(903,1.5,.01,('UnrelatedBeta',),tid=400)])
    matching=result['analysis']['comparison_contract']['frame_matching']
    assert matching['counts']['unmatched']==0
    assert {row['baseline_frame_ref']['thread_id'] for row in matching['rows']}=={400}


@pytest.mark.parametrize('windowed',[False,True])
def test_global_baseline_capacity_survives_multiple_target_thread_groups(tmp_path,windowed):
    result=execute(tmp_path,
        [frame(41,1.2,.08,tid=100),frame(42,1.5,.08,tid=100),
         frame(43,1.2,.08,tid=200),frame(44,1.5,.08,tid=200)],
        [frame(901,1.2,.01,tid=300),frame(902,1.5,.01,tid=300),
         frame(903,1.7,.01,tid=300),frame(904,1.9,.01,tid=300)],windowed=windowed)
    matching=result['analysis']['comparison_contract']['frame_matching']
    rows=[row for row in matching['rows'] if row['status']!='unmatched']
    assert len(rows)==4 and matching['counts']['unmatched']==0
    assert len({row['baseline_observation_id'] for row in rows})==4
    references={row['observation_id']:row for row in matching['baseline_references']}
    for tid in (100,200):
        own=[row for row in rows if row['target_thread_identity']['thread_id']==tid]
        assert len(own)==2
        assert references[own[0]['baseline_observation_id']]['start_ns']<references[own[1]['baseline_observation_id']]['start_ns']
