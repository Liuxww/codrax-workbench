import random
import pytest
from perfsage.analysis import rules,frequency_kernel


def test_frequency_numeric_kernel_retains_sum_order_and_decisions(monkeypatch):
    rng=random.Random(526)
    original=frequency_kernel.running_supply
    for overlap in (False,True):
        for _ in range(30):
            runs=[dict(start_ns=i*200,end_ns=i*200+150,cpu=i%4) for i in range(60)]
            points=[dict(start_ns=i*100,end_ns=i*100+(150 if overlap else 100),cpu=cpu,
                         frequency=rng.choice([200.5,500,1000,2000])) for cpu in range(4) for i in range(80)]
            rng.shuffle(points)
            context=dict(target_running_intervals=runs,cpu_frequency_intervals=points,max_observed_cpu_frequency=1800)
            if original(runs,points,1800) is None:pytest.skip('new native kernel not installed')
            actual=rules._running_supply(context,8000,6000,.008)
            monkeypatch.setattr(frequency_kernel,'running_supply',lambda *args:None)
            assert actual==rules._running_supply(context,8000,6000,.008)
            monkeypatch.setattr(frequency_kernel,'running_supply',original)


def test_missing_or_invalid_frequency_retains_reference_branch():
    runs=[dict(start_ns=i*100,end_ns=i*100+50,cpu=0) for i in range(40)]
    points=[dict(start_ns=i*100,end_ns=i*100+100,cpu=0,frequency=None) for i in range(80)]
    assert frequency_kernel.running_supply(runs,points,1000) is None
    assert frequency_kernel.running_supply(runs,points,0) is None


def test_competitor_clipping_preserves_duplicate_windows_and_sum_order(monkeypatch):
    from perfsage.trace_pipeline_vnext import _project_supply,_reference_competitor_supply
    rng=random.Random(747)
    for overlapping in (False,True):
        for _ in range(20):
            states=[(i*100,i*100+80,rng.choice(['running','sleep']),None,None,i%4) for i in range(100)]
            windows=[dict(start_ns=i*150,end_ns=i*150+350) for i in range(40)]
            windows+=windows[3:6]+[dict(start_ns=120,end_ns=120)]
            rng.shuffle(windows)
            frequencies=[dict(start_ns=i*100,end_ns=i*100+(140 if overlapping else 100),
                              cpu=cpu,frequency=rng.choice([300.5,1000,2000,-2]))
                         for cpu in range(4) for i in range(100)]
            rng.shuffle(frequencies)
            actual=frequency_kernel.competitor_supplies([states],windows,frequencies,1800)[0]
            if actual is None:pytest.skip('new competitor kernel not installed')
            assert actual==_reference_competitor_supply(states,windows,frequencies,1800)
            row=dict(running_ns=8000,thread_id=2)
            assert _project_supply(row,*actual,1800)==_project_supply(row,
                *_reference_competitor_supply(states,windows,frequencies,1800),1800)


def test_competitor_unusual_bounds_keep_reference_semantics():
    states=[(i*100,i*100+80,'running',None,None,0) for i in range(100)]
    windows=[dict(start_ns=0.5,end_ns=8000) for _ in range(40)]
    frequencies=[dict(start_ns=i*100,end_ns=i*100+100,cpu=0,frequency=1000) for i in range(100)]
    assert frequency_kernel.competitor_supplies([states],windows,frequencies,1800)==[None]


def test_window_supply_does_not_repack_the_whole_competitor_timeline(monkeypatch):
    from types import SimpleNamespace
    from perfsage import trace_pipeline_vnext as pipeline
    from perfsage.fact_query_index import FactQueryIndex
    from perfsage.fact_query import CollectedEvidence
    states=[(i*100,i*100+80,'running' if i%3 else 'sleep',None,None,0) for i in range(2000)]
    a,b=150000,151000
    windows=[dict(start_ns=a+10,end_ns=b-20),dict(start_ns=a+30,end_ns=b-40)]
    frequencies=[dict(start_ns=a+i*50,end_ns=a+i*50+100,cpu=0,frequency=300.5+i*20) for i in range(20)]
    raw=dict(states={'2':states},cpu_frequencies={'0':[(0,1000,1)]},cpu_frequency_limits={'0':[(0,0,2000,1)]})
    candidate=dict(thread_id=2,running_ns=1500)
    expected=pipeline._project_supply(candidate,*pipeline._reference_competitor_supply(states,windows,frequencies,2000),2000)
    window=SimpleNamespace(runtime=SimpleNamespace(raw=raw,fact_index=FactQueryIndex()),
        thread=SimpleNamespace(runnable_competing_by_local={0:{2:candidate}}),local=0,start_ns=a,end_ns=b)
    evidence=CollectedEvidence([],resource_context=dict(cpu_frequency_intervals=frequencies,
                                                        target_runnable_intervals=windows))
    observed=[];original=frequency_kernel.competitor_supplies
    def measure(groups,*args):observed.extend(map(len,groups));return original(groups,*args)
    monkeypatch.setattr(frequency_kernel,'competitor_supplies',measure)
    pipeline._collect_runnable_supply(window,evidence)
    assert observed[0]<20
    assert evidence.resource_context['runnable_running_threads']==[expected]


def test_batch_shares_frequency_preparation_and_preserves_original_order(monkeypatch):
    from perfsage.trace_pipeline_vnext import _reference_competitor_supply
    from perfsage.interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_competitor_supplies'):pytest.skip('batch supply unavailable')
    assert not hasattr(library,'perfsage_competitor_supply')
    rng=random.Random(581)
    windows=[dict(start_ns=10,end_ns=9000),dict(start_ns=2000,end_ns=7000)]*2
    frequencies=[dict(start_ns=i*100,end_ns=i*100+150,cpu=cpu,frequency=rng.choice([-2,200.5,1200,2400]))
                 for cpu in (0,'0',None) for i in range(100)]
    rng.shuffle(frequencies)
    groups=[[(i*100,i*100+80,'running' if i%3 else 'sleep',None,None,rng.choice([0,'0',None]))
             for i in range(100)] for _ in range(20)]
    encode=frequency_kernel._encode;calls=[]
    def tracked(rows,cpus):
        if rows is frequencies:calls.append('frequencies')
        return encode(rows,cpus)
    monkeypatch.setattr(frequency_kernel,'_encode',tracked)
    native=library.perfsage_competitor_supplies;submitted=[]
    def call(*args):submitted.append(args[4]);return native(*args)
    monkeypatch.setattr(library,'perfsage_competitor_supplies',call)
    actual=frequency_kernel.competitor_supplies(groups,windows,frequencies,1800)
    assert actual==[_reference_competitor_supply(rows,windows,frequencies,1800) for rows in groups]
    assert calls==['frequencies']
    assert submitted==[20]


def test_invalid_axis_does_not_discard_valid_siblings():
    from perfsage.trace_pipeline_vnext import _reference_competitor_supply
    from perfsage.interval_ops import native_library
    if not hasattr(native_library(),'perfsage_competitor_supplies'):pytest.skip('batch supply unavailable')
    good=[(0,100,'running',None,None,0)]
    bad=[(0.5,100,'running',None,None,0)]
    windows=[dict(start_ns=0,end_ns=100)]
    frequencies=[dict(start_ns=0,end_ns=100,cpu=0,frequency=900)]
    values=frequency_kernel.competitor_supplies([good,bad,[],good],windows,frequencies,1800)
    assert values==[_reference_competitor_supply(good,windows,frequencies,1800),None,(0.,0),
                    _reference_competitor_supply(good,windows,frequencies,1800)]
    assert frequency_kernel.competitor_supplies([good],windows,frequencies,0)==[None]


def test_batch_global_validation_does_not_write_partial_results():
    import ctypes
    from perfsage.interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_competitor_supplies'):pytest.skip('batch supply unavailable')
    ip=ctypes.POINTER(ctypes.c_int64);dp=ctypes.POINTER(ctypes.c_double)
    function=library.perfsage_competitor_supplies
    function.argtypes=[ip,ip,ctypes.c_size_t,ip,ctypes.c_size_t,ip,ctypes.c_size_t,ip,ip,dp,
        ctypes.c_size_t,ctypes.c_double,dp,ip,ctypes.POINTER(ctypes.c_int)]
    function.restype=ctypes.c_int
    runs=(ctypes.c_int64*2)(0,100);cpus=(ctypes.c_int64*1)(0)
    axes=(ctypes.c_int64*4)(0,1,1,1);values=(ctypes.c_double*1)(900)
    amounts=(ctypes.c_double*2)(99,99);covered=(ctypes.c_int64*2)(99,99)
    statuses=(ctypes.c_int*2)(99,99)
    assert function(runs,cpus,1,axes,2,runs,1,runs,cpus,values,1,1800,amounts,covered,statuses)==2
    assert list(amounts)==list(covered)==list(statuses)==[99,99]


def test_coverage_overflow_is_local_to_one_axis():
    from perfsage.interval_ops import native_library,LIMIT
    if not hasattr(native_library(),'perfsage_competitor_supplies'):pytest.skip('batch supply unavailable')
    windows=[dict(start_ns=0,end_ns=LIMIT)]*1025
    frequencies=[dict(start_ns=0,end_ns=LIMIT,cpu=0,frequency=1)]*2
    values=frequency_kernel.competitor_supplies([[],[(0,LIMIT,'running',None,None,0)],
        [(0,1,'running',None,None,0)]],windows,frequencies,1)
    assert values==[(0.,0),None,(2050.,2050)]
