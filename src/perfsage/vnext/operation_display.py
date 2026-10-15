"""Bounded report selection; never changes matching, detection or root populations."""
from collections import deque
import heapq

FIELDS=('application_name','application','test_case_name','test_case_execution_id','operation_index','operation_name')


def coverage_key(row):
    return (row.get('source_id'),row.get('side'))+tuple(row.get('scope',{}).get(k) for k in FIELDS)


class FrameDisplay:
    """Keep a bounded prefix per source/operation, sharing slots across all groups."""
    def __init__(self,limit):
        if isinstance(limit,bool) or not isinstance(limit,int) or limit<0:raise ValueError('invalid display limit')
        self.limit=limit;self.groups={};self.buckets={};self.heap=[];self.size=0;self.position=0

    def register(self,row):
        key=coverage_key(row)
        if key not in self.groups:
            self.groups[key]=dict(source_id=row['source_id'],side=row['side'],
                scope={k:row.get('scope',{}).get(k) for k in FIELDS},matched=0,displayed=0,ordinal=len(self.groups))
            self.buckets[key]=deque()
        return key

    def add(self,row,*,count=True):
        key=self.register(row);bucket=self.buckets[key]
        if count:self.groups[key]['matched']+=1
        position=self.position;self.position+=1
        if not self.limit:return
        if self.size>=self.limit:
            while self.heap:
                negative,_,other=self.heap[0]
                if -negative==len(self.buckets[other]):break
                heapq.heappop(self.heap)
            negative,_,other=self.heap[0]
            if -negative<=len(bucket):return
            heapq.heappop(self.heap)
            self.buckets[other].pop();self.size-=1
            heapq.heappush(self.heap,(-len(self.buckets[other]),self.groups[other]['ordinal'],other))
        bucket.append((position,row));self.size+=1
        heapq.heappush(self.heap,(-len(bucket),self.groups[key]['ordinal'],key))
        if len(self.heap)>self.limit+2*len(self.groups):
            self.heap=[(-len(rows),self.groups[k]['ordinal'],k) for k,rows in self.buckets.items() if rows]
            heapq.heapify(self.heap)

    def finish(self):
        ordered=sorted((item for bucket in self.buckets.values() for item in bucket),key=lambda item:item[0])
        coverage=[]
        for key,group in self.groups.items():
            coverage.append({k:v for k,v in dict(group,displayed=len(self.buckets[key]),
                omitted=group['matched']-len(self.buckets[key])).items() if k!='ordinal'})
        return [row for _,row in ordered],coverage


def merge_payloads(payloads,limit=20000,sources=()):
    """Merge every receipt, carrying full coverage even if its rows were sampled."""
    payloads=[p for p in payloads if p is not None]
    if not payloads:return None
    display=FrameDisplay(limit)
    for payload in payloads:
        for group in payload.get('coverage',[]):
            key=display.register(group)
            display.groups[key]['matched']+=group['matched']
        for row in payload['rows']:display.add(row,count='coverage' not in payload)
    rows,coverage=display.finish()
    if sources:
        order={row['source_id']:i for i,row in enumerate(sources)}
        rows.sort(key=lambda row:order[row['source_id']])
    from ..analysis.diagnostic_counters import reduce
    omitted,unscoped=reduce([[p['omitted'] for p in payloads]+[len(p['rows']) for p in payloads]+[-len(rows)],
                             [p['unscoped'] for p in payloads]])
    return dict(payloads[0],rows=rows,coverage=coverage,omitted=omitted,unscoped=unscoped,
        behavior_findings=[row for p in payloads for row in p.get('behavior_findings',[])],
        alignment=[row for p in payloads for row in p.get('alignment',[])],
        display_sampling='balanced-source-operation/1')
