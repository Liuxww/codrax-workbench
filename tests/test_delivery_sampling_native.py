"""Removing memory cutoffs preserves the real 31-slot, 8-by-7 SYS calculation."""
from contextlib import nullcontext
from copy import deepcopy
from threading import Barrier, Lock
import hashlib
import os
import time

from perfsage import native_unit
from perfsage.vnext import delivery_control as delivery
from perfsage.vnext.native_checkpoints import _load_outcome
from perfsage.vnext.native_execution import _execute_jobs, _request
from test_checkpoint_subtrees import without_computation_stopwatch


def test_resource_guard_preserves_batch_results_statistics_and_budget(tmp_path,monkeypatch,record_property):
    import perfsage.parse_admission as admission
    from test_sys_native_facts import capture,events
    from test_native_parallel_1_sources_scopes import _config,_source
    inputs=tmp_path/'inputs';inputs.mkdir()
    facts=tmp_path/'facts';config=_config('external');config['frame_platform']='guest';config['io_conversion']={'enabled':False}
    implementation=native_unit.implementation_identity();jobs=[];all_sources=[];all_metrics=[]
    for unit in range(8):
        sources=[];assets=[]
        for index in range(7):
            name='unit-%d-source-%d'%(unit,index);path=capture(inputs/(name+'.sys'),events())
            source=_source(name,path,format='openharmony_sys',platform='aosp',execution_id='case-%d'%unit)
            source['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
            sources.append(source);assets.append(dict(source,cache_directory=str(facts/name)))
        metrics=[dict(source_id='external',metric_id=source['source_id']+'-metric',
            record_id=source['source_id']+'-record',side='target',metric_kind='jank',
            metric_definition_id='external',definition_revision='1',count=1,scope={},
            locations=[dict(trace_id=source['source_id'],unit='ns',start=1001000000,end=1032000000,thread_id=1)])
            for source in sources]
        all_metrics.extend(metrics)
        manifest=dict(run_id='delivery-sampling-batch',config=config,sources=sources,metrics=metrics,
                      local_scopes=[],comparison_context={})
        request=_request(manifest,'case-%d'%unit,'sampling-fp',implementation)
        request['continuation']={'previous':{'assets':assets}}
        jobs.append(dict(request=request,batch=dict(sources=sources)))
        all_sources.extend(sources)
    root=tmp_path/'run';root.mkdir();barrier=Barrier(8);guard=Lock();slots=[]
    execute=native_unit.execute_checkpoint
    def parallel_execute(request,*args,**kwargs):
        with guard:slots.append((request['unit_identity'],request['execution_slots']))
        barrier.wait(timeout=15)
        return execute(request,*args,**kwargs)
    monkeypatch.setattr(native_unit,'execute_checkpoint',parallel_execute)
    sampled=[]
    monkeypatch.setattr(admission,'settings',lambda *a,**k:dict(memory_bytes=2**40,root_pid=os.getpid()))
    def sample(pid):sampled.append(pid);return 0,2**40
    monkeypatch.setattr(admission,'memory_sample',sample)
    check=delivery.computation_check(lambda:None,root,31,{})
    results=[];budgets=[];references=[];outcomes=[]
    reduction=dict(schema='native-analysis-unit-reduce/1',execution_slots=4,reduction_workspace=str(root),
        frozen_input=dict(kind='trace',analysis_fingerprint='sampling-fp',implementation=implementation,
            manifest=dict(run_id='delivery-sampling-batch',config=config,sources=all_sources,metrics=all_metrics,
                          local_scopes=[],selected_history=[]),excluded_sources=[]))
    for name,cancelled in [('reference',lambda:False),('guarded',lambda:(check() or False))]:
        start=time.perf_counter()
        refs=_execute_jobs(root,deepcopy(jobs),config,31,nullcontext,cancelled,resume=False,checkpoint_stream=True)
        if name=='guarded':check.finish();check.close()
        record_property(name+'_seconds',time.perf_counter()-start)
        values=[_load_outcome(ref) for ref in refs]
        assert len(values)==8 and all(len(value['analysis']['sources'])==7 for value in values)
        assert all(source['status']=='observed' for value in values for source in value['analysis']['sources'])
        assert sum(len(value['analysis'].get('findings',[])) for value in values)>0
        outcomes.append(values)
        budgets.append([value['receipt']['budget_receipt'] for value in values])
        references.append(refs)
        results.append(native_unit.reduce_streamed(dict(reduction,receipts=refs),workspace=root))
    assert not sampled
    assert dict(slots[:8])==dict(slots[8:])
    assert sorted(value for _,value in slots[:8])==[3]+[4]*7 and sum(value for _,value in slots[:8])==31
    # Latest native queries expose their nondeterministic steady_clock timing.
    # Each raw checkpoint/hash is verified by _load_outcome above; compare all
    # frozen reference identities and every logical field except that stopwatch.
    reference_identities=[[{key:value for key,value in ref.items() if key not in ('sha256','bytes')}
                           for ref in rows] for rows in references]
    assert reference_identities[0]==reference_identities[1]
    assert without_computation_stopwatch(outcomes[0])==without_computation_stopwatch(outcomes[1])
    assert budgets[0]==budgets[1]
    normalized=[]
    for result,refs in zip(results,references):
        value=without_computation_stopwatch(result)
        by_unit={ref['unit_identity']:ref for ref in refs}
        # Audit locators must bind to this run's verified bytes before excluding
        # only their checksum, which also includes the query stopwatch above.
        for row in value['comparison_contract']['frame_matching']['matching_audit']['unit_refs']:
            asset=row['asset_ref'];reference=by_unit[asset['unit_identity']]
            assert asset=={key:reference[key] for key in asset}
            del asset['sha256']
        normalized.append(value)
    assert normalized[0]==normalized[1]
    record_property('units',8);record_property('sources_per_unit',7);record_property('lease_capacity',31)
