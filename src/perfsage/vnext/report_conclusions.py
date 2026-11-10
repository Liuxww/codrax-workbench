"""Bounded report display of saved verdicts; no root or impact recomputation."""
from ..analysis.explanations import is_unresolved_placeholder
from ..analysis.impact import measured_impact_order
from ..analysis.result_formatting import impact_text,saved_io_objects

MAX_FRAME_CONCLUSIONS=5


def _native_rejected_supplementary(row):
    """Honor saved native admission; do not recompute the impact threshold."""
    if row.get('supplementary') is not True:return False
    verdict=row.get('state_hypothesis')
    return row.get('impact_admission')=='below_threshold' or (
        isinstance(verdict,dict) and verdict.get('impact_admission')=='below_threshold')


def finalize_conclusions(causes,primary_rank=1,*,impact_order=False,primary_first=False,preserve_ranks=False):
    rows=[];unresolved=None;unresolved_notes=[]
    for cause in causes:
        if _native_rejected_supplementary(cause):continue
        row=dict(cause)
        guidance=row.get('code_guidance')
        if isinstance(guidance,dict):
            # Source references remain evidence; paused intervention text does not.
            row['code_guidance']={key:value for key,value in guidance.items()
                                  if key not in ('direction','verification')}
        row['_display_primary']=cause.get('rank')==primary_rank
        if row.get('root_cause_id')=='unknown' or is_unresolved_placeholder(row.get('root_cause')):
            for note in [row.get('evidence'),row.get('evidence_details')]+list(row.get('unresolved_details') or []):
                if note and note not in unresolved_notes:unresolved_notes.append(note)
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
    # Presentation only: late native additions/title projection can leave an
    # unresolved slot after append_explanations has already done its cleanup.
    details_only=bool(unresolved and any(row is not unresolved and row.get('root_cause') and
        not (row.get('source')=='native_content_submission' and row.get('presentation_claim') is True) and
        row.get('status') not in ('insufficient','candidate','unavailable') for row in rows))
    if details_only:rows=[row for row in rows if row is not unresolved]
    if primary_first:
        primary=[row for row in rows if row['_display_primary']]
        secondary=[row for row in rows if not row['_display_primary']]
        rows=primary+(measured_impact_order(secondary) if impact_order else secondary)
    elif impact_order:rows=measured_impact_order(rows)
    omitted=max(0,len(rows)-MAX_FRAME_CONCLUSIONS)
    kept=rows[:MAX_FRAME_CONCLUSIONS]
    # The native deadline rule explicitly requires this supply cause to be
    # shown even when its impact falls outside the normal display quota.
    required=[row for row in rows if row.get('supply_output_rule')=='threshold_crossing']
    for row in required:
        if row in kept:continue
        replacement=next((i for i in range(len(kept)-1,-1,-1)
                          if kept[i].get('supply_output_rule')!='threshold_crossing'),None)
        if replacement is not None:kept[replacement]=row
    rows=[row for row in rows if any(row is selected for selected in kept)]
    if details_only and rows:
        # Attach after sorting/capping so the saved investigation stays visible.
        # Do not transfer the removed primary marker or any impact/statistics.
        owner=next((row for row in rows if row['_display_primary']),rows[0])
        notes=unresolved_notes or [unresolved['evidence']]
        owner['unresolved_details']=list(dict.fromkeys(list(owner.get('unresolved_details') or [])+notes))
        detail='未确认信息（仅作调查详情）：\n'+'\n'.join(notes)
        owner['evidence_details']='\n'.join(filter(None,[owner.get('evidence_details') or owner.get('evidence'),detail]))
    selected=next((i+1 for i,row in enumerate(rows) if row['_display_primary']),0)
    for i,row in enumerate(rows):
        row.pop('_display_primary',None)
        if not preserve_ranks:row['rank']=i+1
    return rows,selected,omitted


def project_saved_conclusions(page):
    """Apply existing placeholder cleanup to saved cards without changing chart ranks."""
    def clean(rows):
        if not any(_native_rejected_supplementary(row) or row.get('root_cause_id')=='unknown' or is_unresolved_placeholder(row.get('root_cause'))
                   for row in rows):return rows
        cleaned=finalize_conclusions(rows,preserve_ranks=True)[0]
        return cleaned if len(cleaned)<len(rows) else rows
    result=dict(page)
    for side in ('target','baseline'):
        frame=page.get(side)
        if not isinstance(frame,dict):continue
        rows=frame.get('analysis_results') or []
        cleaned=clean(rows)
        if cleaned==rows:continue
        frame=dict(frame,analysis_results=cleaned)
        if cleaned and is_unresolved_placeholder(frame.get('root_cause')):
            frame['root_cause']=cleaned[0]['root_cause']
        if frame.get('displayed_primary_problem') and (is_unresolved_placeholder(
                frame['displayed_primary_problem'].get('label')) or
                any(_native_rejected_supplementary(row) for row in rows)):
            from .problem_overview import displayed_problem
            frame['displayed_primary_problem']=displayed_problem(frame)
        result[side]=frame
    if page.get('difference_results'):
        result['difference_results']=clean(page['difference_results'])
    return result
