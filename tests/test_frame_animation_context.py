

def marker(start=100,end=200,async_marker=True,uid=1):
    return dict(name='H:LAUNCHER_APP_LAUNCH_FROM_ICON, com.ohos.sceneboard, /ets/pages/EntryView, 123, IMPLICIT_ANIMATOR, uid%d'%uid,
                start_ns=start,end_ns=end,async_marker=async_marker)


def frame(start):
    return dict(_vnext_start_ns=start,_vnext_end_ns=start+10)














