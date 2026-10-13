from copy import deepcopy
import random
import pytest
from perfsage.analysis import explanations,supplementary_kernel,frame_kernel,rules,mechanism_kernel
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def require_kernel():
    if not supports('perfsage_analyze_supplementary_work'):pytest.skip('supplementary work kernel not installed')


def test_complete_explanations_match_existing_path(monkeypatch):
    rng=random.Random(529);entry=supplementary_kernel.analyze;ms=1_000_000
    names=('sqlite3_step','SQLiteConnectionPool.waitForConnection','fsync','JSON.parse',
           'BrotliDecoderDecompress','Cipher.doFinal','std::sort','SuspendAll','handle_mm_fault',
           'direct reclaim','BinderProxy.transact','ordinary')
    for _ in range(100):
        functions=[]
        for i in range(15):
            a=rng.randrange(80)*ms;b=a+rng.randrange(1,30)*ms
            row=dict(id=i,name=rng.choice(names),start_ns=a,end_ns=b,
                thread_id=rng.choice((10,10,20)),marker_complete=rng.choice((True,True,False)),
                state_intervals_ns={state:[(a,b)] if rng.randrange(2) else [] for state in supplementary_kernel.STATES})
            functions.append(row)
        finding=dict(thread_id=10,start_ns=0,end_ns=100*ms,result=dict(functions=functions,
            scenario_evidence={'endpoint_pairs':[dict(transaction='x',start_ns=25*ms,end_ns=75*ms,evidence_lines=[1,2])]}))
        before=deepcopy(finding)
        packet=supplementary_kernel.prepare(finding,finding['result'],{})
        assert packet is not None and supplementary_kernel.execute(packet) is not None
        actual=explanations.investigate(finding,include_existing=False)
        monkeypatch.setattr(supplementary_kernel,'analyze',lambda *args:None)
        expected=explanations.investigate(finding,include_existing=False)
        monkeypatch.setattr(supplementary_kernel,'analyze',entry)
        assert actual==expected
        assert before==finding


def test_supplementary_work_is_included_in_frame_computation(monkeypatch):
    finding=dict(thread_id=10,start_ns=0,end_ns=100_000_000,observation_id='frame')
    facts=mechanism_kernel.MechanismFacts(dict(states_ns={'running':100_000_000},functions=[dict(
        name='sqlite3_step',id=1,parent_id=None,start_ns=0,end_ns=100_000_000,complete=True,
        state_intervals_ns={'running':[(0,100_000_000)]},states_ns={'running':100_000_000})]))
    rules.analyze_observation(finding,dict(result=facts))
    def unexpected(*args,**kwargs):raise AssertionError('supplementary repeated numeric investigation')
    monkeypatch.setattr(supplementary_kernel,'execute',unexpected)
    output=supplementary_kernel.analyze(finding,facts,{})
    assert output[0][0]['root_cause_id']=='database_query'
    assert output[0][0]['impact_duration_ms']==100


def test_empty_and_nonmatching_legacy_records_keep_validation_contract():
    finding=dict(thread_id=10,start_ns=0,end_ns=100_000_000)
    assert supplementary_kernel.execute(supplementary_kernel.prepare(finding,{'functions':[{'name':'ordinary'}]},{}))==([],[],[])
    assert supplementary_kernel.prepare(finding,{'functions':[{'name':'sqlite3_step'}]}, {}) is None


def test_half_open_window_and_nested_overlaps_are_not_additive():
    finding=dict(thread_id=10,start_ns=10_000_000,end_ns=30_000_000)
    result=dict(functions=[dict(name='sqlite3_step',start_ns=0,end_ns=25_000_000,
        state_intervals_ns={'running':[(0,25_000_000)]}),
        dict(name='SQLiteConnection.executeForChangedRowCount',start_ns=15_000_000,end_ns=30_000_000,
             state_intervals_ns={'running':[(15_000_000,30_000_000)]}),
        dict(name='sqlite3_step',start_ns=30_000_000,end_ns=40_000_000,
             state_intervals_ns={'running':[(30_000_000,40_000_000)]})])
    rows=supplementary_kernel.execute(supplementary_kernel.prepare(finding,result,{}))[0]
    assert len(rows)==1 and rows[0]['impact_duration_ms']==20
    assert rows[0]['investigation_detail']==dict(calls=2,intervals=[dict(start_ns=10_000_000,end_ns=30_000_000)])
