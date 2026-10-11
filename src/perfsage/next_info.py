"""Version-gated scheduler snapshots; unverified formats remain opaque."""
import re
from bisect import bisect_left, bisect_right


def parse_next_info(raw):
    parts=str(raw).split(',')
    # Four-field commercial formats are NOT known prefixes of this schema.
    if len(parts) not in (5,6):return None
    if not re.fullmatch(r'(?:0x)?[0-9a-fA-F]{1,16}',parts[0]):return None
    if any(not re.fullmatch(r'[0-9]{1,7}',p) for p in parts[1:]):return None
    mask=int(parts[0],16);values=list(map(int,parts[1:]))
    if not mask or values[0]>1024 or values[1]>3 or values[2]>1 or values[3]>4:return None
    if len(values)==5 and values[4]>15:return None
    return dict(raw=raw,format='harmony_next_info_5_6',allowed_cpus=[cpu for cpu in range(64) if mask&(1<<cpu)],
                load=values[0],sched_group=values[1],ices_boost=bool(values[2]),
                smt_expel=values[3],cgroup_id=values[4] if len(values)==5 else None)


def constraint_context(raw,tid,start,end):
    """Bracket snapshots with matching masks; never extrapolate the last sample.

    CPU occupancy is indexed once per immutable snapshot, then queried locally.
    A gap or unrecognized next_info is an attribution barrier.
    """
    points=raw.get('next_info',{}).get(str(tid),[])
    if not points:return {}
    cache=raw.setdefault('_constraint_point_starts',{})
    if str(tid) not in cache:cache[str(tid)]=[p[0] for p in points]
    starts=cache[str(tid)]
    points=points[max(0,bisect_right(starts,start)-1):bisect_left(starts,end)+1]
    epochs=[]
    for left,right in zip(points,points[1:]):
        if left[0]>=end:break
        if right[0]<=start:continue
        first=parse_next_info(left[1]);last=parse_next_info(right[1])
        if not first or not last or first['raw']!=last['raw']:continue
        a,b=max(start,left[0]),min(end,right[0])
        if b>a:epochs.append(dict(first,start_ns=a,end_ns=b,source_lines=[left[2],right[2]]))
    if not epochs:return {}
    index=raw.get('_constraint_cpu_index')
    if index is None:
        by_cpu={}
        for owner,rows in raw.get('states',{}).items():
            for row in rows:
                if row[2]=='running' and len(row)>5 and row[5] is not None and int(row[5])>=0:
                    by_cpu.setdefault(int(row[5]),[]).append((row[0],row[1],int(owner)))
        index={cpu:sorted(rows) for cpu,rows in by_cpu.items()}
        raw['_constraint_cpu_index']=index
        raw['_constraint_cpu_starts']={cpu:[r[0] for r in rows] for cpu,rows in index.items()}
    occupancy=[]
    for cpu,rows in index.items():
        starts=raw['_constraint_cpu_starts'][cpu]
        lo=max(0,bisect_right(starts,start)-1);hi=bisect_left(starts,end)
        occupancy.extend(dict(cpu=cpu,thread_id=owner,start_ns=max(a,start),end_ns=min(b,end))
                         for a,b,owner in rows[lo:hi] if b>start and a<end)
    states=raw.get('states',{}).get(str(tid),[])
    cache=raw.setdefault('_constraint_state_starts',{})
    if str(tid) not in cache:cache[str(tid)]=[r[0] for r in states]
    starts=cache[str(tid)]
    states=states[max(0,bisect_right(starts,start)-1):bisect_left(starts,end)]
    waits=[dict(start_ns=max(start,r[0]),end_ns=min(end,r[1])) for r in states
           if r[2]=='runnable' and r[0]<end and r[1]>start]
    idle=[dict(row,start_ns=max(start,row['start_ns']),end_ns=min(end,row['end_ns']))
          for row in raw.get('cpu_idle_intervals',[]) if row['start_ns']<end and row['end_ns']>start]
    return dict(next_info_epochs=epochs,constraint_cpu_running=occupancy,
                constraint_runnable_intervals=waits,constraint_cpu_idle=idle)
