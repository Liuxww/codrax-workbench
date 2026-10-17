"""Counters/async markers cannot supply function cost or blocking attribution."""
from copy import deepcopy
import pytest

from perfsage.trace_markers import is_non_stack_marker
from perfsage.analysis import rules


def call(identity,name,parent=None,**fields):
    return dict(id=identity,parent_id=parent,name=name,start_ns=0,end_ns=20_000_000,
                complete=True,marker_complete=True,states_ns={'running':20_000_000},**fields)
