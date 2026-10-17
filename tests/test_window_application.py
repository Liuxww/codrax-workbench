from copy import deepcopy


def frame(tid,left=0,right=10000000,name='app'):
    return dict(thread_id=tid,thread_name=name,start_ns=left,end_ns=right)














