from collections import defaultdict
from copy import deepcopy
import random
from perfsage.analysis import mechanisms


def test_unit_count_empty_and_first_seen_order():
    from perfsage.analysis.statistical_projection import count_groups
    assert count_groups(iter(())) == []
    assert count_groups(iter(['second', 'first', 'second'])) == [('second', 2), ('first', 1)]


def reference(findings):
    totals=defaultdict(int);dirty=defaultdict(int);cache={}
    for row in findings:
        if row.get('side')!='target' or row.get('metric_kind')!='jank':continue
        scope=row.get('scope') or {};key=(mechanisms._platform(row),scope.get('application'),scope.get('test_case'))
        totals[key]+=1;cache[row['observation_id']]=row['candidates']
        for candidate in row['candidates']:
            if candidate['id']=='harmony_dirty_layout':dirty[key,candidate['title']]+=1
    return {key:dict(total=value,dirty_layout={title:count for (group,title),count in dirty.items() if group==key})
            for key,value in totals.items()},cache


def test_recurrence_matches_existing_counts_order_and_duplicate_cache_ownership(monkeypatch):
    rng=random.Random(1314);rows=[]
    for i in range(1000):
        rows.append(dict(observation_id=str(i%37),side=rng.choice(['target','target','baseline']),
            metric_kind=rng.choice(['jank','jank','startup']),
            scope={'platform':'openharmony','application':'app'+str(i%9),'test_case':i%12},
            candidates=[{'id':rng.choice(['harmony_dirty_layout','other']),'title':'title'+str(rng.randrange(10))}
                        for j in range(rng.randrange(4))]))
    expected,cache=reference(rows);before=deepcopy(rows);actual_cache={}
    monkeypatch.setattr(mechanisms,'_mechanism_candidates',lambda row:row['candidates'])
    actual=mechanisms.build_frame_mechanism_context(iter(rows),actual_cache)
    assert actual==expected and actual_cache==cache and rows==before
    assert list(actual)==list(expected)
    assert all(list(actual[key]['dirty_layout'])==list(expected[key]['dirty_layout']) for key in actual)


def test_cohort_counts_use_one_shared_projection(monkeypatch):
    from perfsage.analysis import statistical_projection
    rows=[dict(observation_id=str(i),side='target',metric_kind='jank',scope={'test_case':i},
        candidates=[{'id':'harmony_dirty_layout','title':'layout'}]) for i in range(100)]
    monkeypatch.setattr(mechanisms,'_mechanism_candidates',lambda row:row['candidates'])
    project=statistical_projection.count_groups;calls=[]
    def record(records):
        records=list(records);calls.append(len(records));return project(records)
    monkeypatch.setattr(statistical_projection,'count_groups',record)
    assert len(mechanisms.build_frame_mechanism_context(rows))==100
    assert calls==[200]
