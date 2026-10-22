from copy import deepcopy
from perfsage.vnext.application_trace_projection import special_jank


def test_explicit_startup_frame_counts_keep_sources_and_deduplicate():
    def frame(source,side,stamp,fault,kind='cold',app='app'):
        return dict(source_id=source,side=side,thread_id=1,start_ns=stamp,end_ns=stamp+1,
                    is_jank=fault,scope=dict(application_name=app,startup_type=kind))
    target=frame('t','target',1,True)
    rows=[target,target,frame('t','target',2,True),frame('b','baseline',1,False),
          frame('other','target',1,True,app='other')]
    original=deepcopy(rows)
    result=special_jank(dict(operation_frame_observations=dict(rows=rows)))
    assert result['app']==[dict(startup_type='cold',target_count=2,baseline_count=0,delta=2)]
    assert result['other'][0]['baseline_count'] is None
    assert result['other'][0]['delta'] is None
    assert rows==original


def test_case_name_does_not_infer_cold_start_and_unknown_frame_is_not_normal():
    row=dict(source_id='s',side='target',thread_id=1,start_ns=1,end_ns=2,is_jank=None,
             scope=dict(application='app',test_case_name='cold startup',startup_type='cold'))
    assert special_jank(dict(operation_frame_observations=dict(rows=[row])))=={}

    row['is_jank']=True;row['scope'].pop('startup_type')
    assert special_jank(dict(operation_frame_observations=dict(rows=[row])))=={}


def test_special_frame_types_overlap_but_remain_within_operation():
    row=dict(source_id='s',side='target',thread_id=1,start_ns=1,end_ns=2,is_jank=True,
             scope=dict(application='app',test_case_name='case',operation_index='1',operation_name='tap',
                        startup_type='cold',frame_types=['first_frame','click_frame']))
    second=deepcopy(row);second['start_ns']=3;second['end_ns']=4;second['scope']['operation_index']=2
    result=special_jank(dict(operation_frame_observations=dict(rows=[row,row,second])),by_operation=True)
    assert len(result)==2
    first=result[('app','case',1,'tap')]
    assert len(first)==3 and all(item['target_count']==1 for item in first)
