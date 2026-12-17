"""Review scoped observations and published citations without editing specialist prose."""
from .finding_evidence import evidence_id, operation_counts, resolve_source

CRITERIA = {
    'count':'核实同次操作丢帧差值',
    'measurement':'核实所问指标的双侧量值和共同阶段覆盖',
    'performance':'分别核对同次操作丢帧、阶段耗时、反向样本和改动触发证据',
    'mechanism':'核实同一对象的触发条件、实际执行和反例',
    'ownership':'核实线程到所属进程和应用的映射',
    'experience':'核实同场景用户可感知延迟的直接证据',
    'local':'核对各共同阶段和局部反例',
    'unspecified':'明确判断指标及对照范围',
}
GAPS = {
    'missing_operation':'未定位到操作',
    'deferred':'调查名额不足',
    'no_comparison':'缺少同执行对照',
    'coverage':'共同阶段量测不完整',
    'marker':'缺少同范围点位对照',
    'trigger':'缺少改动与实际执行的直接关联',
    'ownership':'缺少线程和进程归属证据',
    'experience':'缺少直接体验量测',
    'unspecified':'需明确判断指标',
    'local':'缺少完整局部对照',
    'investigation':'深入调查未完成',
    'revision':'引用与当前操作修订不一致',
}
NEXT = {
    'missing_operation':'明确对应的应用、用例与操作',
    'deferred':'在原任务范围内指定优先补查的操作',
    'no_comparison':'补齐同执行和同操作的独立基线',
    'coverage':'核对双侧阶段边界、采集范围和线程事件',
    'marker':'补齐两侧相同点位及其所属线程的记录',
    'trigger':'核对同一对象的触发、执行和后续关键路径',
    'ownership':'核对事件所在进程和线程的映射',
    'experience':'补充同场景端到端延迟或体验量测',
    'unspecified':'明确要验证的指标与判定条件',
    'local':'检查未覆盖的阶段和局部帧对',
    'investigation':'从已保存的调查进度继续',
    'revision':'按当前操作修订重新核对版本引用',
}


def observations(row, question):
    """Only project native measurement deltas. A direction never establishes causation."""
    evidence=row.get('operation_evidence') or {}
    goal=question['goal']
    metric=question['metric']
    counts=operation_counts(row)
    delta=counts['comparable_delta']
    checks={}
    gaps=[]
    if metric=='jank' or goal=='performance':
        checks['jank']=dict(delta=delta,direction='unknown' if delta is None else
                            'down' if delta<0 else 'up' if delta>0 else 'flat')
        if delta is None:
            gaps.append('no_comparison')
    metrics=set(question.get('probes',()))
    if metric.endswith('_ns'):
        metrics.add(metric)
    if goal in ('performance','local'):
        metrics.add('running_ns')
    facts=evidence.get('focus_measurements',())
    stages=(evidence.get('focus_coverage') or {}).get('comparable_stages',0)
    for name in sorted(metrics):
        values=[(i,f['difference_ns']) for i,f in enumerate(facts) if f.get('metric')==name]
        up=next((i for i,v in values if v>0),None)
        down=next((i for i,v in values if v<0),None)
        direction=('unknown' if not values else 'mixed' if up is not None and down is not None else
                   'up' if up is not None else 'down' if down is not None else 'flat')
        checks[name]=dict(direction=direction,measured=len(values),comparable=stages,
                          increase_index=up,decrease_index=down)
        if not stages or len(values)!=stages:
            gaps.append('coverage')
    if metric=='marker' or question.get('markers'):
        # Scans are independent observations, even when both sides returned a count.
        checks['marker']=dict(indices=[i for i,f in enumerate(facts) if f.get('function') in question['markers']])
        gaps.append('marker')
    if goal in ('mechanism','performance'):
        gaps.append('trigger')
    elif goal in ('experience','ownership','unspecified'):
        gaps.append(goal)
    elif goal=='local' and not any(v.get('increase_index') is not None for v in checks.values()):
        gaps.append('local')
    if gaps and (row.get('agent_analysis') or {}).get('status')=='failed':
        gaps.append('investigation')
    return checks,list(dict.fromkeys(gaps))


def citation_audit(rows, version):
    """Join live operation and version citations by immutable fact identity and revision."""
    audit={}
    distributions={}
    for key,row in rows.items():
        evidence=row.get('operation_evidence') or {}
        distributions[key]={evidence_id(key,f) for f in evidence.get('focus_facts',())
                            if f.get('source')=='focus_distribution'}
        revision=evidence.get('operation_summary') or {}
        ir=revision.get('finding_ir') or {}
        record=dict(input_id=revision.get('input_id'),operation_refs={},version_refs={},conflicts=[])
        if ir and ir.get('input_id')!=record['input_id']:
            record['conflicts'].append('operation_revision')
        elif ir:
            for ref,binding in ir['bindings'].items():
                if binding['operation_id']!=key:
                    record['conflicts'].append('operation_scope')
                elif (binding.get('fact') or {}).get('source')=='focus_distribution' and (
                        evidence_id(key,binding['fact'])!=binding['evidence_id'] or binding['evidence_id'] not in distributions[key]):
                    record['conflicts'].append(ref)
                else:
                    record['operation_refs'][ref]=binding['evidence_id']
        audit[key]=record
    published=version.get('finding_ir') or {}
    for ref,source in published.get('bindings',{}).items():
        key=source['operation_id']
        if key not in rows:
            continue
        fact=resolve_source(rows[key],source)
        if fact is None or evidence_id(key,fact)!=source['evidence_id'] or (
                fact.get('source')=='focus_distribution' and source['evidence_id'] not in distributions[key]):
            audit[key]['conflicts'].append(ref)
        else:
            audit[key]['version_refs'][ref]=source['evidence_id']
    return audit


def delivery(result):
    """Project final goal receipts only. Empty companion platforms have no work to assess."""
    gaps = {}
    platforms = result.get('platform_reports') or {'default':result}
    receipts = {}
    for platform,report in platforms.items():
        overview = report.get('overview') or {}
        receipts[platform] = overview.get('analysis_focus') or overview.get('main_agent') or {}
    has_scope = any(r.get('selected') or r.get('status')=='planned' for r in receipts.values())
    for platform,receipt in receipts.items():
        if receipt.get('completion')=='in_progress':
            gaps[platform]='报告已发布，分析目标尚未完成最终复核。'
            continue
        if not receipt.get('final') or receipt.get('completion') not in ('open','unavailable'):
            continue
        if has_scope and receipt.get('status')=='no_operations' and not receipt.get('custom'):
            continue
        review = receipt.get('review') or {}
        missing = dict.fromkeys(reason for item in review.get('continuation',()) for reason in item.get('gaps',()))
        reasons = review.get('gap_summary','')
        if missing:
            reasons += '、'.join(missing)+'。'
        gaps[platform] = reasons or '部分分析目标缺少可核实的证据。'
    if gaps:
        return dict(status='open',platforms=gaps)


VERSION_GAPS = {
    'version_summary':'版本总结缺失',
    'version_preliminary':'版本总结仍为初稿，尚未完成最终复核',
    'version_fallback':'版本总结未完整生成',
    'version_warning':'版本证据校验存在告警',
    'version_coverage':'部分版本证据未纳入或未完成复核',
}


def version_gaps(version):
    """The latest synthesis receipt has priority over the retained readable draft."""
    coverage=version.get('version_input_coverage') or {}
    gaps=[]
    if (coverage.get('unresolved_findings') or coverage.get('omitted_facts')
            or coverage.get('included_operations',0)<coverage.get('available_operations',0)
            or coverage.get('included_operation_findings',0)<coverage.get('available_operation_findings',0)):
        gaps.append('version_coverage')
    editors={(version.get(field) or {}).get('status') for field in ('editor_receipt','investigation_editor_receipt')}
    if version.get('status')!='succeeded' or not version.get('html'):
        gaps.append('version_summary')
    elif ('deterministic_fallback' in editors or version.get('synthesis_status') in ('partial','unavailable','failed')
          or version.get('generation_mode')=='no_operation_investigations'):
        gaps.append('version_fallback')
    elif version.get('preliminary'):
        gaps.append('version_preliminary')
    elif 'published_with_warning' in editors:
        gaps.append('version_warning')
    return gaps


def _next_steps(pending, audit, version):
    """Keep causes separate and coalesce only work on the same effective revision."""
    actions={}
    for item in pending:
        key, gap = item['operation_id'], item['goal']
        if gap in VERSION_GAPS:
            action='version_review'
        elif gap.startswith('summary') or gap=='revision':
            action='operation_revision'
        elif gap in ('coverage','no_comparison','system_resources','no_operations','observed_frames'):
            action='check_inputs'
        elif gap in ('planning','post_review','initial_review'):
            action='review_plan'
        elif gap=='investigation':
            action='resume_investigation'
        else:
            action='verify_frame'
        identity=(audit['citations'][key]['input_id'] if key else
                  (version.get('finding_ir') or {}).get('input_id'))
        actions.setdefault((key,action,identity),[]).append(gap)
    return [dict(operation_id=key,action=action,input_id=identity,gaps=gaps)
            for (key,action,identity),gaps in actions.items()]


def review_defaults(receipt, rows, version):
    """Check the selected scope without assuming a particular code change or user experience."""
    from .analysis_focus import questions_for
    audit=receipt['review']
    checks=audit['operations']
    single=receipt['goal']=='single'
    deep=set(receipt.get('deep_operations',()))
    confirmed=0
    risks=[]
    guest_main=False
    notices={}
    for check in checks:
        key=check['operation_id']
        row=rows[key]
        evidence=row.get('operation_evidence') or {}
        revision=evidence.get('operation_summary') or {}
        links=audit['citations'][key]
        label=row['atom_scene_operation']
        if label=='未提供操作':
            label=row.get('test_scene_name') or label
        gaps=check['gaps']=[]
        # The published draft and the outcome of the latest attempt are independent.
        attempt=revision.get('last_attempt') or {}
        if attempt:
            check['summary_attempt']={k:attempt[k] for k in ('phase','status','reason_code','error_type') if k in attempt}
            check['summary_attempt']['published_phase']=revision.get('phase')
            if repair:=attempt.get('copy_repair'):
                check['summary_attempt']['copy_repair']={k:repair[k] for k in ('status','fields') if k in repair}
        if attempt.get('status') in ('unavailable','failed'):
            revised=attempt.get('phase')=='revised'
            gaps.append('summary_revision_failed' if revised else 'summary_failed')
            message='小结修订未完成' if revised else '小结生成未完成'
            if check['summary_available']:
                message+='，当前保留首稿' if revision.get('phase')=='first' else '，当前保留已有内容'
            notices.setdefault(message,[]).append(label)
        elif not check['summary_available']:
            gaps.append('summary')
        if revision.get('validation_warning'):
            gaps.append('summary_warning')
            notices.setdefault('小结仍有证据校验告警',[]).append(label)
        if links['conflicts']:
            gaps.append('revision')
        if receipt.get('policy') in ('version-goal/12','version-goal/13','version-goal/14') and not links['conflicts']:
            from .attribution_review import audit_depth
            entries=audit_depth(revision,links)
            published=audit_depth(version,links,row=row)
            if entries:
                check['attribution']=entries
            if published:
                check['version_attribution']=published
            if any(e['level'] in (1,2) for e in entries+published):
                gaps.append('mechanism_unresolved')
            if profile:=evidence.get('supply_breakdown'):
                check['supply_breakdown']=profile
        if evidence.get('frame_followup'):
            from .frame_followup import review_results
            check['frame_followup']=review_results(row,key)
            followup=check['frame_followup']['questions']
            decisions=check.get('frame_decisions') or {}
            answered=set(decisions.get('paired_measurements',())) & set(decisions.get('confirmed_examples',()))
            if any(q['observation_id'] not in answered for q in followup):
                gaps.append('frame_followup')
        decisions=check.get('frame_decisions') or {}
        if decisions.get('unanswered') or decisions.get('pending_checks') or decisions.get('unavailable'):
            gaps.append('mechanism_unresolved')
        if check['investigation'] in ('failed','partial','unavailable') or (
                key in deep and check['investigation'] not in ('succeeded','not_required')):
            gaps.append('investigation')
            notices.setdefault('调查尚未完成',[]).append(label)
        if single:
            if check['goals']['observed_frames']['status']!='answered':
                gaps.append('observed_frames')
            # Only the bound observation is usable when the prose has a writing warning.
            ir=revision.get('finding_ir') or {}
            if not links['conflicts']:
                for ref,identity in links['operation_refs'].items():
                    fact=ir['bindings'][ref].get('fact') or {}
                    if (fact.get('kind')=='root' and fact.get('scope')=='single_side'
                            and fact.get('side')=='target' and fact.get('frame_cause_confirmed')
                            and fact.get('receipt_id') and fact.get('frames') and fact.get('measurement')
                            and evidence_id(key,fact)==identity):
                        check['confirmed_example']=dict(input_id=links['input_id'],ref=ref,evidence_id=identity,
                            **{k:fact[k] for k in ('receipt_id','frames','point','measurement','caliber') if k in fact})
                        for goal in ('measurement','frame_cause'):
                            if check['goals'][goal]['status']=='insufficient':
                                check['goals'][goal]=dict(status='partial',scope='single_side',
                                    input_id=links['input_id'],evidence_id=identity,side='target',frames=fact['frames'])
                        confirmed+=1
                        break
            if 'confirmed_example' not in check:
                gaps.append('bottleneck')
            continue
        stages,missing=observations(row,questions_for(receipt,key)[0])
        gaps.extend(missing)
        coverage=evidence.get('focus_coverage') or {}
        guest_main |= coverage.get('main_thread_layer')=='guest'
        if 'coverage' in missing:
            flow=evidence.get('execution_flow') or {}
            reasons={reason for execution in flow.get('executions',())
                     for side in execution.get('coverage_gaps',{}).values() for reason in side.values()}
            if not coverage.get('comparable_stages'):
                if 'operation_window_unavailable' in reasons:
                    check['coverage_reason']={
                        'not_installed':'未安装操作序列解析工具 scope_catalog.py，无法从 StepInfo 获取操作窗口',
                        'failed':'StepInfo 解析失败，无法获取操作窗口',
                    }.get(flow.get('scope_catalog_status'),'缺少可核实的操作窗口')
                elif 'operation_trace_truncated' in reasons:
                    check['coverage_reason']='操作窗口超出 Trace 采集范围'
                else:
                    check['coverage_reason']='未找到共同阶段'
            elif coverage.get('gaps'):
                check['coverage_reason']={
                    'trace_loss_observed':'采集有事件丢失',
                    'guest_main_unverified':'双侧客体主线程归属未核实',
                    'main_scheduler_incomplete':'主线程调度记录未覆盖完整阶段',
                    'stage_window_exceeds_native_query_budget':'阶段超过查询预算',
                }.get(coverage['gaps'][0]['reason'],'阶段资源查询未完成')
                if 'operation_trace_truncated' in reasons:
                    check['coverage_reason']='操作窗口超出 Trace 采集范围，'+check['coverage_reason']
        delta=stages.pop('jank')['delta']
        check['stage_checks']=stages
        if check['goals']['measurement']['status']=='insufficient' and any(s['measured'] for s in stages.values()):
            check['goals']['measurement']=dict(status='partial',scope='comparable_stage',source='stage_checks')
        for metric,stage in stages.items():
            if stage['direction']=='mixed' or (delta is not None and delta<=0 and stage['direction']=='up'):
                fact=evidence['focus_measurements'][stage['increase_index']]
                risks.append(dict(operation_id=key,metric=metric,comparable_delta=delta,execution=fact['execution'],
                    stage_index=fact['stage_index'],difference=fact['difference'],
                    measured=stage['measured'],comparable=stage['comparable'],evidence_id=evidence_id(key,fact)))
    if single:
        text=f'其中 {confirmed} 项有已核实的代表帧原因和量测，结论仅适用于对应帧。'
    else:
        audit['counterexamples']=risks
        values=[c['comparable_delta'] for c in checks if c['comparable_delta'] is not None]
        text=(f'共同执行的丢帧数增加 {sum(d>0 for d in values)} 项，减少 {sum(d<0 for d in values)} 项，'
              f'持平 {values.count(0)} 项，缺少双侧计数 {len(checks)-len(values)} 项。')
        for item in risks[:2]:
            row=rows[item['operation_id']]
            name=' / '.join(dict.fromkeys((row['app_name'],row['test_scene_name'],row['atom_scene_operation'])))
            label='运行' if item['metric']=='running_ns' else '就绪等待'
            delta=item['comparable_delta']
            context=('丢帧数持平，但' if delta==0 else '丢帧数减少，但' if delta is not None and delta<0
                     else '各阶段变化方向不一，')
            text+=(f'{name}的{context}执行 {item["execution"]} 的阶段 {item["stage_index"]} '
                   f'主线程{label}时间变化为 {item["difference"]}，量测覆盖 {item["measured"]}/{item["comparable"]} 个共同阶段。')
        incomplete=sum('coverage' in c['gaps'] for c in checks)
        if incomplete:
            text+=f'{incomplete} 项阶段量测不完整。'
            reasons=list(dict.fromkeys(c['coverage_reason'] for c in checks if c.get('coverage_reason')))
            if reasons:
                text+='已知原因包括'+'、'.join(reasons)+'。'
        if guest_main:
            text+='卓易通的阶段对比仅覆盖客体主线程，宿主资源归属仍待核实。'
        if 0 in values and not risks:
            text+='丢帧数持平不能排除局部变慢。'
        text+='局部差值不能证明整体体验变化。'
    if checks and receipt.get('policy') in ('version-goal/9','version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
        from .resource_review import version_review
        audit['resource_summary'] = version_review(checks, rows)
        if receipt.get('policy') in ('version-goal/12','version-goal/13','version-goal/14') and not (version.get('finding_ir') or {}).get('supply_refs'):
            from .supply_breakdown import headline
            supplies=[c for c in checks if c.get('supply_breakdown')]
            if supplies:
                lead=max(supplies,key=lambda c:sum(c['supply_breakdown']['estimated_ns'].values()))
                row=rows[lead['operation_id']]
                label=' / '.join(dict.fromkeys(x for x in (row['app_name'],row['test_scene_name'],row['atom_scene_operation'])
                                               if x and x!='未提供操作'))
                note=headline(lead['supply_breakdown'])
                if note not in version.get('html','').partition('<!-- goal-review -->')[0]:
                    audit['resource_summary']=label+'，目标侧'+note+(audit['resource_summary'] or '')
    pending=[dict(operation_id=c['operation_id'],goal=g) for c in checks for g in c['gaps']]
    version_missing=version_gaps(version)
    if 'version_coverage' in version_missing:
        pending.append(dict(operation_id=None,goal='version_coverage'))
    if receipt['status']!='planned' or not checks:
        pending.append(dict(operation_id=None,goal='planning' if receipt['status']=='unavailable' else 'no_operations'))
    if receipt.get('review_error'):
        pending.append(dict(operation_id=None,goal='initial_review'))
    if (receipt.get('post_review') or {}).get('reason')=='review_failed':
        pending.append(dict(operation_id=None,goal='post_review'))
    for gap in version_missing:
        if gap=='version_coverage' or (gap=='version_preliminary' and not receipt['final']):
            continue
        pending.append(dict(operation_id=None,goal=gap))
        if gap=='version_fallback':
            text+='版本总结未完整生成，当前仅展示已有结果。'
        elif gap=='version_warning':
            text+='版本总结仍有证据校验告警。'
    if receipt['final']:
        for message,names in notices.items():
            label='、'.join(names[:3])+(f'等 {len(names)} 项操作' if len(names)>3 else '')
            text+=f'{label}的{message}。'
    if any(c.get('frame_followup') for c in checks):
        from .frame_followup import describe
        local=[q['fact'] for c in checks for q in
               (rows[c['operation_id']].get('operation_evidence') or {}).get('frame_followup',{}).get('questions',())
               if q.get('fact')]
        if local:
            text+=f'补查取得 {len(local)} 条目标侧局部量测，仅适用于对应帧。'+''.join(map(describe,local[:2]))
        skipped=sum(c.get('frame_followup',{}).get('not_sampled',0) for c in checks)
        if skipped:
            text+=f'另有 {skipped} 张同类目标帧未单独补查。'
    audit['observation']=text
    audit['open_goals']=pending
    if receipt['final']:
        audit['next_steps']=_next_steps(pending,audit,version)
    receipt['completion']='in_progress' if not receipt['final'] else 'open' if pending else 'answered'
    if receipt['completion']=='open':
        labels=dict(GAPS,**VERSION_GAPS,mechanism_unresolved='主要发现仍停留在耗时或状态定位',frame_followup='帧内主要增量的机制仍需核实',planning='规划未完成',no_operations='无可分析的操作',initial_review='首轮复核未完成',
                    post_review='补查复核未完成',summary='操作小结缺失',summary_warning='操作小结存在证据校验告警',
                    summary_failed='操作小结生成失败',summary_revision_failed='操作小结修订失败',
                    observed_frames='目标帧量测不足',bottleneck='代表帧瓶颈未核实',system_resources='系统资源证据不足')
        reasons=[c['coverage_reason'] for c in checks if c.get('coverage_reason')]
        goals=dict.fromkeys(g['goal'] for g in pending)
        if reasons:
            goals.pop('coverage',None)
        if 'system_resources' in goals:
            limits=[limit for c in checks for limit in c['goals']['system_resources']['limits']]
            if limits:
                reasons.extend(limits)
                del goals['system_resources']
        reasons.extend(labels[g] for g in goals)
        audit['gap_summary']='。'.join(dict.fromkeys(reasons))+'。'


def assess(overview, focus, rows):
    """A completed run and a resolved question are independent states."""
    version=overview.get('agent_version_summary') or {}
    selected={k:rows[k] for k in dict.fromkeys(k for q in focus['questions'] for k in q['operations'])}
    audit=citation_audit(selected,version)
    review=dict(version_input_id=(version.get('finding_ir') or {}).get('input_id'),
                operations=audit,open_questions=[],omissions=[],conflicts=[],continuation=[])
    notices=[]
    for question,answer in zip(focus['questions'],focus['answers']):
        goal=question['goal']
        answer['criterion']=CRITERIA[goal]
        gaps=[] if answer['operations'] else ['missing_operation']
        for item in answer['operations']:
            key=item['operation_id']
            row=rows[key]
            checks,missing=observations(row,question)
            record=audit[key]
            item.update(checks=checks,gaps=missing)
            directions={v.get('direction') for v in checks.values()}
            item['counterevidence']='mixed' in directions or {'up','down'}<=directions or (
                goal=='performance' and 'up' in directions)
            if item['status']=='deferred':
                missing.insert(0,'deferred')
            elif not missing and checks:
                item['status']='answered'
            elif directions & {'down','up','mixed','flat'}:
                item['status']='partial'
            facts=(row.get('operation_evidence') or {}).get('focus_facts',())
            relevant={evidence_id(key,f) for f in facts if f.get('metric') in checks or
                      (f.get('metric')=='丢帧' and 'jank' in checks)}
            # A cited frame pair answers part of a timing question. It cannot
            # close a missing stage or establish that the proposed change ran.
            timing={'runnable_ns':'main.runnable','running_ns':'main.running'}.get(question['metric'])
            if timing and goal=='measurement' and not record['conflicts']:
                revision=(row.get('operation_evidence') or {}).get('operation_summary') or {}
                for ref,binding in (revision.get('finding_ir') or {}).get('bindings',{}).items():
                    fact=binding.get('fact') or {}
                    if (fact.get('source')=='workbench_frame' and fact.get('scope')=='paired_frame'
                            and fact.get('metric')==timing and fact.get('selection_grade')=='matched'):
                        relevant.add(record['operation_refs'][ref])
                        if item['status']=='insufficient':
                            item['status']='partial'
                        if 'frame_example' not in item:
                            item['frame_example']=dict(operation_ref=ref,**{k:fact[k] for k in (
                                'target_vsync','baseline_vsync','target','baseline','difference')})
            if link:=item.get('refs'):
                relevant.update(record['operation_refs'][r] for r in link if r in record['operation_refs'])
            item['citations']={level:[r for r,identity in record[level].items() if identity in relevant]
                               for level in ('operation_refs','version_refs')}
            if record['conflicts']:
                review['conflicts'].append(dict(question_id=question['id'],operation_id=key))
                missing.append('revision')
                if item['status']=='answered':
                    item['status']='partial'
            if focus['final'] and relevant and (absent:=[level for level,refs in item['citations'].items() if not refs]):
                review['omissions'].append(dict(question_id=question['id'],operation_id=key,missing=absent))
            gaps.extend(missing)
        states={item['status'] for item in answer['operations']}
        answer['coverage']=dict(requested=len(answer['operations']),
            measured=sum('frame_example' in item or any(c.get('direction') in ('down','up','flat','mixed') for c in item['checks'].values())
                         for item in answer['operations']),
            counterexamples=[item['operation_id'] for item in answer['operations'] if item['counterevidence']])
        if states=={'answered'}:
            answer['status']='answered'
        elif states & {'answered','partial'}:
            answer['status']='partial'
        answer['gaps']=list(dict.fromkeys(gaps))
        answer['next_actions']=[NEXT[g] for g in answer['gaps']]
        if question.get('origin')=='performance_check':
            continue
        if gaps:
            review['open_questions'].append(question['id'])
        entry=dict(question_id=question['id'],topic=question['topic'],status=answer['status'],
                   gaps=[GAPS[g] for g in answer['gaps']])
        if answer['next_actions']:
            entry['next_action']=answer['next_actions'][0]
        if question.get('explicit') and answer['operations']:
            # A version citation can still describe the original unmatched
            # population. Preserve the narrower verified pair when stages are incomplete.
            examples=[]
            for item in answer['operations']:
                show_pair='frame_example' in item and 'coverage' in item['gaps']
                if 'revision' in item['gaps'] or (item['citations']['version_refs'] and not show_pair):
                    continue
                signals=[]
                for metric,check in item['checks'].items():
                    if metric=='jank' and check['delta'] is not None:
                        signals.append(f"同次操作丢帧差值 {check['delta']:+d} 帧")
                    elif check.get('measured'):
                        label={'running_ns':'主线程运行','runnable_ns':'主线程调度等待','app_io_wait_ns':'主线程 IO 等待'}[metric]
                        direction={'mixed':'有升有降','down':'有下降、未见上升','up':'有上升、未见下降','flat':'持平'}[check['direction']]
                        signals.append(f"{label}在测到的 {check['measured']}/{check['comparable']} 个阶段{direction}")
                if show_pair:
                    pair=item['frame_example']
                    label='主线程调度等待' if question['metric']=='runnable_ns' else '主线程运行时间'
                    signals.append(f"专业调查已核实这对帧的{label}，目标帧 {pair['target_vsync']} 为 {pair['target']}，"
                                   f"基线帧 {pair['baseline_vsync']} 为 {pair['baseline']}，差值 {pair['difference']}")
                if signals:
                    row=rows[item['operation_id']]
                    examples.append(' / '.join(row[k] for k in ('app_name','test_scene_name','atom_scene_operation'))+'，'+'，'.join(signals))
            if examples:
                entry['observation']='。'.join(examples[:2])+('。其余见操作明细' if len(examples)>2 else '')
                if any('frame_example' in i and 'coverage' in i['gaps'] for i in answer['operations']):
                    entry['observation']+='。帧对量测只代表该窗口，操作丢帧对账仍沿用原匹配结果'
        review['continuation'].append(entry)
        if 'revision' in gaps:
            notices.append(GAPS['revision'])
        elif gaps and question.get('explicit'):
            notices.append(GAPS[gaps[0]])
    # A known measurement remains answered even if the downstream delivery failed.
    failed=[]
    if focus['final']:
        if version:
            failed.extend(VERSION_GAPS[g] for g in version_gaps(version))
        for row in selected.values():
            revision=(row.get('operation_evidence') or {}).get('operation_summary') or {}
            if (revision.get('last_attempt') or {}).get('status') in ('failed','unavailable'):
                failed.append('操作小结最近一次生成或修订失败')
            if revision.get('validation_warning'):
                failed.append('操作小结存在证据校验告警')
        if failed:
            review['gap_summary']='。'.join(dict.fromkeys(failed))+'。'
            notices.extend(failed)
    focus['review']=review
    focus['completion']=('in_progress' if not focus['final'] else 'unavailable' if not focus['answers']
                         else 'open' if review['open_questions'] or review['conflicts'] or failed else 'answered')
    if focus['final']:
        fallback=[e['topic']+' '+e['observation']+'。' for e in review['continuation'] if e.get('observation')]
        note='验证范围受限，'+'、'.join(dict.fromkeys(notices))+'。' if notices else ''
        if fallback or note:
            focus['gap']=''.join(fallback)+note
