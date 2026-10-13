import pytest
from perfsage.analysis.rare_marker_work import rare_marker_work
from perfsage.analysis.pipeline import frame_mechanism_results
from perfsage.frame_marker_statistics import FrameMarkerStatistics


def finding(paired=False):
    return dict(observation_id='f',metric_kind='jank',side='target',thread_id=7,start_ns=0,end_ns=100_000_000,
        scope=dict(application='test.app',platform='aosp'),
        comparison=dict(status='paired') if paired else {},
        hypotheses=[dict(status='supported',mechanism='function_load',function='measure')],
        result=dict(functions=[dict(id=1,name='measure',thread_id=7,start_ns=0,end_ns=40_000_000,
                                  complete=True,states_ns={'running':40_000_000}),
                              dict(id=2,name='RV OnLayout',thread_id=7,start_ns=40_000_000,end_ns=70_000_000,
                                  complete=True,states_ns={'running':30_000_000})]))


HISTORY={('test.app','main'):{'':100,'measure':95,'RV OnLayout':10}}


@pytest.mark.parametrize('paired',[False,True])
def test_expensive_rare_marker_available_for_both_analysis_modes(paired):
    row=finding(paired)
    output=frame_mechanism_results([row],marker_history=HISTORY)['f']
    assert any(cause['root_cause']=='RV OnLayout高负载' for cause in output)
    assert not any(cause['root_cause']=='measure高负载' for cause in output)
    assert row['hypotheses'][0]['function']=='measure'


def test_rarity_cannot_promote_tiny_missing_or_incomplete_work():
    row=finding();row['result']['functions'][1]['states_ns']['running']=200_000
    assert rare_marker_work(row,HISTORY)==[]
    assert rare_marker_work(finding(),{})==[]
    row=finding();row['result']['functions'][1]['complete']=False
    assert rare_marker_work(row,HISTORY)==[]


def test_history_is_application_scoped_and_sample_gated():
    assert rare_marker_work(finding(),{('other.app','main'):HISTORY[('test.app','main')]})==[]
    assert rare_marker_work(finding(),{('test.app','main'):{'':10,'RV OnLayout':1}})==[]


def test_parent_does_not_claim_child_running_as_rare_exclusive_work():
    row=finding();row['result']['functions'][1].update(parent_id=1,start_ns=0,end_ns=40_000_000,states_ns={'running':40_000_000})
    history={('test.app','main'):{'':100,'measure':1,'RV OnLayout':95}}
    assert rare_marker_work(row,history)==[]


def test_marker_name_index_preserves_original_evidence_order_and_limit():
    row=finding()
    row['result']['functions']=[dict(id=i,name='RV OnLayout',thread_id=7,
        start_ns=i*1_000_000,end_ns=(i+1)*1_000_000,complete=True,
        states_ns={'running':1_000_000}) for i in reversed(range(20))]
    result=rare_marker_work(row,HISTORY)
    assert len(result)==1
    assert [marker['start_ns'] for marker in result[0]['trace_markers']]==[
        i*1_000_000 for i in reversed(range(20))][:16]


def test_readonly_statistics_share_matching_counts_and_never_create_missing_db(tmp_path):
    missing=FrameMarkerStatistics(tmp_path/'missing'/'stats.sqlite')
    assert missing.snapshot_applications(['test.app'])=={} and not missing.path.parent.exists()
    store=FrameMarkerStatistics(tmp_path/'stats.sqlite')
    with store.connect() as con:
        con.executemany('INSERT INTO counts VALUES(?,?,?,?)', [('test.app','main','',100),('test.app','main','RV OnLayout',10)])
    assert store.snapshot_applications(['test.app'])[('test.app','main')]=={'':100,'RV OnLayout':10}
