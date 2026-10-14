"""Evidence projection remains exact while avoiding candidate-times-source scans."""
import random
import pytest
from perfsage.analysis import paired


def reference(finding,name):
    return [dict(thread_id=row.get('thread_id',finding['thread_id']),name=row['name'],
        start_ns=max(finding['start_ns'],row['start_ns']),end_ns=min(finding['end_ns'],row['end_ns']))
        for row in finding['result']['functions'] if row.get('name')==name
        and row['start_ns']<finding['end_ns'] and row['end_ns']>finding['start_ns']][:32]


def test_name_identity_source_order_half_open_and_incomplete_markers():
    rng=random.Random(296);rows=[]
    for _ in range(1000):
        a=rng.randrange(100);rows.append(dict(name=rng.choice(('work 1','work 2','Work 1')),start_ns=a,
            end_ns=a+rng.randrange(1,20),thread_id=rng.randrange(3),marker_complete=rng.choice((True,False,None))))
    finding=dict(thread_id=3,start_ns=20,end_ns=80,result={'functions':rows})
    indexed,incomplete=paired._function_evidence(rows)
    for name in ('work 1','work 2','Work 1','missing'):
        assert (name in incomplete)==any(row.get('name')==name and row.get('marker_complete') is False for row in rows)
        assert paired._markers(finding,{'function':name},functions=indexed.get(name,[]))==reference(finding,name)
        assert [id(row) for row in indexed.get(name,[])]==[id(row) for row in rows if row.get('name')==name]


def test_marker_limit_does_not_hide_invalid_later_matching_evidence():
    rows=[dict(name='work',start_ns=0,end_ns=10) for _ in range(32)]+[dict(name='work',start_ns=0)]
    finding=dict(thread_id=3,start_ns=0,end_ns=10,result={'functions':rows})
    index,_=paired._function_evidence(rows)
    with pytest.raises(KeyError):paired._markers(finding,{'function':'work'},functions=index['work'])


def test_complete_pair_decision_matches_scan_projection(monkeypatch):
    from copy import deepcopy
    def finding(identity,duration):
        rows=[dict(id=i,parent_id=None,name='work'+str(i%30),start_ns=i*1000,
            end_ns=i*1000+10000,complete=True,scheduler_coverage_complete=True,
            states_ns={'running':10000}) for i in range(2000)]
        return dict(observation_id=identity,thread_id=7,start_ns=0,end_ns=duration,metric_kind='jank',
            result=dict(states_ns={'running':duration},unknown_ns=0,functions=rows,
                resource_context={'target_running_intervals':[dict(start_ns=0,end_ns=duration)]}))
    target,baseline=finding('target',100000000),finding('baseline',50000000)
    original=deepcopy((target,baseline))
    actual=paired.investigate_pair(target,baseline)
    class Scan:
        def __init__(self,rows):self.rows=rows
        def get(self,name,default):return [row for row in self.rows if row.get('name')==name]
    def scan(rows):
        return Scan(rows),{row.get('name') for row in rows if row.get('marker_complete') is False}
    monkeypatch.setattr(paired,'_function_evidence',scan)
    assert paired.investigate_pair(target,baseline)==actual
    assert (target,baseline)==original
