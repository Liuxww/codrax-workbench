"""More cohorts than open files retain every record across handle eviction."""
from copy import deepcopy
import hashlib
import json

from perfsage import native_unit


def test_hot_cohorts_and_many_cold_cohorts_preserve_complete_global_selection(tmp_path):
    rows=[];ordinals={'t':0,'b':0}
    for _ in range(5):
        for cohort in range(40):
            for name in ('FrameHot','FrameGroup'+chr(65+cohort//26)+chr(65+cohort%26)):
                for source,side,duration in [('t','target',50_000_000),('b','baseline',10_000_000)]:
                    ordinal=ordinals[source];ordinals[source]+=1
                    rows.append(dict(source_id=source,side=side,thread_id=100,row_id=ordinal,
                        key='100:'+str(ordinal),name=name,duration_ns=duration))
    catalogue=dict(analysis=dict(fragment_candidates=dict(schema='native-fragment-candidates/1',
        source_identities=[dict(source_id='t',side='target'),dict(source_id='b',side='baseline')],
        thread_signals=[],rows=rows)))
    path=tmp_path/'catalogue.json';work=tmp_path/'sort'
    def plan(values):
        value=deepcopy(catalogue);value['analysis']['fragment_candidates']['rows']=values
        raw=json.dumps(value,separators=(',',':')).encode();path.write_bytes(raw)
        result=native_unit.plan_fragments(dict(schema='native-fragment-plan-request/1',
            catalog_refs=[dict(path=str(path),sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw))],
            budgets=dict(max_unlabelled_observations=20),work_directory=str(work)))
        assert list(work.iterdir())==[]
        return result
    mixed=plan(rows)
    grouped=plan(sorted(rows,key=lambda row:(row['name'],row['source_id'],row['row_id'])))
    assert mixed.pop('plan_identity')!=grouped.pop('plan_identity')  # different physical catalogue hashes
    assert mixed==grouped
    assert mixed['inventory']['candidate_fragments']==800
    assert len(mixed['inventory']['cohorts'])==41
    assert mixed['inventory']['materialized_fragments']==20
    assert mixed['planning_resources']==dict(sort_buffer_records=65536,merge_fan_in=32,
                                             retained_selections=20,trace_facts_retained=0)
