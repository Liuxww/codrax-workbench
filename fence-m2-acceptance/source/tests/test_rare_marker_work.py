import pytest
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












def test_readonly_statistics_share_matching_counts_and_never_create_missing_db(tmp_path):
    missing=FrameMarkerStatistics(tmp_path/'missing'/'stats.sqlite')
    assert missing.snapshot_applications(['test.app'])=={} and not missing.path.parent.exists()
    store=FrameMarkerStatistics(tmp_path/'stats.sqlite')
    with store.connect() as con:
        con.executemany('INSERT INTO counts VALUES(?,?,?,?)', [('test.app','main','',100),('test.app','main','RV OnLayout',10)])
    assert store.snapshot_applications(['test.app'])[('test.app','main')]=={'':100,'RV OnLayout':10}
