import random
import pytest
from perfsage.analysis.cpu_activity_kernel import interrupt_overlaps


def test_interrupt_running_overlap_keeps_cpus_duplicates_and_clip():
    rng=random.Random(741)
    running=[];cursor=0
    for _ in range(150):
        start=cursor+rng.randrange(5);cursor=start+rng.randrange(1,50)
        running.append((start,cursor,'running',1,2,rng.randrange(4)))
    events=[]
    for _ in range(200):
        start=rng.randrange(cursor);end=start+rng.randrange(100)
        events.append(dict(start_ns=start,end_ns=end,cpu=rng.randrange(5)))
    events.extend([events[0],dict(start_ns=0,end_ns=cursor,cpu=0)])
    actual=interrupt_overlaps(events,running,200,cursor-200)
    if actual is None:pytest.skip('new native kernel not installed')
    expected=[sum(max(0,min(cursor-200,e['end_ns'],r[1])-max(200,e['start_ns'],r[0]))
        for r in running if r[5]==e['cpu']) for e in events]
    assert actual==expected


def test_unordered_or_overlapping_running_retains_reference_path():
    rows=[(0,100,'running',1,2,0)]*100
    events=[dict(start_ns=0,end_ns=100,cpu=0)]*100
    assert interrupt_overlaps(events,rows,0,100) is None
