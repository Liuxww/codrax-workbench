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


def finalize_conclusions(causes,primary_rank=1,*,impact_order=False,primary_first=False,preserve_ranks=False,evidence_only=False):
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
    # Ledger frames retain evidence for every eligible component. Only cards
    # without a ledger need the legacy display quota.
    omitted=0
    if not evidence_only:
        # Placement overlap is observed scheduler time. Keep the existing causes'
        # order before appending placement observations to the display list.
        wake_families=('d_wakeup_dependency','sleep_wakeup_dependency')
        dependencies=[row for row in rows
                      if (row.get('investigation_parent') or {}).get('family') in wake_families]
        if dependencies:
            rows=[row for row in rows
                  if (row.get('investigation_parent') or {}).get('family') not in wake_families]
        placement=[row for row in rows if row.get('root_cause_id') in HIGHER_CAPACITY_OBSERVATIONS]
        if placement:
            rows=[row for row in rows if row.get('root_cause_id') not in HIGHER_CAPACITY_OBSERVATIONS]
        if primary_first:
            primary=[row for row in rows if row['_display_primary']]
            secondary=[row for row in rows if not row['_display_primary']]
            rows=primary+(measured_impact_order(secondary) if impact_order else secondary)
        elif impact_order:rows=measured_impact_order(rows)
        rows.extend(placement)
        rows.extend(dependencies)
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


def admitted_differences(page):
    """Older phased cards stored every local lead, including unconfirmed ones."""
    rows=page.get('difference_results') or []
    attr=(page.get('difference_investigation') or {}).get('attribution')
    if not attr:return rows
    rank=attr.get('matched_rank')
    return [row for row in rows if row.get('rank')==rank] if rank else []


def saved_priority_evidence(cause):
    """Repair legacy native dependency labels from the same worker and wait only."""
    evidence=cause.get('evidence') or ''
    if '优先级 0，Runnable' not in evidence:return evidence
    from ..analysis.results import wait_evidence_text
    for peer in cause.get('blocking_chain') or ():
        tid=peer.get('thread_id')
        marker=f'（TID {tid}'
        start=evidence.find(marker+'，')
        if start<0:start=evidence.find(marker+'）')
        if start<0:continue
        end=evidence.find('（TID ',start+1)
        if end<0:end=len(evidence)
        section=evidence[start:end]
        root=peer.get('root_cause') or {}
        for verdict in (root,*((peer.get('result') or {}).get('hypotheses') or ())):
            detail=verdict.get('priority_detail')
            if (not detail or verdict.get('thread_id')!=tid or verdict.get('status')!='supported'
                    or detail.get('target_priority') is not None):continue
            label=wait_evidence_text(dict(priority_detail=detail,observed_ns=verdict.get('observed_ns',0)))
            old='优先级 0，'+label.split('，',1)[1]
            section=section.replace(old,label)
        evidence=evidence[:start]+section+evidence[end:]
    return evidence


def project_saved_conclusions(page):
    """Apply existing placeholder cleanup to saved cards without changing chart ranks."""
    def clean(rows,evidence_only=False):
        if not any(_native_rejected_supplementary(row) or row.get('root_cause_id')=='unknown' or is_unresolved_placeholder(row.get('root_cause'))
                   for row in rows):return rows
        cleaned=finalize_conclusions(rows,preserve_ranks=True,evidence_only=evidence_only)[0]
        return cleaned if len(cleaned)<len(rows) else rows
    result=dict(page)
    for side in ('target','baseline'):
        frame=page.get(side)
        if not isinstance(frame,dict):continue
        rows=frame.get('analysis_results') or []
        cleaned=clean(rows,bool(frame.get('frame_attribution') or (frame.get('frame_information') or {}).get('frame_attribution')))
        repairs={row['evidence']:saved_priority_evidence(row) for row in cleaned
                 if isinstance(row.get('evidence'),str) and '优先级 0，Runnable' in row['evidence']}
        if repairs:
            def restore(row):
                text=row.get('evidence')
                return dict(row,evidence=repairs[text]) if isinstance(text,str) and text in repairs else row
            cleaned=[restore(row) for row in cleaned]
            if frame.get('problem_causes'):
                frame=dict(frame,problem_causes=[restore(row) for row in frame['problem_causes']])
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
        result['difference_results']=clean(admitted_differences(page))
        if not result['difference_results']:result['conclusion_mode']='target'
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


def _operation_summary_examples(operation, targets):
    from .operation_summary import _quantities

    evidence=operation.get('operation_evidence') or {}
    summary=evidence.get('operation_summary') or {}
    items=summary.get('items') or []
    statistics=(operation.get('operation_statistics') or {}).get('retained_statistics') or ()
    if not items or not statistics or not targets:return operation

    enriched=[]
    for item in items:
        selection=item.get('preanalysis_root')
        quantities=_quantities(item['text'])
        matches=[]
        for group in statistics if item.get('claim')=='mechanism' else ():
            category=group.get('root_cause_id')
            if category not in ('sleep_dependency','io_blocking','cpu_supply'):continue
            name=group['title']
            if selection and selection!={'category':category,'name':name}:continue
            values=group['statistics']
            if not selection and (not values.get('target_ns') or
                    not _quantities(f'{values["target_frames"]} 帧，{_ms(values["target_ns"])}')<=quantities):continue
            samples=[(frame,cause,context) for frame,causes,context in targets if frame.get('vsync_id') is not None
                     for cause in causes if cause.get('root_cause_id')==category and cause.get('root_cause')==name
                     and cause.get('status')=='supported' and cause.get('impact_duration_ns')]
            # Older summaries only saved reference IDs. Require the saved
            # examples to account for the exact count and total in the finding.
            if samples and (selection or (len(samples)==values['target_frames'] and
                    sum(cause['impact_duration_ns'] for _,cause,_ in samples)==values['target_ns'])):
                matches.append((category,samples,values))
        if len(matches)==1:
            category,samples,values=matches[0]
            samples.sort(key=lambda sample:-sample[1]['impact_duration_ns'])
            item=dict(item,**_summary_sample_evidence(category,samples,values))
        enriched.append(item)
    if enriched==items:return operation
    return dict(operation,operation_evidence=dict(evidence,operation_summary=dict(summary,items=enriched)))


def _sample_scene(frame,tags,stages):
    from .operation_behavior_report import stage_interval_label
    from html import unescape
    import re

    if any(tag.get('id')=='first_frame' and tag.get('evidence')=='activity_resume_first_frame' for tag in tags):
        return 'Activity 恢复后的首帧'
    for stage in stages:
        window=stage['windows'].get(frame['source_id'])
        if not window or not window[0]<=frame['start_ns']<frame['end_ns']<=window[1]:continue
        if ((stage.get('start') or {}).get('target') or {}).get('kind')=='focus_change':
            return '窗口焦点变化回调后'
        if ((stage.get('end') or {}).get('target') or {}).get('kind')=='focus_change':
            return '窗口焦点变化回调前'
        if label:=stage_interval_label(stage,compact=True):
            return unescape(re.sub(r'<[^>]*>','',label))
    return ''


def running_frequency_halves(frame, intervals):
    """CPU and frequency residence in each half of the exact frame, in ns."""
    from collections import defaultdict
    start,end=frame['start_ns'],frame['end_ns']
    middle=(start+end)//2
    observed=defaultdict(lambda:[0,0])
    for interval in intervals:
        cpu,frequency=interval.get('cpu'),interval.get('frequency')
        if type(cpu) is not int or cpu<0 or type(frequency) is not int or frequency<=0:continue
        left,right=max(start,interval['start_ns']),min(end,interval['end_ns'])
        if right<=left:continue
        observed[cpu,frequency][0]+=max(0,min(right,middle)-left)
        observed[cpu,frequency][1]+=max(0,right-max(left,middle))
    return [[cpu,khz,early,late] for (cpu,khz),(early,late) in observed.items()]


def _running_clocks(frame,participants,thread_ids):
    from collections import defaultdict

    roles={'main':'主线程','application':'应用线程','render':'渲染线程',
           'rs_main':'RS 主线程','rs_render':'RS 渲染线程','composition':'合成线程'}
    clocks=defaultdict(lambda:[0,0]);main={}
    for participant in participants:
        tid=participant['thread_id']
        if tid not in thread_ids:continue
        supply=participant.get('frequency_supply') or {}
        halves=supply.get('running_halves_ns')
        if halves is None:
            halves=running_frequency_halves(frame,supply.get('intervals') or ())
        observed={(cpu,khz):[early,late] for cpu,khz,early,late in halves}
        if not observed:continue
        role=roles.get(participant.get('thread_role'),f'TID {tid}')
        for (cpu,frequency),(early,late) in sorted(observed.items()):
            duration=clocks[role,cpu,frequency]
            duration[0]+=early
            duration[1]+=late
        if tid==frame.get('thread_id'):main=observed
    return clocks,main


def _summary_sample_evidence(category,samples,values):
    rows=[]
    if category=='sleep_dependency':
        columns=['目标 VSync','场景','等待线程优先级','阻塞线程优先级','影响时长']
        details=[]
        for frame,cause,context in samples:
            sleep=cause.get('sleep_detail') or {}
            relation=(sleep.get('root_cause') or {}).get('priority_relation') or {}
            if relation.get('applied') and relation.get('blocker_lower_priority') and relation.get('same_semantics'):
                vsync,scene=frame['vsync_id'],context['scene']
                waiting,blocker=f'{relation["waiting_priority"]:g}',f'{relation["blocker_priority"]:g}'
                rows.append([vsync,scene,waiting,blocker,_ms(cause['impact_duration_ns'])])
                point=f'{scene}（VSync {vsync}）' if scene else f'VSync {vsync}'
                name=sleep.get('blocker_thread_name') or '阻塞线程'
                details.append(f'这次反转发生在 {point}，当时 {name} 的优先级（{blocker}）低于等它的线程（{waiting}）。')
        detail=''.join(details[:2])
    elif category=='io_blocking':
        columns=['目标 VSync','场景','I/O 阻塞影响时长']
        rows=[[frame['vsync_id'],context['scene'],_ms(cause['impact_duration_ns'])] for frame,cause,context in samples]
        observations='、'.join(f'VSync {vsync}（{scene+"，" if scene else ""}{impact}）' for vsync,scene,impact in rows[:2])
        detail=f'目标侧的帧内 I/O 阻塞出现在 {observations}。'
    else:
        paired=any(context.get('baseline') for _,_,context in samples)
        columns=(['目标 / 基线 VSync'] if paired else ['目标 VSync'])+['范围','线程','CPU','MHz']
        columns+=['目标（ms）','基线（ms）'] if paired else ['运行时长（ms）']
        supporting_rows=[]
        significant=None
        for frame,cause,context in samples:
            supply=cause.get('supply_counterfactual') or {}
            tids=supply.get('participant_thread_ids') or [cause.get('thread_id')]
            clocks,target_main=_running_clocks(frame,context['participants'],tids)
            vsync=frame['vsync_id']
            baseline=context.get('baseline') or {}
            baseline_clock,baseline_main={},{}
            base_frame=baseline.get('frame')
            if base_frame:
                participants=baseline['participants']
                roles={p.get('thread_role') for p in context['participants'] if p['thread_id'] in tids}
                base_tids=[p['thread_id'] for p in participants if p.get('thread_role') in roles]
                baseline_clock,baseline_main=_running_clocks(base_frame,participants,base_tids)
            baseline_id=baseline.get('vsync_id','—')
            label=(f'{vsync} / {baseline_id}'+('（参考）' if baseline.get('reference_only') else '')) if paired else vsync
            if not (keys:=sorted(clocks.keys()|baseline_clock.keys())):
                continue
            focus=None
            for cpu,frequency in sorted(target_main.keys() & baseline_main.keys()):
                low=(cpu,frequency)
                key=('主线程',cpu,frequency)
                if key not in clocks or key not in baseline_clock:
                    continue
                target,control=target_main[low],baseline_main[low]
                higher=[high for high in baseline_main if high[0]==cpu and high[1]>frequency]
                # Localize a low-frequency difference only when the baseline also
                # spent more time at higher frequencies on the same core there.
                halves=[half for half in (0,1) if control[half]>0 and target[half]>control[half] and
                    sum(baseline_main[high][half]-target_main.get(high,(0,0))[half] for high in higher)>0]
                if halves:
                    difference=sum(target[half]-control[half] for half in halves)
                    if focus is None or difference>focus[0]:
                        focus=(difference,key,halves)
            if focus:
                difference,key,halves=focus
            else:
                key=max(keys,key=lambda item:(item[0]=='主线程',item in clocks and item in baseline_clock,
                    abs(sum(clocks.get(item,()))-sum(baseline_clock.get(item,())))))
                halves=(0,1)
            role,cpu,frequency=key
            scope=('帧前半段','帧后半段')[halves[0]] if len(halves)==1 else '整帧'
            target_ns=sum(clocks[key][half] for half in halves) if key in clocks else None
            baseline_ns=sum(baseline_clock[key][half] for half in halves) if key in baseline_clock else None
            run=[f'{ns/1e6:.3f}' if ns is not None else '—' for ns in (target_ns,baseline_ns)]
            row=[label,scope,role,cpu,f'{frequency/1000:g}',*(run if paired else run[:1])]
            (supporting_rows if focus else rows).append(row)
            if focus and (significant is None or difference>significant[0]):
                significant=(difference,vsync,baseline_id,baseline.get('reference_only'),scope,cpu,frequency,target_ns,baseline_ns)
        scenes={context['scene'] for _,_,context in samples}
        scene=next(iter(scenes)) if len(scenes)==1 else ''
        result={}
        if values.get('target_ns') is not None:
            in_frame=all((cause.get('supply_counterfactual') or {}).get('impact_basis')=='cumulative_cpu_work'
                         for _,cause,_ in samples)
            text=(f'{scene+"，" if scene else ""}目标侧 {values["target_frames"]} 帧出现'
                  f'{"帧内 " if in_frame else ""}CPU 供给不足，'
                  f'影响时长合计估算为 {_ms(values["target_ns"])}。')
            baseline=values.get('baseline_comparison') or {}
            if baseline.get('target_ns') is not None:
                text=text[:-1]+f'，基线侧 {baseline["target_frames"]} 帧合计估算为 {_ms(baseline["target_ns"])}。'
            if significant:
                _,vsync,baseline_id,reference,scope,cpu,frequency,target_ns,baseline_ns=significant
                text+=(f'VSync {vsync} 的{scope}，主线程在 CPU{cpu} 的 {frequency/1000:g} MHz 运行了 {_ms(target_ns)}，'
                       f'{"参考" if reference else ""}基线 {baseline_id} 同段为 {_ms(baseline_ns)}。')
            result['text']=text
        rows=supporting_rows or rows
        if rows:
            result['evidence_table']={'columns':columns,'rows':rows}
            if any('—' in row for row in rows):result['evidence_table']['unit_note']='— 表示未观测到'
        return result
    if len(rows)>2:
        return {'evidence_table':{'columns':columns,'rows':rows}}
    return {'evidence_detail':detail} if detail else {}


def _summary_baseline(record,candidates,saved):
    from .summary_frame_review import candidate_frame_key

    selected=(record.get('codrax_frame_selection') or {}).get('baseline')
    workbench = (record.get('investigation_json') or {}).get('workbench_frame')
    if workbench:
        selection = workbench['selection']
        baseline = selection.get('baseline') or {}
        if not baseline.get('verified'):
            return {}
        anchor = baseline['frame']
        selected = dict(source_id=baseline['source_id'], vsync_id=anchor['frame_id'],
            thread_id=anchor['tid'], start_ns=anchor['start_ns'], end_ns=anchor['end_ns'])
    original=record.get('baseline_frames') or ()
    if selected:
        ref=selected
        key=candidate_frame_key(dict(ref,frame_id=ref['vsync_id']))
        analysis=((candidates.get(key) or {}).get('baseline') or {}).get('frame_analysis') or {}
        scope=(analysis.get('start_ns'),analysis.get('end_ns'))
        participants=analysis.get('participants') or []
    elif len(original)==1:
        ref=original[0]
        scope=(ref['start_ns'],ref['end_ns'])
        participants=(saved.get(_identity(ref)) or ([],[],[]))[2]
    else:
        return {}
    reference_only = (selection['selection_grade'] != 'matched' if workbench else
        bool(selected and (record.get('codrax_frame_selection') or {}).get('status')=='reference_only') or
        (record.get('matching_review') or {}).get('decision')=='reference_only')
    # Earlier saved operation references carry time bounds without a VSync.
    context=dict(reference_only=reference_only)
    if ref.get('vsync_id') is not None:context['vsync_id']=ref['vsync_id']
    if participants and all(value is not None for value in scope):
        context.update(frame=dict(ref,start_ns=scope[0],end_ns=scope[1]),participants=participants)
    return context


class PreanalysisDetails:
    """Collect only frame identities already referenced by operation answers."""
    def __init__(self,overview):
        self.requested=set();self.saved={}
        self.priority_labels={}
        for operation in (overview.get('operation_comparison') or {}).get('rows') or []:
            for frame in (operation.get('agent_analysis') or {}).get('frame_comparisons') or []:
                for item in [frame['target_frame']]+(frame.get('baseline_frames') or []):
                    identity=_identity(item)
                    if all(value is not None for value in identity):self.requested.add(identity)

    def add(self,row):
        card=row.get('frame_card') or {}
        target=card.get('target') or {}
        baseline=card.get('baseline') or {}
        for frame,entry in ((row,target),(dict(baseline,side='baseline'),baseline)):
            # Operation summaries quote whole evidence strings without their worker records.
            for cause in entry.get('analysis_results') or ():
                old=cause.get('evidence') or ''
                if '优先级 0，Runnable' in old:
                    self.priority_labels.setdefault(old,set()).add(saved_priority_evidence(cause))
            key=_identity(frame)
            if key in self.requested and entry:
                self.saved.setdefault(key,(entry.get('analysis_results') or [],entry.get('special_frame_tags') or [],
                                           (entry.get('frame_analysis') or {}).get('participants') or []))

    def restore_priority_labels(self,value):
        repairs={old:next(iter(labels)) for old,labels in self.priority_labels.items()
                 if len(labels)==1 and old not in labels}
        if repairs:
            def restore(value):
                if isinstance(value,dict):return {k:restore(v) for k,v in value.items()}
                if isinstance(value,list):return [restore(v) for v in value]
                if isinstance(value,str) and '优先级 0，Runnable' in value:
                    for old,new in repairs.items():value=value.replace(old,new)
                return value
            return restore(value)
        return value

    def project(self,overview,candidates=None):
        overview=self.restore_priority_labels(overview)
        comparison=overview.get('operation_comparison') or {};operations=[]
        for operation in comparison.get('rows') or []:
            analysis=operation.get('agent_analysis') or {};html=analysis.get('html') or '';blocks=[];seen=set()
            targets=[]
            flow=(operation.get('operation_evidence') or {}).get('execution_flow') or {}
            stages=[stage for execution in flow.get('executions') or () for stage in execution.get('stages') or ()]
            for frame in analysis.get('frame_comparisons') or []:
                for item in [frame['target_frame']]+(frame.get('baseline_frames') or []):
                    key=_identity(item)
                    if key in seen:continue
                    seen.add(key)
                    causes,tags,participants=self.saved.get(key,([],[],[]))
                    if causes and item.get('side')=='target':
                        targets.append((item,causes,dict(scene=_sample_scene(item,tags,stages),participants=participants,
                            baseline=_summary_baseline(frame,candidates or {},self.saved))))
                    body=_details(causes)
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
            operations.append(_operation_summary_examples(operation,targets))
        return dict(overview,operation_comparison=dict(comparison,rows=operations))
