"""Typed source facts through the actual public-lifecycle C++ source and query path."""
from copy import deepcopy
import pytest
from perfsage.analysis.explanations import collect_evidence,investigate
from test_deterministic_explanations import fixture
from test_public_mechanisms import MS


def raw_source():
    _,_,raw=fixture('binder transaction','sleep')
    raw['functions']={str(t):[dict(id=0,parent_id=None,name='sqlite3_step' if t==30 else 'HandleRequest',
        start_ns=0,end_ns=20*MS,source_lines=[1,2])] for t in (10,20,30)}
    raw['functions']['10'][0]['name']='binder transaction'
    raw['states']={'10':[[0,20*MS,'sleep',1,2,0]],
        '20':[[2*MS,5*MS,'running',1,2,1],[5*MS,16*MS,'sleep',2,3,1],[16*MS,18*MS,'running',3,4,1]],
        '30':[[6*MS,15*MS,'running',1,2,2]]}
    raw['thread_process_ids']={str(t):t for t in (10,20,30)}
    raw['thread_lifecycles']={str(t):[dict(start_ns=0,end_ns=None,incarnation=1)] for t in (10,20,30)}
    raw['thread_names'].update({'10':'app.main','20':'service','30':'database'})
    raw['first_ns']=0;raw['last_ns']=20*MS;raw['binder_events']=[]
    return raw


def event(stamp,tid,transaction,*,receive=False,reply=0,dest=0,flags=0):
    return dict(timestamp_ns=stamp*MS,emitter_tid=tid,transaction=transaction,source_line=stamp+1,
        event='binder_transaction_received' if receive else 'binder_transaction',reply=reply,
        dest_thread=dest,dest_proc=dest,flags=flags)


def call(raw,caller,worker,identity,sent,received,replied,done,flags=0):
    raw['binder_events'].extend([event(sent,caller,identity,dest=worker,flags=flags),
        event(received,worker,identity,receive=True),event(replied,worker,identity+1000,reply=1,dest=caller),
        event(done,caller,identity+1000,receive=True)])


def nested():
    raw=raw_source();call(raw,10,20,1,1,2,18,19);call(raw,20,30,2,5,6,15,16)
    return raw




















def ffrt_source():
    raw=raw_source();raw['binder_events']=[]
    raw['thread_process_ids']['20']=10
    raw['functions']['10']=[dict(id=0,parent_id=None,name='P[sq_4]|18446744073709551615',start_ns=MS,end_ns=MS+1,
        marker_complete=True,source_lines=[1,2])]
    raw['functions']['20']=[dict(id=0,parent_id=None,name='FFRTwork|18446744073709551615',start_ns=2*MS,end_ns=5*MS,
        marker_complete=True,source_lines=[3,4]),dict(id=1,parent_id=None,name='FFRTwork|18446744073709551615',
        start_ns=10*MS,end_ns=15*MS,marker_complete=True,source_lines=[5,6])]
    return raw












def add_wake(raw,stamp=8*MS,name='FFWK|18446744073709551615',tid='10',**extra):
    raw['functions'].setdefault(tid,[]).append(dict(id=9,parent_id=None,name=name,start_ns=stamp,
        end_ns=stamp+1,marker_complete=True,source_lines=[9,10],**extra))












def block_source(name='FFBKmtx|18446744073709551615',stamp=4*MS):
    raw=ffrt_source()
    raw['functions']['20'].append(dict(id=7,parent_id=0,name=name,start_ns=stamp,end_ns=stamp+100,
        marker_complete=True,source_lines=[7,8]))
    return raw


















