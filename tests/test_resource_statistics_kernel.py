"""Raw pair resource statistics preserve scalar and weighted-half semantics."""
from copy import deepcopy
import ctypes
import math
import random
import pytest
from perfsage.analysis import paired_facts,resource_statistics as kernel
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def require_native():
    if not supports('perfsage_measure_analysis_scopes'):pytest.skip('unified frequency summary kernel unavailable')


def test_random_resource_summaries_match_reference_without_mutating_facts():
    rng=random.Random(931)
    for _ in range(150):
        results=[]
        for _ in range(8):
            context={}
            for name,key in (('cpu_frequency_intervals','frequency'),('cpu_frequency_limit_intervals','max_frequency')):
                context[name]=[{key:rng.choice((None,-1,True,100,200.5,300)),
                    'start_ns':rng.randrange(100),'end_ns':rng.randrange(100)} for _ in range(rng.randrange(20))]
            context['cpu_frequency_points']=[{'frequency':rng.choice((None,True,100,200.5,300))}
                                              for _ in range(rng.randrange(20))]
            results.append({'resource_context':context})
        original=deepcopy(results)
        actual=kernel.frequency_medians(results)
        expected=[paired_facts._reference_frequency_medians(row) for row in results]
        assert actual==expected and results==original
        assert [[type(value) for value in row] for row in actual]==[[type(value) for value in row] for row in expected]


def test_weighted_exact_half_ties_and_point_arithmetic_keep_original_types():
    rows=[{'resource_context':{'cpu_frequency_intervals':[
        {'frequency':True,'start_ns':0,'end_ns':5},
        {'frequency':2,'start_ns':0,'end_ns':5}]}},
        {'resource_context':{'cpu_frequency_points':[{'frequency':True},{'frequency':2}]}},
        {'resource_context':{'cpu_frequency_points':[{'frequency':True}]}}]
    output=kernel.frequency_medians(rows)
    assert output==[(True,None),(1.5,None),(True,None)]
    assert type(output[0][0]) is bool and type(output[2][0]) is bool
    assert kernel.frequency_medians([{}])==[(None,None)]


def test_pair_resources_use_one_batch_and_preserve_summary_delta(monkeypatch):
    left={'resource_context':{'cpu_frequency_points':[{'frequency':10},{'frequency':20}]}}
    right={'resource_context':{'cpu_frequency_points':[{'frequency':2},{'frequency':4}]}}
    from perfsage.analysis import core,decision_kernel
    bound=decision_kernel._bound;calls=[]
    def tracked(library,name,args):
        function=bound(library,name,args)
        if name!='perfsage_measure_analysis_scopes':return function
        def execute(*values):
            request=ctypes.cast(values[0],ctypes.POINTER(core._AnalysisMeasurement)).contents
            calls.append(request.resources.contents.axis_count)
            return function(*values)
        return execute
    monkeypatch.setattr(decision_kernel,'_bound',tracked)
    actual=paired_facts._resource_delta(left,right)
    assert calls==[4] and actual['median_cpu_frequency_delta']==12
    expected=paired_facts._resource_summary_delta(*[
        paired_facts._resource_summary(row,paired_facts._reference_frequency_medians(row)) for row in (left,right)])
    assert actual==expected
    def forbidden(*args):raise AssertionError('finite native resource scope repeated Python sorting')
    monkeypatch.setattr(paired_facts,'_reference_frequency_medians',forbidden)
    assert paired_facts._resource_delta(left,right)==expected


def test_unsupported_arithmetic_does_not_reject_valid_sibling():
    rows=[{'resource_context':{'cpu_frequency_points':[{'frequency':10**400}]}},
          {'resource_context':{'cpu_frequency_points':[{'frequency':math.inf}]}},
          {'resource_context':{'cpu_frequency_intervals':[{'frequency':1,'start_ns':0,'end_ns':2**54}]}},
          {'resource_context':{'cpu_frequency_points':[{'frequency':7}]}}]
    assert kernel.frequency_medians(rows)==[None,None,None,(7,None)]
    assert paired_facts._resource_summary(rows[0])['median_cpu_frequency']==10**400
    assert paired_facts._resource_summary(rows[1])['median_cpu_frequency']==math.inf
    assert paired_facts._resource_summary(rows[2])['median_cpu_frequency']==1


def test_native_invalid_later_axis_does_not_publish_partial_results():
    import numpy as np
    from perfsage.interval_ops import native_library
    values=np.array([1.,2.]);weights=np.array([1,1],dtype=np.int64)
    axes=np.array([[0,2,0],[0,3,1]],dtype=np.int64);output=np.full((2,2),99,dtype=np.int64)
    function=kernel._bound(native_library(),'perfsage_frequency_summaries',
        (kernel._DP,kernel._IP,ctypes.c_size_t,kernel._IP,ctypes.c_size_t,kernel._IP))
    assert function(values.ctypes.data_as(kernel._DP),weights.ctypes.data_as(kernel._IP),len(values),
        axes.ctypes.data_as(kernel._IP),len(axes),output.ctypes.data_as(kernel._IP))==2
    assert output.tolist()==[[99,99],[99,99]]
