from copy import deepcopy
import random
import pytest
from perfsage.analysis import explanations,supplementary_kernel,frame_kernel,rules,mechanism_kernel
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def require_kernel():
    if not supports('perfsage_supplementary_work_abi'):pytest.skip('sparse supplementary work kernel not installed')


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


def dense_packet(packet):
    """Old all-row shape as an independent oracle for sparse record positions."""
    import numpy as np
    import ctypes
    calls=np.zeros((len(packet.functions),6),dtype=np.int64)
    calls[:,0]=np.arange(len(calls))
    for row in packet.columns[0]:calls[int(row[0])]=row
    states=np.array(packet.columns[1],copy=True)
    if len(states):states[:,0]=packet.columns[0][states[:,0],0]
    columns=[calls,states,packet.columns[2],packet.columns[3]]
    args=[2,packet.scope.start,packet.scope.end,packet.scope.minimum]
    for column in columns:
        column.flags.writeable=False;args.extend((column.ctypes.data_as(ctypes.POINTER(ctypes.c_int64)),len(column)))
    return supplementary_kernel.Prepared(packet.finding,packet.functions,packet.endpoints,
        supplementary_kernel._Scope(*args),columns)


def test_sparse_records_preserve_original_markers_diagnostics_and_ipc():
    ms=1_000_000
    current=dict(thread_id=10,start_ns=10*ms,end_ns=90*ms)
    functions=[{'name':'ordinary'} for _ in range(1000)]
    functions[23]=dict(name='sqlite3_step',start_ns=0,end_ns=25*ms,
        state_intervals_ns={'running':[(0,25*ms)]})
    functions[987]=dict(name='JSON.parse',start_ns=30*ms,end_ns=40*ms)
    functions[998]=dict(name='BinderProxy.transact',start_ns=10*ms,end_ns=80*ms,
        state_intervals_ns={'sleep':[(20*ms,70*ms)]})
    functions[999]=dict(name='fsync',marker_complete=False) # Must not demand missing endpoints.
    result=dict(functions=functions,scenario_evidence={'endpoint_pairs':[
        dict(transaction='same',start_ns=20*ms,end_ns=70*ms,evidence_lines=[1,2]) ]})
    before=deepcopy(result);packet=supplementary_kernel.prepare(current,result,{})
    assert list(packet.columns[0][:,0])==[23,987,998]
    assert list(packet.columns[1][:,0])==[0,2]
    actual=supplementary_kernel.execute(packet)
    assert actual==supplementary_kernel.execute(dense_packet(packet))
    assert actual[1][0]['function']=='JSON.parse'
    assert actual[2][0]['trace_markers'][0]['name']=='BinderProxy.transact'
    assert result==before


def test_name_rules_are_decoded_once_per_distinct_name(monkeypatch):
    counted=[]
    class Pattern:
        def __init__(self,original):self.original=original
        def search(self,name):counted.append(name);return self.original.search(name)
    original=explanations.FUNCTION_RULES
    monkeypatch.setattr(explanations,'FUNCTION_RULES',tuple((key,title,Pattern(pattern),state,url)
        for key,title,pattern,state,url in original))
    functions=[dict(name='ordinary') for _ in range(1000)]+[
        dict(name='sqlite3_step',start_ns=0,end_ns=100_000_000) for _ in range(5)]
    packet=supplementary_kernel.prepare(dict(thread_id=10,start_ns=0,end_ns=100_000_000),
        dict(functions=functions),{})
    assert packet is not None and packet.scope.functions_count==5
    assert len(counted)==2*len(original)


def test_abi_one_is_not_misinterpreted_as_sparse():
    packet=supplementary_kernel.prepare(dict(thread_id=10,start_ns=0,end_ns=100),dict(functions=[]),{})
    packet.scope.abi_version=1
    assert supplementary_kernel.execute(packet) is None


def _raw_work(functions,states,selectors,endpoints,minimum=5):
    import ctypes
    import numpy as np
    from perfsage.interval_ops import native_library
    from perfsage.analysis.decision_kernel import _bound
    columns=[np.ascontiguousarray(rows,dtype=np.int64).reshape(-1,width)
             for rows,width in zip((functions,states,selectors,endpoints),(6,4,1,2))]
    pointer=ctypes.POINTER(ctypes.c_int64);args=[2,0,100,minimum]
    for column in columns:args.extend((column.ctypes.data_as(pointer),len(column)))
    scope=supplementary_kernel._Scope(*args);handle=ctypes.c_void_p();lib=native_library()
    call=_bound(lib,'perfsage_analyze_supplementary_work',
                (ctypes.POINTER(supplementary_kernel._Scope),ctypes.POINTER(ctypes.c_void_p)))
    status=call(ctypes.byref(scope),ctypes.byref(handle))
    if status:return status,None
    free=_bound(lib,'perfsage_supplementary_free',(ctypes.c_void_p,));free.restype=None
    try:
        pointers=(pointer*4)();sizes=(ctypes.c_size_t*4)()
        view=_bound(lib,'perfsage_supplementary_columns',
                    (ctypes.c_void_p,ctypes.POINTER(pointer),ctypes.POINTER(ctypes.c_size_t)))
        assert view(handle,pointers,sizes)==0
        return status,[[int(pointers[i][j]) for j in range(sizes[i])] for i in range(4)]
    finally:free(handle)


def test_function_major_dispatch_preserves_rule_major_numeric_contract():
    def union(spans):
        result=[]
        for a,b in sorted(spans):
            if b<=a:continue
            if result and a<=result[-1][1]:result[-1]=(result[-1][0],max(result[-1][1],b))
            else:result.append((a,b))
        return result
    rng=random.Random(901)
    for _ in range(100):
        selectors=[rng.randrange(32) for _ in range(rng.randrange(1,20))]
        functions=[];states=[]
        for index in range(20):
            a=rng.randrange(-20,120);b=a+rng.randrange(-5,40)
            functions.append((rng.randrange(5),a,b,rng.getrandbits(len(selectors)),rng.randrange(2),0))
            for _ in range(rng.randrange(10)):
                c=rng.randrange(-30,130);d=c+rng.randrange(-5,40)
                states.append((index,rng.randrange(5),c,d))
        expected=[[],[],[],[]]
        for rule,flags in enumerate(selectors):
            combined=[];markers=[]
            for index,row in enumerate(functions):
                identity,a,b,mask,eligible,_=row
                a=max(0,a);b=min(100,b)
                if not eligible or not mask&(1<<rule) or b<=a:continue
                exact=union([(max(a,c),min(b,d)) for position,state,c,d in states
                             if position==index and flags&(1<<state)])
                if not exact:expected[3].extend((rule,identity))
                else:markers.append(identity);combined.extend(exact)
            combined=union(combined);amount=sum(b-a for a,b in combined)
            if amount<5:continue
            expected[0].extend((rule,amount,len(markers)))
            for a,b in combined:expected[1].extend((rule,a,b))
            for identity in markers:expected[2].extend((rule,identity))
        assert _raw_work(functions,states,selectors,[])==(0,expected)


def test_dispatch_retains_empty_rule_validation_and_high_bit_masks():
    assert _raw_work([(-1,0,100,-1,1,0)],[],[],[])==(0,[[],[],[],[]])
    assert _raw_work([(-1,0,100,0,1,0)],[],[1],[])[0]==2
    assert _raw_work([(0,0,100,-1,1,0)],[],[1],[])[0]==2
    assert _raw_work([(0,0,100,1,1,0)],[],[32],[])[0]==2
    status,columns=_raw_work([(7,0,100,1<<52,1,0)],[(0,0,0,100)],[1]*62,[])
    assert status==0 and columns==[[52,100,1],[52,0,100],[52,7],[]]
