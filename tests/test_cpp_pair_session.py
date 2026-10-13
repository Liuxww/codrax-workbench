import random
import pytest
from perfsage.analysis.paired_kernel import create,STATES
from perfsage.analysis.decision_kernel import supports


def test_raw_pair_session_preserves_conservative_budget_and_ties():
    if not supports('perfsage_pair_session_create'):pytest.skip('pair coordinator unavailable')
    rng=random.Random(625)
    for _ in range(200):
        base={s:rng.randrange(100)*1000000 for s in STATES}
        target={s:base[s]+rng.randrange(-20,100)*1000000 for s in STATES}
        target={s:max(0,v) for s,v in target.items()}
        td,bd=sum(target.values()),sum(base.values());delta=td-bd
        threshold=rng.randrange(1,30)*1000000
        left=dict(start_ns=0,end_ns=td,result=dict(states_ns=target))
        right=dict(start_ns=0,end_ns=bd,result=dict(states_ns=base))
        session=create(left,right,threshold,[False,False,True,True])
        order=sorted(STATES,key=lambda s:-(target[s]-base[s]))
        plan=[s for s in order if target[s]-base[s]>=threshold]
        assert [STATES[int(i)] for i in session.plan[2:7]]==order
        explained=0;impacts=[]
        for state in session.states():
            assert state==plan.pop(0)
            amounts=[rng.randrange(100)*1000000 for _ in range(rng.randrange(6))]
            candidates=[i for i,a in enumerate(amounts) if a>=threshold]
            index=max(candidates,key=lambda i:amounts[i]) if candidates else -1
            amount=min(amounts[index],target[state]-base[state],max(0,delta-explained)) if index>=0 else 0
            accept=index>=0 and amount>=threshold
            assert session.witness(amounts).tolist()==[index,amount,int(accept)]
            if accept:explained+=amount;impacts.append(amount)
        final=session.finish()
        assert final[1:3].tolist()==[explained,max(0,delta-explained)]
        assert final[4:4+len(impacts)].tolist()==sorted(range(len(impacts)),key=lambda i:-impacts[i])


def test_pair_guards_keep_precedence_and_unsupported_fact_fallback():
    if not supports('perfsage_pair_session_create'):pytest.skip('pair coordinator unavailable')
    a=dict(start_ns=0,end_ns=2,result=dict(states_ns={s:0 for s in STATES}))
    b=dict(start_ns=0,end_ns=1,result=dict(states_ns={s:0 for s in STATES}))
    for flags,code in (([1,1,0,0],1),([0,1,0,0],2),([0,0,0,0],4)):
        session=create(a,b,2,flags)
        assert session.plan[0]==code and list(session.states())==[]
    assert create(dict(a,end_ns=10**18),b,2,[0,0,1,1]) is None
