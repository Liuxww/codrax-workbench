"""Window expansion preserves only immutable, proven adapter facts."""
from copy import deepcopy
from types import SimpleNamespace
import gc
import pytest
from perfsage.fact_generation import reuse_generation,AdapterFacts
from perfsage.fact_query_index import FactQueryIndex
from perfsage.interval_ops import StateDurationOperator
from perfsage.analysis import state_source
from perfsage.analysis.decision_kernel import supports
from perfsage.trace_pipeline_vnext import query_snapshot


def raw():
    return AdapterFacts(dict(
        states={'1':[[0,100000,'running',1,2,0]],'2':[[0,100000,'sleep',3,4,None]]},
        functions={'1':[dict(id=0,parent_id=None,name='work',start_ns=0,end_ns=100000,source_lines=[5,6])]},
        wakes={},thread_names={'1':'app.main','2':'worker'},cpu_frequencies={},cpu_frequency_limits={},quality=[]),('owned-adapter',1))


def test_generation_fork_preserves_values_order_and_unchanged_indexes():
    original=raw();original['_fact_query_index']=FactQueryIndex();index=original['_fact_query_index']
    first=index.state_operator('1',original['states']['1'],state_source.STATES,StateDurationOperator)
    index.span_rows('work',original['functions']['1'],1,0,10000,
        threads=lambda row:(1,),bounds=lambda row:(row['start_ns'],row['end_ns']))
    selected=AdapterFacts(deepcopy({k:v for k,v in original.items() if k!='_fact_query_index'}),original.generation_identity)
    selected['states']['2'].append([100000,200000,'running',7,8,0])
    selected['functions']['1'][0]['source_lines']=[9,10]
    before=deepcopy(selected);fork=reuse_generation(selected,original)
    assert selected==before and fork is not index
    assert selected['states']['1'] is original['states']['1']
    assert selected['states']['2'] is not original['states']['2']
    assert selected['functions']['1'] is not original['functions']['1']
    assert fork.state_operator('1',selected['states']['1'],state_source.STATES,StateDurationOperator) is first
    assert 'work' not in fork._spans
    assert original['states']['2']==[[0,100000,'sleep',3,4,None]]


def test_unproven_or_changed_adapter_generation_never_reuses_facts():
    original=raw();original['_fact_query_index']=FactQueryIndex()
    for identity in (None,('another-generation',2)):
        selected=raw();selected.generation_identity=identity
        index=reuse_generation(selected,original)
        assert not index._operators and selected['states']['1'] is not original['states']['1']
    selected=dict(raw());selected['_fact_generation_identity']=original.generation_identity
    index=reuse_generation(selected,original)
    assert selected['states']['1'] is not original['states']['1'] and not index._operators


def test_dictionary_order_is_not_canonicalized():
    original=raw();original['_fact_query_index']=FactQueryIndex()
    selected=raw();selected['states']=dict(reversed(list(selected['states'].items())))
    index=reuse_generation(selected,original)
    assert list(selected['states'])==['2','1']
    assert selected['states'] is not original['states']
    assert selected['states']['1'] is original['states']['1']
    assert index is not original['_fact_query_index']


def test_runtime_adapter_proof_does_not_change_cache_bytes_or_persistent_facts(tmp_path):
    import hashlib
    from perfsage.stage_cache_vnext import StageCache
    from perfsage.fact_record_store import write_snapshot
    value=raw();plain=dict(value)
    def checksum(rows):
        digest=hashlib.sha256()
        for fragment in StageCache._canonical_fragments(rows):digest.update(fragment.encode('utf8'))
        return digest.hexdigest()
    assert checksum(value)==checksum(plain)
    stored=write_snapshot(tmp_path/'facts.sqlite',value,'synthetic-facts')
    facts=stored.open()
    assert getattr(facts,'generation_identity',None) is None
    assert list(facts['states']['1'])==value['states']['1']
    assert set(facts)==set(value)


def test_hydration_expansion_reuses_axes_and_keeps_query_results(monkeypatch):
    import perfsage.trace_pipeline_vnext as pipeline
    original=raw();source={'_compact_index_path':'unused','source_format':'text_ftrace'}
    calls=[]
    def reader(_,windows):
        calls.append(windows);selected=deepcopy(original)
        if len(calls)>1:selected['states']['2'].append([100000,200000,'running',7,8,0])
        return selected
    monkeypatch.setattr(pipeline,'_read_compact_query_facts',reader)
    query=dict(thread_id=1,start_time_us=0,end_time_us=50,analysis_depth='shallow')
    assert query_snapshot(source,[query],'python')==query_snapshot(original,[query],'python')
    cached=source['_query_hydration']['facts'];index=cached['_fact_query_index']
    operator=index.state_operator('1',cached['states']['1'],state_source.STATES,StateDurationOperator)
    outside=dict(query,start_time_us=150,end_time_us=200)
    assert query_snapshot(source,[outside],'python')==query_snapshot(original,[outside],'python')
    selected=source['_query_hydration']['facts'];fork=selected['_fact_query_index']
    assert fork is not index and selected['states']['1'] is cached['states']['1']
    assert fork.state_operator('1',selected['states']['1'],state_source.STATES,StateDurationOperator) is operator
    assert len(calls)==2


def test_native_incremental_update_encodes_only_changed_axes(monkeypatch):
    if not supports('perfsage_state_source_update'):pytest.skip('incremental source unavailable')
    original=raw();original['_fact_query_index']=FactQueryIndex();index=original['_fact_query_index']
    operator=lambda tid:index.state_operator(tid,original['states'][tid],state_source.STATES,StateDurationOperator)
    old=index.running_source(original['states'],operator,'numpy');prior=index._state_source[2]
    selected=AdapterFacts(deepcopy({k:v for k,v in original.items() if k!='_fact_query_index'}),original.generation_identity)
    selected['states']['2']=[[0,100000,'running',7,8,0]]
    fork=reuse_generation(selected,original);bound=state_source._bound;descriptors=[]
    def tracked(library,name,args):
        function=bound(library,name,args)
        if name=='perfsage_state_source_update':
            def update(previous,tids,columns,lengths,positions,count,out):
                descriptors.append((bool(previous),[lengths[i] for i in range(count)],[positions[i] for i in range(count)]))
                assert not bool(columns[0])
                return function(previous,tids,columns,lengths,positions,count,out)
            return update
        return function
    monkeypatch.setattr(state_source,'_bound',tracked)
    newer=fork.running_source(selected['states'],lambda tid:fork.state_operator(tid,selected['states'][tid],
        state_source.STATES,StateDurationOperator),'numpy')
    assert descriptors==[(True,[0,1],[0,-1])] and fork._prior_state_source is None
    plan=SimpleNamespace(locals=[0],windows=[(0,100000)],runnable_owners=[],runnable_windows=[])
    assert old.query('missing',plan).tolist()==[[0,0,0,100000]]
    assert newer.query('missing',plan).tolist()==[[0,0,0,100000],[1,0,0,100000]]
    # Drop wrappers and original Python facts; the new C++ axes remain owned.
    del old,prior,original,index;gc.collect()
    assert newer.query('missing',plan).tolist()==[[0,0,0,100000],[1,0,0,100000]]


def test_incremental_descriptor_validation_is_atomic_and_checks_tid():
    if not supports('perfsage_state_source_update'):pytest.skip('incremental source unavailable')
    import ctypes
    from perfsage.interval_ops import native_library
    from perfsage.analysis.state_source import _bound,_IP,_VP
    library=native_library();assert not hasattr(library,'perfsage_state_source_register')
    values={'1':StateDurationOperator([(0,100,'running')],state_source.STATES)}
    previous=state_source.register(values,values.__getitem__)
    update=_bound(library,'perfsage_state_source_update',(_VP,_IP,ctypes.POINTER(_IP),
        ctypes.POINTER(ctypes.c_size_t),_IP,ctypes.c_size_t,ctypes.POINTER(_VP)))
    tids=(ctypes.c_int64*2)(1,2);valid=(ctypes.c_int64*3)(0,100,0);invalid=(ctypes.c_int64*3)(5,4,0)
    for parent,positions,columns,lengths in (
        (previous.handle,(0,-1),(_IP(),invalid),(0,1)),
        (previous.handle,(0,0),(_IP(),_IP()),(0,0)),
        (None,(0,-1),(_IP(),valid),(0,1)),
        (previous.handle,(0,-1),(valid,valid),(1,1)),
        (previous.handle,(0,-2),(_IP(),valid),(0,1))):
        offsets=(ctypes.c_int64*2)(*positions);owners=(_IP*2)(*columns)
        sizes=(ctypes.c_size_t*2)(*lengths);output=_VP(123)
        assert update(parent,tids,owners,sizes,offsets,2,ctypes.byref(output))==2
        assert output.value is None


def test_reordered_partial_update_and_removed_large_axis_restore_narrow_range():
    if not supports('perfsage_state_source_update'):pytest.skip('incremental source unavailable')
    from perfsage.interval_ops import LIMIT
    from perfsage.analysis.state_batch_kernel import register
    operators={'1':StateDurationOperator([(0,10,'running')],state_source.STATES),
               '2':StateDurationOperator([(LIMIT-100,LIMIT,'sleep')],state_source.STATES)}
    prior=state_source.register(operators,operators.__getitem__);assert not prior.narrow
    operators.pop('2');operators['3']=StateDurationOperator([(0,10,'runnable')],state_source.STATES)
    operators=dict(reversed(list(operators.items())))
    current=state_source.register(operators,operators.__getitem__,previous=prior)
    assert current.narrow and current.threads==('3','1')
    running=register(operators,operators.__getitem__,'numpy',source=current)
    plan=SimpleNamespace(locals=[0],windows=[(0,10)],runnable_owners=[],runnable_windows=[])
    assert running.query('missing',plan).tolist()==[[1,0,0,10]]
