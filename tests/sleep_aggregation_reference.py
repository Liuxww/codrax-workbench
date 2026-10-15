"""Test-only aggregation reference; not available to production fallbacks."""
from perfsage.trace_pipeline_vnext import _merged_intervals


def _aggregate_sleep_segments(segments):
    """Frozen algorithm for checking native aggregation."""
    segments=sorted(segments,key=lambda row:(-row['duration_ns'],row['start_ns']))
    aggregate={}
    for segment in segments:
        for blocker in segment['blocker_ranking']:
            item=aggregate.setdefault(blocker['thread_id'],dict(thread_id=blocker['thread_id'],
                thread_name=blocker.get('thread_name',''),depth=blocker.get('depth',1),direct=False,
                intervals=[],segment_contributions=[],responsibility_ns=0,delegated_ns=0))
            item['depth']=min(item['depth'],blocker.get('depth',1));item['direct']|=blocker.get('direct',False)
            item['responsibility_ns']+=int(blocker.get('responsibility_ns') or 0)
            item['delegated_ns']+=int(blocker.get('delegated_ns') or 0)
            item['intervals'].extend((row['start_ns'],row['end_ns']) for row in blocker.get('intervals',[]))
            item['segment_contributions'].append(dict(start_ns=segment['start_ns'],end_ns=segment['end_ns'],
                contribution_ns=blocker['contribution_ns'],blocked_function=segment.get('blocked_function'),
                blocked_function_id=segment.get('blocked_function_id')))
    ranking=[]
    for item in aggregate.values():
        merged_intervals=_merged_intervals(item.pop('intervals'))
        item['intervals']=[dict(start_ns=left,end_ns=right) for left,right in merged_intervals]
        item['contribution_ns']=sum(right-left for left,right in merged_intervals)
        item['representative_segment']=max(item['segment_contributions'],
            key=lambda row:(row['contribution_ns'],row['end_ns']))
        ranking.append(item)
    ranking.sort(key=lambda row:(-row['contribution_ns'],row['depth'],row['thread_id']))
    return ranking,segments
