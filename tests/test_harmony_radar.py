from perfsage.vnext.jank_detection import detect
from perfsage.vnext.platform_scope import select_platform_metrics


def raw(duration=101, filter_type=0, parent_id=1):
    return {'functions': {'10': [
        dict(id=0,parent_id=None,name='H:ReceiveVsync name:WM_15255 dataCount: 24bytes now:100 expectedEnd: 200 vsyncId:2651, fd:48|M0538',start_ns=100,end_ns=200),
        dict(id=1,parent_id=0,name='H:OnVsyncEvent now:100',start_ns=100,end_ns=200),
        dict(id=2,parent_id=parent_id,name='H:JANK_FRAME_UNFILTERED: skipppedFrameTime=%s(ms), windowName=photos0, filterType=%s,vsyncTime=100(ns), timestamp=190(ns), pageName=com.huawei.hmos.photos.phone.index.nav_dest_HomePage|I62'%(duration,filter_type),start_ns=190,end_ns=191)]}}


def run(value, details=None):
    return detect(value,dict(source_id='trace',side='target'),dict(mode='jank_event_sync'),details)


def test_harmony_radar_ancestry_and_page():
    details={};records=run(raw(),details)
    assert len(records)==1
    scope=records[0]['scope']
    assert scope['vsync_id']==2651 and scope['platform']=='openharmony'
    assert scope['page_name']=='com.huawei.hmos.photos.phone.index.nav_dest_HomePage|I62'
    assert records[0]['locations'][0]['start']==100
    assert details['harmony_page_counts']=={scope['page_name']:1}
    assert select_platform_metrics(records,'aosp')[0]==[]
    assert select_platform_metrics(records,'harmony')[0]==records


def test_strict_threshold_and_filter():
    assert run(raw(100))==[]
    assert run(raw(150,4))==[]
    assert run(raw(100.1))


def test_no_temporal_guess_and_cycle():
    assert run(raw(parent_id=None))==[]
    value=raw();value['functions']['10'][1]['parent_id']=1
    assert run(value)==[]


def test_duplicate_events_count_one_frame():
    value=raw();duplicate=dict(value['functions']['10'][-1],id=3)
    value['functions']['10'].append(duplicate)
    details={};records=run(value,details)
    assert len(records)==1 and len(records[0]['scope']['radar_events'])==2
    assert sum(details['harmony_page_counts'].values())==1
