import random
import pytest
from perfsage.analysis import rules,sleep_kernel
from perfsage.analysis.decision_kernel import supports



def test_sleep_plan_preserves_java_precedence_joint_wait_and_cycle_depth():
    if not supports('perfsage_sleep_investigation_plan'):pytest.skip('Sleep coordinator unavailable')
    observation=dict(thread_id=1)
    top=dict(thread_id=2,contribution_ns=50,result=dict(states_ns={'sleep':50}))
    java=dict(impact_duration_ns=20)
    assert sleep_kernel.plan(observation,top,java,[{}],False,8).tolist()==[1,0]
    assert sleep_kernel.plan(observation,top,java,[{}],True,8).tolist()==[2,0]
    assert sleep_kernel.plan(observation,dict(top,thread_id=1),None,[],False,8).tolist()==[2,1]
    assert sleep_kernel.plan(observation,top,None,[],False,0).tolist()==[2,2]
    assert sleep_kernel.plan(observation,dict(top,waiting_thread_id=3),None,[],False,8).tolist()==[2,0]


def test_temporal_leaf_and_binder_parent_use_encoded_tree():
    if not supports('perfsage_blocked_leaves_many'):pytest.skip('temporal leaf kernel unavailable')
    from perfsage.analysis.trace_context import register
    from perfsage.interval_ops import StateDurationOperator
    from perfsage.trace_pipeline_vnext import _blocked_leaf
    from perfsage.analysis.frame_scope import blocked_call
    rng=random.Random(171)
    for _ in range(100):
        functions=[dict(id=i,parent_id=None if i%4==0 else i-1,
            name=rng.choice(('binder transaction','H:binder transaction','C|counter','work','view','')),
            start_ns=rng.randrange(50),end_ns=rng.randrange(50,101)) for i in range(30)]
        context=register(functions,StateDurationOperator([(0,101,'running')],
            ('running','runnable','sleep','d','io')))
        batch=context.query([(0,101)])
        rows=[dict(row,complete=True,states_ns={'running':row['end_ns']-row['start_ns']}) for row in functions]
        encoded=batch.attach(rows,0)
        a,b=sorted((rng.randrange(100),rng.randrange(100)))
        expected=_blocked_leaf(rows,a,b);parent=blocked_call(rows,expected)
        output=sleep_kernel.blocked_leaf(encoded,a,b)
        assert (encoded[int(output[0])] if output[0]>=0 else None)==expected
        assert (encoded[int(output[1])] if output[1]>=0 else None)==parent
