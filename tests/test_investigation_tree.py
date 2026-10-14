"""Native dependency traversal preserves the public investigation contract."""
from copy import deepcopy
import pytest
from perfsage.analysis import explanations, investigation_tree, mechanism_kernel, supplementary_kernel, scenario_kernel
from perfsage.analysis.decision_kernel import supports

MS = 1_000_000


@pytest.fixture(autouse=True)
def native_required():
    if not supports('perfsage_analyze_investigations'):
        pytest.skip('investigation tree kernel not installed')


def finding():
    worker = dict(start_time_us=0, end_time_us=100_000,
                  states_ns={'running': 100*MS})
    row = dict(family='task', id='task', evidence_refs=['trace:1'],
               relationship=dict(kind='await_result', waiting_thread_id=10,
                                 identity='task', intervals=[dict(start_ns=0, end_ns=100*MS)]),
               submitted_ns=0, ready_ns=10*MS, start_ns=20*MS, end_ns=90*MS,
               worker_tid=20, worker_results=[worker], worker_states=[])
    return dict(thread_id=10, start_ns=0, end_ns=100*MS,
                result=dict(scenario_evidence={'records': [row]}))


@pytest.mark.parametrize('depth', [0, 1, 3])
@pytest.mark.parametrize('contribution', [0, MS//2, 50*MS])
def test_dependency_outputs_match_oracle(monkeypatch, depth, contribution):
    current = finding()
    child = finding()['result']
    current['result']['sleep_investigation'] = dict(blocker_ranking=[
        dict(thread_id=30, contribution_ns=contribution, result=child)])
    before = deepcopy(current)
    policy = {'explanation_max_depth': depth}
    actual = explanations.investigate(current, policy, include_existing=False)
    monkeypatch.setattr(investigation_tree, 'analyze', lambda *a, **k: None)
    assert actual == explanations.investigate(current, policy, include_existing=False)
    assert current == before


def test_projection_is_nonrecursive(monkeypatch):
    current = finding()
    original = explanations._investigate_scope
    level = [0]
    visited = []
    def project(*args, **kwargs):
        level[0] += 1
        assert level[0] == 1
        visited.append(args[0]['thread_id'])
        try:
            return original(*args, **kwargs)
        finally:
            level[0] -= 1
    monkeypatch.setattr(explanations, '_investigate_scope', project)
    value = investigation_tree.analyze(current, {}, False, 0, project)
    assert value is not None
    assert visited == [20, 10]


def test_precomputed_modules_are_not_reexecuted(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError('projection repeated a prepared numeric investigation')
    for module in (mechanism_kernel, supplementary_kernel, scenario_kernel):
        monkeypatch.setattr(module, 'execute', unexpected)
    assert investigation_tree.analyze(finding(), {}, False, 0, explanations._investigate_scope) is not None


@pytest.mark.parametrize('mutation', [
    {'end_ns': 0},
    {'result': {'thread_identity': {'status': 'multiple_incarnations'}}},
])
def test_early_guards_match_oracle(monkeypatch, mutation):
    current = finding()
    current.update(mutation)
    actual = explanations.investigate(current, include_existing=False)
    monkeypatch.setattr(investigation_tree, 'analyze', lambda *a, **k: None)
    assert actual == explanations.investigate(current, include_existing=False)


def test_batch_is_independent_ordered_and_matches_reference(monkeypatch):
    jobs=[(finding(),{'explanation_max_depth':i%4},False,i%2) for i in range(17)]
    for i,(row,_,_,_) in enumerate(jobs):
        row['thread_id']=10+i
        row['result']['scenario_evidence']['records'][0]['relationship']['waiting_thread_id']=10+i
    before=deepcopy(jobs)
    actual=explanations.investigate_many(jobs)
    monkeypatch.setattr(investigation_tree,'analyze_many',lambda jobs,*args:[None]*len(jobs))
    expected=[explanations.investigate(row,policy,include_existing=include,depth=depth)
              for row,policy,include,depth in jobs]
    assert actual==expected and jobs==before


def test_native_invalid_sibling_does_not_repeat_valid_graph(monkeypatch):
    prepare=investigation_tree.prepare
    bad=finding()
    def invalid(row,*args):
        packet=prepare(row,*args)
        if row is bad:packet.inputs[0].maximum=9
        return packet
    monkeypatch.setattr(investigation_tree,'prepare',invalid)
    good=finding()
    values=investigation_tree.analyze_many([(good,{},False,0),(bad,{},False,0),(good,{},False,0)],
                                         explanations._investigate_scope)
    assert values[0] is not None and values[1] is None and values[2]==values[0]


def test_single_and_batch_use_only_one_public_entry_and_release(monkeypatch):
    from perfsage.interval_ops import native_library
    library=native_library()
    assert not hasattr(library,'perfsage_analyze_investigation_tree')
    assert not hasattr(library,'perfsage_investigation_tree_free')
    bind=investigation_tree._bound;calls=[];released=[]
    def tracked(lib,name,args):
        function=bind(lib,name,args)
        if name=='perfsage_analyze_investigations':
            def call(*values):calls.append(values[1]);return function(*values)
            return call
        if name=='perfsage_investigations_free':
            def free(handle):released.append(bool(handle));function(handle)
            return free
        return function
    monkeypatch.setattr(investigation_tree,'_bound',tracked)
    assert investigation_tree.analyze(finding(),{},False,0,explanations._investigate_scope) is not None
    assert len(investigation_tree.analyze_many([(finding(),{},False,0)]*8,explanations._investigate_scope))==8
    def broken(*args,**kwargs):raise RuntimeError('projection failed')
    with pytest.raises(RuntimeError,match='projection failed'):
        investigation_tree.analyze_many([(finding(),{},False,0)]*2,broken)
    assert calls==[1,8,2] and released==[True,True,True]


def test_unsupported_preparation_and_empty_batch(monkeypatch):
    prepare=investigation_tree.prepare;bad=finding();good=finding()
    monkeypatch.setattr(investigation_tree,'prepare',lambda row,*args:None if row is bad else prepare(row,*args))
    assert investigation_tree.analyze_many([],explanations._investigate_scope)==[]
    values=explanations.investigate_many([(good,{},False,0),(bad,{},False,0)])
    assert values[0]==values[1] and values[0] is not None


def test_frame_supplementary_roots_are_bounded_and_constraints_not_analyzed(monkeypatch):
    from perfsage.analysis import pipeline
    rows=[dict(finding(),observation_id=str(i),side='target',metric_kind='jank') for i in range(20)]
    rows[3]['hypotheses']=[{'mechanism':'excluded_by_constraint'}]
    rows[7]['side']='baseline'
    original=pipeline.investigate_many;calls=[]
    def tracked(jobs):
        calls.append([job[0]['observation_id'] for job in jobs]);return original(jobs)
    monkeypatch.setattr(pipeline,'investigate_many',tracked)
    expected={row['observation_id'] for row in rows if row['side']=='target'}
    value=pipeline.frame_mechanism_results(rows)
    assert set(value)==expected
    assert [len(batch) for batch in calls]==[7,8,3]
    assert [identity for batch in calls for identity in batch]==[str(i) for i in range(20) if i not in (3,7)]


def shared_worker_finding():
    current=finding()
    worker=current['result']['scenario_evidence']['records'][0]['worker_results'][0]
    worker['functions']=[dict(name='sqlite3_step',start_ns=0,end_ns=100*MS,
        state_intervals_ns={'running':[(0,100*MS)]})]
    current['result']['sleep_investigation']=dict(blocker_ranking=[
        dict(thread_id=20,contribution_ns=50*MS,result=worker)])
    return current


def test_identical_source_window_shares_packets_not_traversal_state(monkeypatch):
    current=shared_worker_finding();before=deepcopy(current);calls={}
    for module in (mechanism_kernel,supplementary_kernel,scenario_kernel):
        original=module.prepare
        def tracked(*args,_module=module,_original=original,**kwargs):
            calls[_module]=calls.get(_module,0)+1
            return _original(*args,**kwargs)
        monkeypatch.setattr(module,'prepare',tracked)
    packet=investigation_tree.prepare(current,{},False,0)
    assert packet is not None and len(packet.nodes)==3
    left,right=packet.nodes[1:]
    assert left['include'] is True and right['include'] is False
    assert left['depth']==0 and right['depth']==1
    assert left['packets'] is right['packets']
    assert left['result'] is not right['result']
    assert all(value==2 for value in calls.values()) and len(calls)==3
    assert current==before


def test_native_reuses_numeric_handles_but_preserves_projections(monkeypatch):
    import ctypes
    current=shared_worker_finding();project=investigation_tree._project;observed=[]
    def tracked(packet,order,*args):
        # Supplementary causes are nonempty. Identical native addresses prove
        # one numeric allocation was reused by independently traversed nodes.
        left,right=packet.outputs[1:3]
        assert left.active and right.active and left.work_sizes[0]>0
        assert left.work_sizes[0]==right.work_sizes[0]
        assert ctypes.cast(left.work[0],ctypes.c_void_p).value==ctypes.cast(right.work[0],ctypes.c_void_p).value
        value=project(packet,order,*args)
        assert packet.nodes[1]['projection'] is not packet.nodes[2]['projection']
        observed.append(list(order))
        return value
    monkeypatch.setattr(investigation_tree,'_project',tracked)
    actual=explanations.investigate(current,include_existing=False)
    monkeypatch.setattr(investigation_tree,'analyze',lambda *args:None)
    assert actual==explanations.investigate(current,include_existing=False)
    assert observed==[[1,2,0]]


def test_equal_content_different_sources_and_windows_are_not_shared():
    current=shared_worker_finding()
    ranking=current['result']['sleep_investigation']['blocker_ranking']
    ranking[0]['result']=deepcopy(ranking[0]['result'])
    packet=investigation_tree.prepare(current,{},False,0)
    assert packet.nodes[1]['packets'] is not packet.nodes[2]['packets']
    current=shared_worker_finding()
    current['result']['scenario_evidence']['records'][0]['worker_results'][0]['end_time_us']=90_000
    packet=investigation_tree.prepare(current,{},False,0)
    assert packet.nodes[1]['end']==90*MS and packet.nodes[2]['end']==100*MS
    assert packet.nodes[1]['packets'] is not packet.nodes[2]['packets']


def test_projectors_borrow_readonly_columns_without_numeric_copy(monkeypatch):
    import numpy as np
    original=investigation_tree._columns
    visited=[]
    def tracked(pointers,sizes,widths):
        columns=original(pointers,sizes,widths)
        assert all(not column.flags.writeable for column in columns)
        for pointer,size,column in zip(pointers,sizes,columns):
            if size:
                assert np.shares_memory(column,np.ctypeslib.as_array(pointer,shape=(size,)))
                visited.append(size)
        return columns
    monkeypatch.setattr(investigation_tree,'_columns',tracked)
    current=shared_worker_finding();before=deepcopy(current)
    actual=explanations.investigate(current,include_existing=False)
    # Native handles have been released. Public output may not retain views
    # or pointers into them, even through nested dependency projections.
    def owned(value):
        assert not isinstance(value,np.ndarray)
        if isinstance(value,dict):
            for child in value.values():owned(child)
        elif isinstance(value,(tuple,list)):
            for child in value:owned(child)
    owned(actual)
    assert visited and current==before
    # New allocations cannot invalidate the previous independent projection.
    snapshot=deepcopy(actual)
    for _ in range(10):
        assert explanations.investigate(current,include_existing=False)==snapshot
    assert actual==snapshot
    monkeypatch.setattr(investigation_tree,'analyze',lambda *args:None)
    assert actual==explanations.investigate(current,include_existing=False)
