"""One source tree serves all Sleep episodes without changing leaf identity."""
import random
import pytest
from perfsage.analysis import sleep_kernel
from perfsage.analysis.decision_kernel import supports
from perfsage.analysis.trace_context import register
from perfsage.interval_ops import StateDurationOperator
from perfsage.trace_pipeline_vnext import _blocked_leaf
from perfsage.analysis.frame_scope import blocked_call


def encoded(rows):
    context=register(rows,StateDurationOperator([(0,1000,'running')],('running','runnable','sleep','d','io')))
    result=context.query([(0,1000)])
    return result.attach(rows,0)


def test_batch_matches_independent_oracle_and_submits_once(monkeypatch):
    if not supports('perfsage_blocked_leaves_many'):pytest.skip('batched leaf unavailable')
    rng=random.Random(218);original=sleep_kernel._bound;calls=[]
    def bound(library,name,signature):
        function=original(library,name,signature)
        if name!='perfsage_blocked_leaves_many':return function
        def invoke(*args):calls.append(int(args[7]));return function(*args)
        return invoke
    monkeypatch.setattr(sleep_kernel,'_bound',bound)
    for _ in range(30):
        rows=[dict(id=i,parent_id=None if i%4==0 else i-1,
            name=rng.choice(('binder transaction','H:binder transaction','C|counter','work','view','')),
            start_ns=rng.randrange(50),end_ns=rng.randrange(50,101)) for i in range(30)]
        scopes=[tuple(sorted((rng.randrange(101),rng.randrange(101)))) for _ in range(30)]
        functions=encoded(rows);before=len(calls)
        outputs=sleep_kernel.blocked_leaves_many(functions,scopes)
        assert calls[before:]==[30]
        for (a,b),output in zip(scopes,outputs):
            leaf=_blocked_leaf(rows,a,b);parent=blocked_call(rows,leaf)
            assert (functions[int(output[0])] if output[0]>=0 else None)==leaf
            assert (functions[int(output[1])] if output[1]>=0 else None)==parent


def test_unsupported_window_does_not_disable_valid_siblings():
    if not supports('perfsage_blocked_leaves_many'):pytest.skip('batched leaf unavailable')
    rows=[dict(id=1,name='work',parent_id=None,start_ns=0,end_ns=100)]
    functions=encoded(rows)
    values=sleep_kernel.blocked_leaves_many(functions,[(0,50),(-1,0),(0.,50),(100,100)])
    assert values[0].tolist()==[0,0] and values[1:3]==[None,None]
    assert values[3].tolist()==[-1,-1]
    assert sleep_kernel.blocked_leaves_many(functions,[])==[]
