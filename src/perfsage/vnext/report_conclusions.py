"""Bounded report display of saved verdicts; no root or impact recomputation."""
from ..analysis.explanations import is_unresolved_placeholder
from ..analysis.impact import measured_impact_order
from ..analysis.result_formatting import impact_text,saved_io_objects

MAX_FRAME_CONCLUSIONS=5


def finalize_conclusions(causes,primary_rank=1,*,impact_order=False,primary_first=False):
    rows=[];unresolved=None
    for cause in causes:
        row=dict(cause)
        row['_display_primary']=cause.get('rank')==primary_rank
        if row.get('root_cause_id')=='unknown' or is_unresolved_placeholder(row.get('root_cause')):
            if unresolved is None:
                unresolved=row;rows.append(row)
                row['unresolved_details']=[]
            unresolved['_display_primary']|=row['_display_primary']
            note=row.get('evidence')
            if note and note not in unresolved['unresolved_details']:unresolved['unresolved_details'].append(note)
            continue
        objects=saved_io_objects(row)
        if objects:row['io_objects']=objects
        if row.get('root_cause_id') in ('bufferqueue_wait','buffer_wait'):
            if row.get('evidence'):row['evidence_details']=row['evidence']
            row['evidence']='Buffer 提交／请求阶段等待 %s；按等待区间并集计量，不重复累加下游工作。'%impact_text(row)
        rows.append(row)
    if unresolved and len(unresolved['unresolved_details'])>1:
        unresolved['evidence_details']='\n'.join(unresolved['unresolved_details'])
        unresolved['evidence']='已合并 %d 条未明确结论；现有证据不足以确认原因。'%len(unresolved['unresolved_details'])
    elif unresolved and not unresolved.get('evidence'):
        unresolved['evidence']='现有证据不足以确认原因。'
        if unresolved['unresolved_details']:unresolved['evidence_details']=unresolved['unresolved_details'][0]
    if primary_first:
        primary=[row for row in rows if row['_display_primary']]
        secondary=[row for row in rows if not row['_display_primary']]
        rows=primary+(measured_impact_order(secondary) if impact_order else secondary)
    elif impact_order:rows=measured_impact_order(rows)
    omitted=max(0,len(rows)-MAX_FRAME_CONCLUSIONS)
    rows=rows[:MAX_FRAME_CONCLUSIONS]
    selected=next((i+1 for i,row in enumerate(rows) if row['_display_primary']),0)
    for i,row in enumerate(rows):
        row.pop('_display_primary',None);row['rank']=i+1
    return rows,selected,omitted
