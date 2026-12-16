"""Execution screening and report projection. Native profiles are observations only."""


def _key(row):
    return row['app_name'],row['test_scene_name'],row['atom_scene_operation']


def attach_screen(comparison,reviews,records=()):
    if not reviews:return
    from .operation_count_projection import operation_key
    targets={}
    for record in records:
        if record.get('side')=='target' and record.get('metric_kind')=='jank':
            targets.setdefault((record.get('source_id'),operation_key(record)),[]).append(record)
    index={_key(row):row for row in comparison['rows']}
    for item in reviews:
        t=item['target']
        item['frame_refs']=[r['observation_id'] for r in targets.get((t['source_id'],_key(t)),())
                            if t['start_ns']<=r['start_ns']<r['end_ns']<=t['end_ns']]
        for key in dict.fromkeys(_key(item[s]) for s in ('target','baseline')):
            if key not in index:
                if not comparison.get('count_comparison_available'):
                    comparison.setdefault('unassigned_execution_alerts',[]).append(item)
                    continue
                row=dict(app_name=key[0],test_scene_name=key[1],atom_scene_operation=key[2],
                         target_count=0,baseline_count=0,frame_count_delta=0)
                comparison['rows'].append(row)
                index[key]=row
            index[key].setdefault('execution_alerts',[]).append(item)


def review_labels(row):
    labels={'suspected_wrong_app':'疑似跑错应用，排除本次双帧归因',
            'different_startup':'启动类型不同，仅对比已对齐阶段',
            'insufficient_evidence':'执行证据不足，仅对比已对齐阶段',
            'behavior_difference':'操作行为不同，仅对比已对齐阶段',
            'aligned_behavior':'已观察到共同操作行为，保留版本差异'}
    signals={'application':'应用','duration':'操作时长','frames':'帧量','length':'帧长',
             'interval':'帧间隔','behavior':'帧内行为','startup':'框架启动类型'}
    executions=((row.get('operation_evidence') or {}).get('execution_flow') or {}).get('executions',())
    results=[]
    for alert in row['execution_alerts']:
        t,b=alert['target'],alert['baseline']
        review=next((item['execution_review'] for item in executions if 'execution_review' in item
                     and str(item['execution_id'])==t['execution_id']
                     and tuple(item.get('operation_windows',{}).get(t['source_id'],()))==(t['start_ns'],t['end_ns'])),{})
        status=labels.get(review.get('validity'),'启动类型不同，执行待核实' if 'startup' in alert['signals']
                          else '执行待核实，不能仅凭差异判断测试失败')
        reason='、'.join(signals[k] for k in alert['signals'])
        def detail(p):
            stats=p['whole']
            launch=p.get('framework_startup') or {}
            name=launch.get('application') or p['observed_application']
            parts=[name or '主线程应用未知']
            if launch:parts.append(f"{launch['label']}（Trace 第 {launch['source_line']} 行）")
            if 'duration' in alert['signals']:parts.append(f"窗口 {p['duration_ns']/1e9:.2f} 秒")
            for label,sample in [('全段',stats),('首帧起 5 秒',p.get('first_5s'))]:
                if not sample or sample['frames']<2:continue
                parts.append(f"{label} {sample['frames']} 帧，帧长 P50/P95 "
                             f"{sample['length_p50_ns']/1e6:.2f}/{sample['length_p95_ns']/1e6:.2f} ms，"
                             f"间隔 P95 {sample['interval_p95_ns']/1e6:.2f} ms")
                if 'behavior' in alert['signals'] and sample.get('marker_frames'):
                    field='whole' if label=='全段' else 'first_5s'
                    labels=sorted(set((t.get(field) or {}).get('markers_per_mille',{})) |
                                  set((b.get(field) or {}).get('markers_per_mille',{})))
                    if labels:
                        parts.append('帧内覆盖 '+'、'.join(
                            f"{k} {sample['markers_per_mille'].get(k,0)/10:g}%" for k in labels))
            if p['side']=='target' and 'matched' in p:
                parts.append(f"匹配 {p['matched']}、参考 {p['reference_only']}、未匹配 {p['unmatched']}")
            return '，'.join(parts)
        window='（录制范围，无法确认前置步骤）' if any(p.get('window_basis')=='capture_envelope' for p in (t,b)) else ''
        results.append(dict(status=status,refs=alert.get('frame_refs',[]),
            detail=f"执行 {t['execution_id']} · {t['platform']}{window} · {reason}有差异。目标 {detail(t)}。基线 {detail(b)}。"))
    return results


def bind_reviews(plan,decisions):
    """Keep an alert local to its execution, capture and occurrence."""
    for item in decisions:
        bounds=item.get('operation_windows',{})
        alerts=[a for a in plan.operation.get('execution_alerts',())
                if a['target']['execution_id']==str(item['execution_id']) and all(
                    tuple(bounds.get(p['source_id'],()))==(p['start_ns'],p['end_ns'])
                    for p in (a['target'],a['baseline']))]
        if not alerts and not item.get('application_mismatch'):
            continue
        behavior=item.get('behavior') or {}
        if item.get('application_mismatch'):
            validity,scope='suspected_wrong_app','excluded'
        elif any('startup' in a['signals'] for a in alerts):
            validity,scope='different_startup','stages_only'
        elif not behavior or not item.get('event_scope_complete'):
            validity,scope='insufficient_evidence','stages_only'
        elif behavior.get('application_difference') or behavior.get('order_difference') or behavior.get('event_differences'):
            validity,scope='behavior_difference','stages_only'
        elif item.get('stages') or item.get('windows'):
            validity,scope='aligned_behavior','observed'
        else:
            validity,scope='insufficient_evidence','stages_only'
        if scope!='observed':
            item.pop('reference_windows',None)
        item['execution_review']=dict(validity=validity,scope=scope)


def restrict_pairs(plan,flow):
    """Filter derived evidence only. The original frame records stay intact."""
    restricted={}
    for item in flow['executions']:
        review=item.get('execution_review')
        if not review or review['scope']=='observed':
            continue
        def inside(ref,stage):
            frame=plan.rows.get(ref)
            if not frame:return False
            span=stage['windows'].get(frame['source_id'])
            return span and span[0]<=frame['start_ns']<frame['end_ns']<=span[1]
        for identity in item.get('frame_refs',{}).get('target',()):
            candidate=plan.candidates.get(identity)
            admitted=any(inside(identity,s) and inside(candidate,s) for s in item.get('stages',()))
            restricted[identity]=[candidate] if admitted else []
    if restricted:
        flow['restricted_pairs']=restricted


EXECUTION_REVIEW = """本行汇总尚未绑定到操作的帧。未绑定只限制操作归属，继续分析有证据的帧内问题。
请同时审查 case_execution_coverage。先按侧、组比较同一用例各轮 executions 的记录步数、缺失序号和重复性，
再核对 unbound_frames 对应的执行、未绑定原因和现有 Trace 证据。区分个别轮次疑似中断、脚本差异、
操作记录或采集缺失、时钟和窗口问题。序号参照是同用例已见序号并集，目录齐全不证明实际跑完。
unknown 表示部分操作没有序号，此时 index_count 仅计已编号步骤。未绑定帧已计入本行帧数，不另加。
有异常线索时在返回 JSON 中另加 execution_assessment 字符串，用 100 字以内的中文说明哪侧哪轮、同侧其他轮次、
实际记录到的步数和缺失区间、对测试结论的影响及仍无法区分的原因。ID 未提供时不猜测。
只讨论本用例的执行可靠性，不在该段评价性能或版本变化，不输出内部字段名。不能仅凭缺口断言测试失败或
把帧分配给缺失步骤。没有异常依据时该字段留空。
执行核对独立于性能问题的筛选，即使 items 为空也要回答。不要在 overview 和 items 重复这段文字。
只有执行方面的发现时，仅返回含 execution_assessment 和空 items 数组的 JSON，省略性能提纲和总述。"""


def case_execution_fact(row, coverage):
    """Give the writer the peer runs, including those with no unbound frames."""
    unbound = row.get('unbound_executions')
    if not unbound:
        return None

    def observation(item):
        fields = {k:item[k] for k in ('side','selection_id','capture_label','index_status',
                  'reference_count','missing_ranges','frame_count','reason','index_count') if k in item}
        fields['execution_id'] = item.get('display_execution_id',
                                          item.get('execution_id',item.get('test_case_execution_id')))
        return fields

    runs = []
    for item in (coverage or {}).get('operation_index_coverage', ()):
        if item['test_case_name'] != row['test_scene_name']:
            continue
        runs.append(dict(observation(item), index_count=len(item['operation_indices'])))
    return dict(kind='case_execution_coverage', case=row['test_scene_name'], executions=runs,
                unbound_frames=[observation(item) for item in unbound])


def review_facts(row):
    """Compact evidence for the existing operation investigator, bounded per operation."""
    if not row.get('execution_alerts'):
        return []
    examples=[]
    for alert in row['execution_alerts'][:3]:
        example=dict(signals=alert['signals'],execution_id=alert['target']['execution_id'],
                     operation_index=alert['target']['operation_index'])
        for side in ('target','baseline'):
            profile=alert[side]
            example[side]={k:profile[k] for k in ('platform','duration_ns','whole','first_5s',
                'matched','reference_only','unmatched','window_basis','framework_startup') if k in profile}
        examples.append(example)
    flow=(row.get('operation_evidence') or {}).get('execution_flow') or {}
    result=dict(kind='execution_validity',step=1,case=row['test_scene_name'],
                action=row['atom_scene_operation'],
                alert_count=len(row['execution_alerts']),examples=examples,
                reviews=[dict(i['execution_review'],execution_id=i['execution_id'])
                         for i in flow.get('executions',()) if 'execution_review' in i][:8])
    return [result]
