import random
import pytest
from perfsage.analysis.paired_kernel import decide_many,STATES
from perfsage.analysis.decision_kernel import supports


def decide(*request):
    return decide_many([request])[0]


@pytest.fixture(autouse=True)
def native_pair():
    if not supports('perfsage_decide_pairs'):pytest.skip('pair decision unavailable')
    from perfsage.interval_ops import native_library
    from perfsage.analysis.decision_kernel import _bound
    if _bound(native_library(),'perfsage_pair_decision_abi',())()!=2:pytest.skip('raw candidate ABI unavailable')


def test_raw_pair_decision_preserves_conservative_budget_and_ties():
    rng=random.Random(625)
    for _ in range(200):
        base={s:rng.randrange(100)*1000000 for s in STATES}
        target={s:max(0,base[s]+rng.randrange(-20,100)*1000000) for s in STATES}
        td,bd=sum(target.values()),sum(base.values());delta=td-bd
        threshold=rng.randrange(1,30)*1000000
        left=dict(start_ns=0,end_ns=td,result=dict(states_ns=target))
        right=dict(start_ns=0,end_ns=bd,result=dict(states_ns=base))
        order=sorted(STATES,key=lambda s:-(target[s]-base[s]))
        plan=[s for s in order if target[s]-base[s]>=threshold]
        candidates={s:[rng.randrange(100)*1000000 for _ in range(rng.randrange(6))] for s in STATES}
        decision=decide(left,right,threshold,[False,False,True,True],candidates)
        assert [STATES[int(i)] for i in decision['plan'][2:7]]==order
        explained=0;impacts=[]
        for state in plan if delta>=threshold else []:
            amounts=candidates[state]
            eligible=[i for i,a in enumerate(amounts) if a>=threshold]
            index=max(eligible,key=lambda i:amounts[i]) if eligible else -1
            amount=min(amounts[index],target[state]-base[state],max(0,delta-explained)) if index>=0 else 0
            accept=index>=0 and amount>=threshold
            assert decision['witnesses'][STATES.index(state)].tolist()==[index,amount,int(accept)]
            if accept:explained+=amount;impacts.append(amount)
        final=decision['final']
        assert final[1:3].tolist()==[explained,max(0,delta-explained)]
        assert final[4:4+len(impacts)].tolist()==sorted(range(len(impacts)),key=lambda i:-impacts[i])


def test_pair_guards_keep_precedence_and_unsupported_fact_fallback():
    a=dict(start_ns=0,end_ns=2,result=dict(states_ns={s:0 for s in STATES}))
    b=dict(start_ns=0,end_ns=1,result=dict(states_ns={s:0 for s in STATES}))
    for flags,code in (([1,1,0,0],1),([0,1,0,0],2),([0,0,0,0],4)):
        result=decide(a,b,2,flags,{'running':[100]})
        assert result['plan'][0]==code and result['final'][3]==0
    assert decide(dict(a,end_ns=10**18),b,2,[0,0,1,1],{}) is None


def test_batch_one_call_and_unsupported_siblings(monkeypatch):
    import perfsage.analysis.paired_kernel as kernel
    a=dict(start_ns=0,end_ns=100,result={'states_ns':{'running':100}})
    b=dict(start_ns=0,end_ns=10,result={'states_ns':{'running':10}})
    rows=[(a,b,2,[0,0,1,1],{'running':[90]})]*3
    rows.insert(1,(dict(a,end_ns=10**18),b,2,[0,0,1,1],{}))
    bound=kernel._bound;calls=[]
    def record(library,name,signature):
        function=bound(library,name,signature)
        if name!='perfsage_decide_pairs':return function
        def execute(*args):calls.append(int(args[1]));return function(*args)
        return execute
    monkeypatch.setattr(kernel,'_bound',record)
    results=decide_many(rows)
    assert calls==[3] and results[1] is None
    assert [result['final'][1] for result in results if result is not None]==[90]*3


@pytest.mark.parametrize('invalid',['threshold','contribution_overflow'])
def test_invalid_later_request_leaves_complete_batch_outputs_untouched(invalid):
    import ctypes
    import numpy as np
    from perfsage.interval_ops import native_library
    from perfsage.analysis.paired_kernel import _Request,_IP
    from perfsage.analysis.decision_kernel import _bound
    states=np.asarray([100]*5+[10]*5,dtype=np.int64)
    flags=np.asarray([0,0,1,1],dtype=np.int64)
    candidates=[np.asarray([[0,0,2**63-1,-1 if i==1 and invalid=='contribution_overflow' else 0]],dtype=np.int64)
                for i in range(2)]
    outputs=[np.full(n,99,dtype=np.int64) for n in (12,15,9,1,12,15,9,1)]
    ptr=lambda x:x.ctypes.data_as(_IP)
    requests=(_Request*2)(*[_Request(ptr(states),500,50,0 if i==1 and invalid=='threshold' else 2,
        ptr(flags),ptr(candidates[i]),1,*[ptr(x) for x in outputs[i*4:i*4+4]]) for i in range(2)])
    function=_bound(native_library(),'perfsage_decide_pairs',(ctypes.POINTER(_Request),ctypes.c_size_t))
    assert function(requests,2)==2
    assert all((x==99).all() for x in outputs)


def test_maximum_candidate_contribution_is_clipped_without_overflow():
    a=dict(start_ns=0,end_ns=100,result={'states_ns':{'running':100}})
    b=dict(start_ns=0,end_ns=10,result={'states_ns':{'running':10}})
    result=decide(a,b,2,[0,0,1,1],{'running':[2**63-1]})
    assert result['witnesses'][0].tolist()==[0,90,1]
    assert result['final'][1:3].tolist()==[90,0]


def test_raw_dual_measurements_match_quantified_oracle_and_guard_overflow():
    rng=random.Random(425)
    a=dict(start_ns=0,end_ns=100,result={'states_ns':{'running':100}})
    b=dict(start_ns=0,end_ns=10,result={'states_ns':{'running':10}})
    for _ in range(100):
        values=[(rng.randrange(-200,200),rng.randrange(-200,200)) for _ in range(12)]
        expected=[max(0,left-right) for left,right in values]
        raw=decide(a,b,2,[0,0,1,1],{'running':values})
        quantified=decide(a,b,2,[0,0,1,1],{'running':expected})
        assert raw['candidate_amounts']['running']==expected
        for key in ('plan','witnesses','final'):assert (raw[key]==quantified[key]).all()
    assert decide(a,b,2,[0,0,1,1],{'running':[(2**63-1,-1)]}) is None
    assert decide(a,b,2,[0,0,1,1],{'running':[(-2**63,2**63-1)]})['candidate_amounts']['running']==[0]
