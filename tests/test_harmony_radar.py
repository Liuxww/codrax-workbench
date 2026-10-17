from perfsage.vnext.platform_scope import select_platform_metrics


def raw(duration=101, filter_type=0, parent_id=1):
    return {'functions': {'10': [
        dict(id=0,parent_id=None,name='H:ReceiveVsync name:WM_15255 dataCount: 24bytes now:100 expectedEnd: 200 vsyncId:2651, fd:48|M0538',start_ns=100,end_ns=200),
        dict(id=1,parent_id=0,name='H:OnVsyncEvent now:100',start_ns=100,end_ns=200),
        dict(id=2,parent_id=parent_id,name='H:JANK_FRAME_UNFILTERED: skipppedFrameTime=%s(ms), windowName=photos0, filterType=%s,vsyncTime=100(ns), timestamp=190(ns), pageName=com.huawei.hmos.photos.phone.index.nav_dest_HomePage|I62'%(duration,filter_type),start_ns=190,end_ns=191)]}}
