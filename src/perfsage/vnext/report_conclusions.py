"""Bounded report display of saved verdicts; no root or impact recomputation."""
from ..analysis.explanations import is_unresolved_placeholder
from ..analysis.impact import measured_impact_order
from ..analysis.result_formatting import impact_text,saved_io_objects

MAX_FRAME_CONCLUSIONS=5
HIGHER_CAPACITY_OBSERVATIONS={
    'cpu_not_migrated_to_higher_capacity',
    'cpu_higher_capacity_occupied',
}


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
    # Placement overlap is observed scheduler time. Keep the existing causes'
    # order before appending placement observations to the display list.
    placement=[row for row in rows if row.get('root_cause_id') in HIGHER_CAPACITY_OBSERVATIONS]
    if placement:
        rows=[row for row in rows if row.get('root_cause_id') not in HIGHER_CAPACITY_OBSERVATIONS]
    if primary_first:
        primary=[row for row in rows if row['_display_primary']]
        secondary=[row for row in rows if not row['_display_primary']]
        rows=primary+(measured_impact_order(secondary) if impact_order else secondary)
    elif impact_order:rows=measured_impact_order(rows)
    rows.extend(placement)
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


from html import escape


def _identity(frame):
    keys=('source_id','side','thread_id','start_ns','end_ns')
    return tuple(frame.get(key) for key in keys)


def _text(value):
    if value is None:return '未提供'
    if isinstance(value,(list,tuple)):return '、'.join(_text(item) for item in value) or '无'
    if isinstance(value,dict):return '；'.join(str(key)+'：'+_text(item) for key,item in value.items()) or '无'
    labels={'heuristic_not_measured':'启发式折算，非实测',
        'unavailable_without_frame_dependency_path':'缺少帧依赖路径，无法计算',
        'insufficient':'证据不足','supported':'证据支持','admitted':'已准入',
        'measured_impact_below_frame_threshold':'观测影响量低于帧准入阈值',
        'scheduler_states':'线程调度状态','priority_samples':'线程优先级采样',
        'function_calls':'函数调用','running_intervals':'Running 区间',
        'wakeup_edge':'等待结束处唤醒关系推导','lock_wait_dependency':'锁等待依赖',
        'complete':'完整','unknown':'未知','incomplete':'不完整'}
    return labels.get(str(value),str(value))


def _ms(value):
    return '未提供' if not isinstance(value,(int,float)) else '%.3f ms'%(value/1e6)


def _table(headers,rows):
    return '<div style="overflow-x:auto"><table><thead><tr>'+''.join('<th>'+escape(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+escape(_text(cell))+'</td>' for cell in row)+'</tr>' for row in rows)+'</tbody></table></div>'


def _audits(value):
    """Walk only saved native cause trees; do not infer missing decisions."""
    if isinstance(value,dict):
        if isinstance(value.get('decision_audit'),dict):yield value
        for key,item in value.items():
            if key not in ('decision_audit','primary_conclusion'):yield from _audits(item)
    elif isinstance(value,list):
        for item in value:yield from _audits(item)


def _details(causes):
    supply=[];audits=[];chains=[];seen=set()
    for cause in causes:
        name=cause.get('root_cause') or cause.get('root_cause_id') or '未命名原因'
        value=cause.get('supply_counterfactual')
        if value:
            ratio=value.get('coverage_ratio')
            supply.append([name,_ms(value.get('observed_running_ns')),
                '未提供' if ratio is None else '%.1f%%'%(ratio*100),
                _ms(value.get('impact_duration_ns')),value.get('compute_scale_basis'),
                value.get('impact_basis'),value.get('threshold_crossing_status'),_ms(value.get('wall_clock_benefit_ns'))])
        for item in _audits(cause):
            audit=item['decision_audit'];key=item.get('id') or repr(audit)
            if key in seen:continue
            seen.add(key);coverage=audit.get('coverage') or {}
            audits.append([name,item.get('thread_id'),audit.get('checked_fact_families'),
                '完整' if coverage.get('complete') is True else '不完整' if coverage.get('complete') is False else '未提供',
                _ms(coverage.get('unknown_ns')),_ms(item.get('observed_ns')),
                _ms(item.get('impact_threshold_ns')),audit.get('outcome'),audit.get('reason'),audit.get('gaps')])
        for chain in cause.get('blocking_chain') or []:
            intervals=chain.get('intervals') or []
            window='；'.join('[%s, %s) ms'%('%.3f'%(i['start_ns']/1e6),'%.3f'%(i['end_ns']/1e6)) for i in intervals if isinstance(i.get('start_ns'),(int,float)) and isinstance(i.get('end_ns'),(int,float)))
            result=chain.get('result') or {}
            chains.append([name,chain.get('thread_id',result.get('thread_id')),chain.get('thread_name') or chain.get('name'),
                chain.get('relation'),chain.get('owner_source'),window or '未提供',
                chain.get('root_status',result.get('status')),chain.get('blocking_status',cause.get('blocking_status'))])
    blocks=[]
    if supply:
        blocks.append('<h4>影响量口径</h4><p>以下为保存的 CPU 工作折算及覆盖情况，不等同于帧墙钟收益；缺少依赖路径或实测收益时，不能直接折算减少的丢帧数。</p>'+_table(
            ['原因','观测 Running','覆盖率','供给折算影响量','算力依据','影响量依据','阈值跨越状态','墙钟收益'],supply))
    if audits:
        blocks.append('<h4>原生核查与未确认原因</h4>'+_table(
            ['所属原因','核查线程 TID','已检查事实','区间覆盖','未知时长','观测量','准入阈值','判定','判定依据','事实缺口'],audits))
    if chains:
        blocks.append('<h4>已观测阻塞链</h4><p>时间区间为当前来源 Trace 的时间坐标，采用半开区间。这里只展示已保存依赖，不拼接为完整关键路径，各行时长不相加。</p>'+_table(
            ['所属原因','关联 TID','线程名称','依赖关系','关联依据','等待区间','根因调查状态','阻塞调查状态'],chains))
    return ''.join(blocks)


class PreanalysisDetails:
    """Collect only frame identities already referenced by operation answers."""
    def __init__(self,overview):
        self.requested=set();self.saved={}
        for operation in (overview.get('operation_comparison') or {}).get('rows') or []:
            for frame in (operation.get('agent_analysis') or {}).get('frame_comparisons') or []:
                for item in [frame['target_frame']]+(frame.get('baseline_frames') or []):
                    identity=_identity(item)
                    if all(value is not None for value in identity):self.requested.add(identity)

    def add(self,row):
        key=_identity(row)
        if key not in self.requested:return
        card=row.get('frame_card') or {}
        target=card.get('target') or {}
        self.saved.setdefault(key,target.get('analysis_results') or [])

    def project(self,overview):
        comparison=overview.get('operation_comparison') or {};operations=[]
        for operation in comparison.get('rows') or []:
            analysis=operation.get('agent_analysis') or {};html=analysis.get('html') or '';blocks=[];seen=set()
            for frame in analysis.get('frame_comparisons') or []:
                for item in [frame['target_frame']]+(frame.get('baseline_frames') or []):
                    key=_identity(item)
                    if key in seen:continue
                    seen.add(key);body=_details(self.saved.get(key) or [])
                    if not body:continue
                    label=('目标' if item.get('side')=='target' else '基线')+' VSync '+str(item.get('vsync_id','未提供'))+' · TID '+str(item.get('thread_id','未提供'))
                    button='<button type="button" data-codrax-frame="'+escape(frame['comparison_id'],quote=True)+'">查看帧分析</button>'
                    blocks.append('<details><summary>'+escape(label)+'</summary>'+button+body+'</details>')
            marker='data-preanalysis-details'
            anchor=html.find('<section><h2>辅助统计与快速分析</h2>')
            end=html.find('</section>',anchor) if anchor>=0 else -1
            if blocks and marker not in html and end>=0:
                addition='<details '+marker+'><summary><h3 style="display:inline">预分析取证详情</h3></summary><p>仅展示本操作已调查帧的内核保存事实，供核对逐帧结论；未保存的字段显示为“未提供”。</p>'+''.join(blocks)+'</details>'
                operation=dict(operation,agent_analysis=dict(analysis,html=html[:end]+addition+html[end:]))
            operations.append(operation)
        return dict(overview,operation_comparison=dict(comparison,rows=operations))
