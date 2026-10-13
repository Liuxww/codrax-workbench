import random
import pytest
from perfsage.analysis.function_tree_kernel import build
from perfsage import startup_pipeline


def reference_names(rows,position):
    by_id={r.get('id'):r for r in rows};path=[];seen=set();current=rows[position]
    while current is not None and current.get('id') not in seen:
        seen.add(current.get('id'));path.append(str(current.get('name') or ''))
        current=by_id.get(current.get('parent_id'))
    return list(reversed(path))


def test_native_paths_keep_missing_duplicate_and_cyclic_identity():
    rng=random.Random(912)
    for _ in range(20):
        rows=[dict(id=rng.choice([None]+list(range(120))),parent_id=rng.randrange(180),name='n'+str(i))
              for i in range(150)]
        paths=build(rows)
        if paths is None:pytest.skip('function ancestry kernel not installed')
        assert [paths.names(i,rows) for i in range(len(rows))]==[reference_names(rows,i) for i in range(len(rows))]


def test_complete_startup_projection_remains_equal(monkeypatch):
    from perfsage.analysis import function_tree_kernel
    rows=[dict(id=i,parent_id=i-1 if i else None,name='function'+str(i),start_ns=i*1000,end_ns=i*1000+1000,
        marker_complete=i%3!=0) for i in range(150)]
    raw=dict(first_ns=0,last_ns=200000,functions={'10':rows},thread_names={'10':'app.name'},states={},binder_events=[])
    original=function_tree_kernel.build
    if original(rows) is None:pytest.skip('function ancestry kernel not installed')
    candidate=startup_pipeline._startup_facts(raw)
    monkeypatch.setattr(function_tree_kernel,'build',lambda rows:None)
    reference=startup_pipeline._startup_facts(raw)
    assert candidate==reference
