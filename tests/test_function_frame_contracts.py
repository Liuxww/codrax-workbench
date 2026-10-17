"""Exclusive accounting and causal/frame-linked fact boundaries."""
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage.analysis import rules


def load_cases():
    parent=dict(id=['root',1],parent_id=None,name='root',start_ns=0,end_ns=20,
                complete=True,states_ns={'running':20})
    children=[dict(id=['child',index],parent_id=['root',1],name='child',start_ns=left,
                   end_ns=right,complete=complete,states_ns={'running':right-left})
              for index,left,right,complete in [(1,2,10,True),(2,8,15,False)]]
    cases={'overlap':([parent]+children,None),
           'scheduler_intersections':([parent]+children,[dict(start_ns=0,end_ns=5),dict(start_ns=4,end_ns=20)]),
           'identity_counts':([dict(parent,call_identity={'a':[1,2]}),
                              dict(parent,call_identity={'a':[1,2]})],None),
           'unknown_identity':([dict(parent,id=None,name=None),dict(parent,id=None,name=None)],None),
           'coverage':([dict(parent,scheduler_coverage_complete=False)]+children,None),
           'child_clipping':([parent,dict(children[0],start_ns=-10,end_ns=30)],None),
           'empty':([],[])}
    return cases


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(',',':')).encode('utf-8')).hexdigest()
