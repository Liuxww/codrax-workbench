"""Operation intent and timeline projection from saved evidence only."""
import pytest

from perfsage.vnext.operation_story import operation_context, operation_intent, story_options


@pytest.mark.parametrize(('raw','description'),[
    ('YouTube-未知-启动应用-YouTube首页-5、点击继续，等待 5s','点击继续，等待 5s'),
    ('YouTube-未知-启动应用-YouTube首页-30、侧滑返回shorts页','侧滑返回shorts页'),
    ('直播间页面-滑动-应用内操作-直播间页面-6、滑动浏览直播间页，上滑5次，下滑5次','滑动浏览直播间页，上滑5次，下滑5次'),
    ('_侧滑返回我的页面_转场','侧滑返回我的页面'), ('ixaohongshu点击搜索按钮_转场','ixaohongshu点击搜索按钮'),
    ('_小红书启动_启动','小红书启动'), ('_facebook启动_启动','facebook启动'),
    ('未提供操作',None), ('QQ 音乐界面绘制','QQ 音乐界面绘制')])
def test_script_intent_preserves_source_and_order(raw,description):
    intent=operation_intent(dict(test_scene_name='case',atom_scene_operation=raw))
    assert intent['raw']==raw and intent['description']==description
    if '、' in raw:
        assert intent['script_step']==raw.split('、')[0].rsplit('-',1)[-1]
        assert 'operation_index' not in intent


@pytest.mark.parametrize('platform',['aosp','harmony','guest','host'])
def test_timeline_uses_real_clocks_and_only_matching_evidence(platform):
    def frame(v,time,execution='1',tid=7):
        return dict(side='target',platform=platform,source_id='s',execution=execution,thread_id=tid,
                    metric_kind='jank',vsync=v,start_ns=time,end_ns=time+1000000)
    frames={'a':frame(90,3000000),'b':frame(91,1000000),'c':frame(90,5000000,'2'),
            'd':frame(90,10000000,tid=9)}
    click=dict(kind='click',trace_point='inputClick')
    end=dict(kind='focus_change',trace_point='focusChanged')
    stages=[dict(start=dict(target=click,baseline=click),end=dict(target=end,baseline=end),windows={'s':(1000000,3000000)})]
    context=operation_context({},frames,[dict(frame_refs={'target':['a','b']},stages=stages)])
    first,second,third=context['runs']
    assert [e['vsync'] for e in first['events']]==[91,90]
    assert [e['offset_ms'] for e in first['events']]==[0,2]
    assert second['events'][0]['offset_ms']==third['events'][0]['offset_ms']==0
    assert 'inputClick' in first['events'][0]['stage'] and 'stage' not in first['events'][1]
    facts={'T1':dict(scope='observed_frame_series',side='target',source_id='s',thread_id=7,
         platform=platform,execution='1',function='draw',selected='9 帧',complete='9 帧',
         examples=[dict(saved_jank=True,calls=1,load_ns=700,vsync=90),
                   dict(saved_jank=False,calls=7,load_ns=300,vsync=95)],jank_vsyncs=[90,91])}
    controls=[dict(observation_id='a',status='normal',reason='低分兜底'),
              dict(observation_id='b',status='unmatched',reason='采集未覆盖该时段')]
    options=story_options(context,[dict(refs=['T1'])],facts,controls)
    assert set(options)=={'timeline:0','scatter:T1'}
    assert [c['status'] for c in options['timeline:0']['columns']]==['missing','weak']
    facts['T1']['complete']='7 帧'
    assert 'scatter:T1' not in story_options(context,[dict(refs=['T1'])],facts,controls)
    facts['T1']['platform']='other'
    assert not story_options(context,[dict(refs=['T1'])],facts,controls)


def test_io_wait_duration_does_not_authorize_a_request_count():
    pytest.importorskip('langgraph.graph')
    from perfsage.vnext.operation_graph import _chart_copy_issue
    row={'量测':{'F':dict(saved_io_samples=[dict(count=None)])}}
    assert _chart_copy_issue('主线程出现一次 I/O 等待',row)
    assert not _chart_copy_issue('文件、读写方向与次数均未记录',row)


def test_normal_is_the_baseline_state_not_the_target():
    pytest.importorskip('langgraph.graph')
    from perfsage.vnext.operation_graph import _chart_copy_issue
    row={'对照':{12:'normal'},'量测':{}}
    assert _chart_copy_issue('正常帧12也出现测量',row)
    assert not _chart_copy_issue('目标帧12的配对基线正常',row)


def test_complete_series_cannot_be_reported_as_missing():
    pytest.importorskip('langgraph.graph')
    from perfsage.vnext.operation_graph import _chart_context, _chart_copy_issue
    series=dict(scope='observed_frame_series',function='draw',side='baseline',
                calls=0,selected='20 帧',complete='20 帧',jank_vsyncs=[])
    row=_chart_context(dict(refs=['T1']),{'T1':series},{})
    assert _chart_copy_issue('基线可能未采集',row)
    assert not _chart_copy_issue('基线无此行为',row)
