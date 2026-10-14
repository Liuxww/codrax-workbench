import random
import pytest
from perfsage.analysis import rules,sleep_kernel
from perfsage.analysis.decision_kernel import supports


def test_priority_decisions_and_diagnostics_match_python_oracle(monkeypatch):
    if not supports('perfsage_blocker_priority'):pytest.skip('Sleep investigation kernel unavailable')
    original=sleep_kernel.priority;rng=random.Random(812)
    semantics=(None,'linux_sched_lower_number_is_higher','aosp_sched_lower_number_is_higher',
               'harmony_sched_lower_number_is_higher','higher_number_is_higher','unknown')
    for _ in range(300):
        main=dict(priority_semantics=rng.choice(semantics),target_scheduler_priority=rng.choice((None,0,100,120)))
        blocker=dict(priority_semantics=rng.choice(semantics),target_scheduler_priority=rng.choice((None,0,100,120)),
            target_runnable_priority_durations=[dict(scheduler_priority=rng.choice((None,100,120)),duration_ns=rng.randrange(30)) for _ in range(3)])
        states={s:rng.randrange(50) for s in ('running','runnable','sleep','d','io')}
        nested=rng.choice((None,dict(mechanism='priority_inversion',status='supported',reason='original'),
                           dict(mechanism='unknown',status='insufficient',reason='scheduler_evidence_missing')))
        monkeypatch.setattr(sleep_kernel,'priority',lambda *args:None)
        expected=rules._classify_blocker_priority(main,blocker,states,nested)
        monkeypatch.setattr(sleep_kernel,'priority',original)
        assert rules._classify_blocker_priority(main,blocker,states,nested)==expected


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


def test_d_caller_scope_matches_existing_union_and_rejection(monkeypatch):
    if not supports('perfsage_d_wait_scope'):pytest.skip('kernel wait scope unavailable')
    from perfsage.analysis import kernel_wait_scope
    from perfsage.analysis.decision_models import StateEvidence,StateDecision
    rng=random.Random(111);entry=kernel_wait_scope.d_wait
    for _ in range(100):
        rows=[]
        for i in range(30):
            left=rng.randrange(30);right=rng.randrange(30,60)
            rows.append(dict(caller=rng.choice(('futex_wait+0x1','mutex_lock','',None)),
                wait_start_ns=left if i%3 else None,wait_end_ns=right if i%3 else None,
                duration_ns=rng.randrange(-3,20),resolved_wait_state=rng.choice((None,'d','sleep')),
                io_wait=rng.choice((0,1,None))))
        rows.append(dict(caller=None,duration_ns='ignored-invalid'))
        result=dict(kernel_wait_context=dict(blocked_reasons=rows))
        evidence=StateEvidence({},result,{}, {},{},1,0,{}, {})
        initial=StateDecision('kernel_wait','candidate','original')
        monkeypatch.setattr(kernel_wait_scope,'d_wait',lambda *args:None)
        expected=rules._analyze_d(evidence,initial)
        monkeypatch.setattr(kernel_wait_scope,'d_wait',entry)
        assert rules._analyze_d(evidence,initial)==expected
