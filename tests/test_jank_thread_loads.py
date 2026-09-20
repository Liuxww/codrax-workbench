from perfsage.system_perspectives import compare_jank_thread_loads
from perfsage.scoped_preview import system_tables


def sample(side,key,value,jank=True,name='system / Worker'):
    return dict(side=side,frame_key=key,is_jank=jank,available=['load'],
                values=[dict(kind='load',name=name,value=value)] if value is not None else [])


def test_compare_jank_windows_excludes_normal_and_deduplicates_frames():
    data=[sample('target','a',40),sample('target','b',20),sample('target','normal',900,False),
          sample('baseline','c',10),sample('target','a',40)]
    result=compare_jank_thread_loads(data)[0]
    assert result['target']==30 and result['baseline']==10 and result['delta']==20
    assert result['target_frames']==2 and result['baseline_frames']==1
    assert result['frame_delta']==1
    html=system_tables(data)
    assert '目标出现丢帧数' in html and '高负载线程 · 丢帧窗口对比' in html


def test_absent_from_top_list_does_not_mean_zero_load():
    row=compare_jank_thread_loads([sample('target','a',40),sample('baseline','b',None)])[0]
    assert row['baseline'] is None and row['delta'] is None
    assert row['status']=='仅目标有记录'


def test_unknown_jank_membership_is_not_inferred():
    data=sample('target','a',40)
    del data['is_jank']
    assert compare_jank_thread_loads([data])==[]
