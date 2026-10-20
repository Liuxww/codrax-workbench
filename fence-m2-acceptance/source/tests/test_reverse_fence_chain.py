import pytest


def fixture(platform='guest'):
    raw=dict(thread_names={'10':'com.test.app','11':'RenderThread','20':'surfaceflinger',
        '30':'render_service','31':'RSUniRenderThre','32':'CompThread_0','33':'PresentFence_0'},
        thread_process_ids={'10':10,'11':10,'20':20,'30':30,'31':30,'32':30,'33':30},functions={})
    def add(tid,name,a,b,parent=None):
        rows=raw['functions'].setdefault(str(tid),[])
        identity=sum(map(len,raw['functions'].values()))
        rows.append(dict(id=identity,parent_id=parent,name=name,start_ns=a,end_ns=b))
        return identity
    if platform=='guest':
        add(10,'Choreographer#doFrame 45',10,80)
        draw=add(11,'DrawFrames 45',40,90)
        add(11,'eglSwapBuffersWithDamageKHR',70,90,draw)
        add(20,'postComposition',100,110)
    else:
        app=add(10,'H:ReceiveVsync name:WM_1 vsyncId:45',10,90)
        add(10,'H:MarshRSTransactionData cmdCount:4, transactionFlag:[10,6]',60,70,app)
    main=add(30,'H:ReceiveVsync name:rs vsyncId:99',120,150)
    if platform=='harmony':add(30,'H:RSMainThread::ProcessCommandUni [10,6]',130,140,main)
    add(31,'H:Render vsyncId:99',160,200)
    comp=add(32,'H:CommitLayers rate:60,vsyncId:99,size:1',210,230)
    add(32,'H:PresentFence_0 50',215,220,comp)
    add(33,'H:Waiting for PresentFence_0 50',225,250)
    prior=add(32,'H:CommitLayers vsyncId:98',0,1)
    add(32,'H:PresentFence_0 49',0,1,prior)
    add(33,'H:Waiting for PresentFence_0 49',0,5)
    return raw
