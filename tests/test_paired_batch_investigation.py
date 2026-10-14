"""Pair roots use the shared bounded kernel, preserving raw-difference decisions."""
from copy import deepcopy
import pytest
from perfsage.analysis import paired,frame_kernel
from perfsage.analysis.decision_kernel import supports
from perfsage.vnext.investigation_runtime import evaluate_source
from test_paired_raw_investigation import finding


def pairs(count):
    output=[]
    for i in range(count):
        target=finding('t',100_000_000,100_000_000 if i%2 else 30_000_000)
        baseline=finding('b',5_000_000,5_000_000)
        target.update(observation_id='t%d'%i,source_id='s',side='target')
        baseline.update(observation_id='b%d'%i,source_id='baseline',side='baseline')
        output.append((target,baseline))
    return output


def serial(values,constraints=None,policy=None):
    from perfsage.analysis.paired_kernel import decide_many
    results=[]
    for t,b in values:
        packet=paired._prepare_pairs([(t,b)],constraints=constraints,policy=policy)[0]
        if isinstance(packet,dict):results.append(packet);continue
        groups=paired._collect_pair_candidates(packet,constraints=constraints,policy=policy)
        decision=decide_many([paired._decision_request(packet,groups)])[0]
        results.append(paired._project_pair_candidates(packet,groups,decision))
    return results


def record(monkeypatch):
    if not supports('perfsage_analyze_frames'):pytest.skip('native frame batch unavailable')
    calls=[];original=frame_kernel._bound
    def bound(library,name,signature):
        function=original(library,name,signature)
        if name!='perfsage_analyze_frames':return function
        def execute(*args):calls.append(int(args[1]));return function(*args)
        return execute
    monkeypatch.setattr(frame_kernel,'_bound',bound)
    return calls


def test_bounded_pairs_execute_roots_once_per_batch_and_equal_serial(monkeypatch):
    values=pairs(19);before=deepcopy(values);expected=serial(values)
    calls=record(monkeypatch)
    assert paired.investigate_pairs(values)==expected
    assert calls==[8,8,3]
    assert values==before


def test_early_gates_do_not_enter_root_batch_and_duplicates_remain_independent(monkeypatch):
    values=pairs(4)
    values[0][0]['end_ns']=1_000_000  # no regression
    values[1][0]['result']['unknown_ns']=100_000_000
    values[2][0]['result']['thread_identity']={'status':'multiple_incarnations'}
    values.append(values[3])
    expected=serial(values);calls=record(monkeypatch)
    actual=paired.investigate_pairs(values)
    assert actual==expected and calls==[2]
    actual[3]['diagnostics'].append({'changed':True})
    assert actual[4]==expected[4]


def test_runtime_pair_payload_uses_same_batch_and_cancel_prevents_submission(monkeypatch):
    values=pairs(4);expected=serial(values);calls=record(monkeypatch)
    payloads=[('pair',t,b,{}, {}) for t,b in values]
    assert evaluate_source(payloads,None)==expected and calls==[4]
    calls.clear()
    def cancel():raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError,match='cancelled'):
        paired.investigate_pairs(values,check=cancel)
    assert calls==[]


def test_runtime_distinct_policy_requests_retain_independent_configuration():
    values=pairs(2);policies=[{}, {'function_load_min_duration_ms':200}]
    payloads=[('pair',t,b,{},p) for (t,b),p in zip(values,policies)]
    expected=[serial([(t,b)],policy=p)[0] for (t,b),p in zip(values,policies)]
    assert evaluate_source(payloads,None)==expected


def test_measurement_root_and_final_decision_each_use_one_call_per_bounded_batch(monkeypatch):
    from perfsage.analysis import decision_kernel,paired_kernel
    from perfsage.interval_ops import native_library
    if decision_kernel._bound(native_library(),'perfsage_pair_decision_abi',())()!=2:
        pytest.skip('raw candidate ABI unavailable')
    values=pairs(19);expected=serial(values);calls=record(monkeypatch)
    measured=[];decided=[]
    def track(module,name,counts,count):
        original=module._bound
        def bound(library,symbol,signature):
            function=original(library,symbol,signature)
            if symbol!=name:return function
            def execute(*args):counts.append(count(args));return function(*args)
            return execute
        monkeypatch.setattr(module,'_bound',bound)
    track(decision_kernel,'perfsage_measure_analysis_scopes',measured,lambda args:int(args[0]._obj.function_count))
    track(paired_kernel,'perfsage_decide_pairs',decided,lambda args:int(args[1]))
    assert paired.investigate_pairs(values)==expected
    assert measured==[16,16,6] and calls==[8,8,3] and decided==[8,8,3]


def test_measurement_batch_preserves_pair_side_order_and_independent_outputs():
    from perfsage.analysis.paired_facts import measure_pair,measure_pairs
    values=pairs(19)
    for i,(target,baseline) in enumerate(values):
        for finding,frequency in ((target,100+i),(baseline,80+i)):
            finding['result']['resource_context']['cpu_frequency_points']=[{'frequency':frequency}]
    expected=[measure_pair(t,b) for t,b in values]
    assert measure_pairs(iter(values))==expected
    assert measure_pairs([])==[]
    duplicate=measure_pairs([values[0],values[0]])
    duplicate[0]['function_deltas'][0]['changed']=True
    assert duplicate[1]==expected[0]


@pytest.mark.parametrize('stage',['measurement','candidates'])
def test_cancellation_between_stages_prevents_next_native_submission(monkeypatch,stage):
    values=pairs(2);before=deepcopy(values);cancelled=[False];calls=record(monkeypatch)
    name='measure_pairs' if stage=='measurement' else '_collect_pair_candidates'
    original=getattr(paired,name)
    def execute(*args,**kwargs):
        result=original(*args,**kwargs);cancelled[0]=True;return result
    monkeypatch.setattr(paired,name,execute)
    def check():
        if cancelled[0]:raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError,match='cancelled'):
        paired.investigate_pairs(values,check=check)
    assert calls==([] if stage=='measurement' else [2])
    assert values==before
