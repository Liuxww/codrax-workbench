"""Project typed evidence already admitted by the engine, never infer causes from prose."""

from decimal import Decimal

INVESTIGATION = (
    '最大耗时和显著次要状态均需查因，碎片化长累计另列。Running 查排他函数、次数、采样栈和供给分项；'
    'Runnable 查允许核竞争、抢占和优先级依赖；Sleep 查锁、IPC 和对端慢因；D 查内核阻塞点；IO 查设备、inode、文件和读写。'
    '沿已证实的依赖继续追查。无法核实时说明缺少的对象、点位或对照。')
IMPACT_PRIORITY = (
    '选题、评级和总述以帧分析页能核对的主要丢帧问题为准。比较去重影响帧数、同口径帧内耗时和跨执行复现，保留严重单帧。'
    '证据完整度、引用数量、深查次数和是否标为新增都不提高优先级。小幅变化只作补充，不挤掉影响更大的问题。'
    '证据限定能说到哪一步。影响大但机制未明时保留实测慢点和缺口，不臆测根因，不把调度状态当根因。')
FRAME_PRIORITY = IMPACT_PRIORITY + (
    '操作小结优先解释新增丢帧。按 observation_id 去重，normal 为目标丢帧而基线正常，优先看这些帧的实测正贡献。'
    'unmatched 为新增，new_frame 按基线零记账，目标单帧根因全额计入，明确没有实测对照。'
    'jank 为双方都丢帧，单独解释其中加重的问题。不得用它或问题涉及帧数净差代替新增丢帧贡献。'
    '按新增帧去重覆盖和可核实的影响增量取舍。净差还要考虑基线独有帧，不强行分摊。'
    'operation_pattern 的分类均值按全组有效帧计算。issue_comparison 标题按新增丢帧中该问题劣化的帧计算平均增量。'
    '先用 operation_pattern 的 changes 按全组帧均净增量、正增长覆盖和跨执行复现规律选主要方向，再用工具核查具体原因和反例。'
    '每条标题必须写具体问题的变化、耗时增量和去重影响帧数。增加、变多、延长表示有增量，基线实测为零时才写新增。'
    '优先取 operation_pattern.issues 中同角色同点位的 mean_net_ms、net_ms、positive_frames。多点位分别列数，不能累加帧数。'
    '变化量与影响帧数属于不同口径，净差包含同组抵消。分类净差不可当成具体函数或阻塞线程的增量。'
    '按相同函数、锁点或依赖线程及其机制归并跨帧规律，不逐帧列结论。单帧异常只能作为个例，不可概括为普遍现象。'
    'Sleep、D 状态和锁等待均须写等待方、阻塞线程及其具体增量，优先引用 blocking_detail 和 blocking_evidence。'
    '只有目标侧线程贡献时，分别列整帧或同锁点净差及目标线程自身贡献，不能推断同线程增量或持锁身份。缺少对端时只报量测缺口。'
    '引用同一目标帧的 frame_ledger 量测，按平台及 UI、RS 分开看。regression_by_status 是分组有符号净额，逐帧 frame_attribution_difference 单位微秒，'
    '负值只作抵消核算，即使整帧更短也保留具体正增量。分类、子项、函数和独立量测不能相加。'
    '函数与阻塞样例只列主要正贡献，核对线程、等待对象、对端及窗口。groups 和 finding_ids 仅供定位，'
    '不表示独占贡献。excluded 不归因，缺测不补零，窗口变化和剪枝归并须保留证据边界。')
COMPARISON_PRIORITY = IMPACT_PRIORITY + (
    '双版本先按每个问题自己的双侧丢帧统计全局排序，再评级和写总述。净增帧数越多越靠前，'
    '净增相同先看基线涉及帧数越少越靠前，再看同口径时长增量越大越靠前。版本最后比较操作间正增量差距。'
    '有明确净增的问题排在缺失双侧统计、持平和改善之前。问题涉及的丢帧数不等于已归因的新增丢帧数。'
    '函数负载和调用次数都写帧均增量，按实测帧数加权。不要用累计值或单次调用均值替代帧均值。'
    '比较基线稀有程度须看样本覆盖，缺测、未确认同一依赖或贡献规则补零均不代表基线没有。'
    '独立样本峰值差、估算、仅正差、单帧与配对净差分开，不直接按毫秒混排。只在目标上观察到的长耗时不能据此判为严重劣化。'
    '同帧数只增加点位耗时的操作发现仍为 P3。')


def load_change(delta_ms, calls):
    change = '增加' if delta_ms > 0 else '减少'
    load = f'帧均负载{change} {abs(delta_ms):.3f} ms' if delta_ms else '帧均负载持平'
    if calls:
        count = f'{abs(calls):.3f}'.rstrip('0').rstrip('.')
        load += '，帧均调用次数' + ('增加' if calls > 0 else '减少') + f' {count} 次'
    return load


def frame_load(sample):
    n = sample['pairs']
    return load_change(sample['delta_ns']/n/1e6, (sample.get('call_delta') or 0)/n)


def priority_basis(fact):
    """Expose the same operands to the final editor and the version reviewer."""
    basis={}
    if fact.get('kind')=='preanalysis_root':
        target,base=(fact.get(k) or {} for k in ('target','baseline'))
        if target.get('affected') and base.get('affected'):
            basis['independent_counts']=dict(target=target['affected'],baseline=base['affected'],
                delta_frames=int(target['affected'].split()[0])-int(base['affected'].split()[0]))
        if target.get('recorded_impact'):
            basis['independent_impact']=dict(target=target['recorded_impact'],baseline=base.get('recorded_impact'))
    if fact.get('source')=='native_frame_difference':
        basis['representative_contribution']={k:fact.get(k) for k in ('target','baseline','difference','caliber')}
    if comparison:=fact.get('pair_summary'):
        if comparison.get('wait_title'):
            basis['representative_wait']=comparison['wait_title']
        elif fact.get('category')=='function_load' and comparison.get('pairs'):
            basis['frame_mean']=dict(frames=comparison['pairs'],change=frame_load(comparison))
        else:
            basis['paired']={k:comparison[k] for k in ('pairs','delta_ns','call_delta','metric') if k in comparison}
    return basis


def version_priority_fact(fact, row=None):
    """Keep independent totals out of cross-operation pair rankings."""
    basis=priority_basis(fact)
    if row and fact.get('source')=='supply_breakdown':
        from .summary_statistics import version_issue_counts
        if counts:=version_issue_counts([fact],{fact['operation']:row}):
            target,base=counts[fact['operation']]
            if base is not None:
                basis['independent_counts']=dict(target=f'{target} 帧',baseline=f'{base} 帧',delta_frames=target-base)
    if not basis:
        return fact
    projected=dict(fact,priority_basis=basis)
    if fact.get('kind')=='preanalysis_root' and fact.get('pair_summary'):
        if 'frame_mean' in basis:
            projected['pair_summary']={k:v for k,v in fact['pair_summary'].items() if k not in ('delta_ns','call_delta')}
        # The operation still owns the original totals. Keep affected counts,
        # pair measurements and counterexamples, not a second scale for the delta.
        projected.pop('recorded_impact_delta',None)
        basis.pop('independent_impact',None)
        for side in ('target','baseline'):
            if fact.get(side):
                projected[side]={k:v for k,v in fact[side].items() if k!='recorded_impact'}
    return projected


EDITORIAL = (
    'issue_comparison 的 delta_us 是全部 frames 的净差，禁止写成 positive_frames 的正差累计。'
    '仅增加帧的累计增量取 increased_only 中 target_us 减 baseline_us。根因命中帧数与点位耗时增加帧数分别表述。'
    '现象或阶段、调度状态变化只定位耗时。先说明有证据的机制、对象、深层原因，再给作用范围、量级和反例。'
    '对同一帧对优先引用 native_frame_difference 的 explanation。level 1/2 仍待查因，3 为机制，4 为对象，5 为已核实的进一步解释。'
    'partial 只解释部分差异。不得用另一帧、单侧根因或另一操作解释这次状态差。保留影响大的未解问题并写清具体缺口。'
    '先说帧内究竟哪项工作或等待比对应基线增加，以 pair_examples 中同一帧对的函数、次数、负载、I/O 等待或供给分项举证，再说影响范围。'
    'pair_examples 是独立的帧内量测，不能把根因组累计差当作逐帧差，不能把供给估算当作整帧耗时。相反方向的样本须保留。'
    '引用反向样本时保留负号。点位、等待和调度差异尽量采用已核实的标题，正文写代表帧，避免重复已给的累计量和计数。'
    'independent_samples 是未确认帧的同执行独立样本。anchors 仅为各自锚点间观测，operation 才是完整操作。'
    '独立样本比较同组调用频度、单次 CPU、等待及样本峰值，保留未超过峰值的反例。不能当作帧对、并入配对累计或归为新增丢帧。'
    '操作净增仅供对账，不单独评级。操作小结标题须说明具体对象、比基线多出的耗时或调用次数、涉及帧数。优先用 headline，pair_summary 为已核对的同口径量测，保留覆盖和反例。'
    '版本归并时标题写具体问题、双侧涉及帧数和影响时长。配对数不是涉及帧数。区分同口径配对累计差、仅正差、代表帧和估算。只有目标侧计数或影响的发现仅作观察，不能当作劣化。'
    '结论中不用“已配对”“配对”“可比帧”等分组术语。综合独立观察与直接量测，列出超出基线峰值的慢点及反例。样本范围写在详情，独立峰值差不可加进累计差。'
    '没有逐帧差异账本时 duration_only 为真的点位只列 P3。不同操作独立判断。不同锁、线程、帧的等待不得合并为同一原因。'
    '等待写明对端及状态，唤醒关联不证明持锁。基线没有入选根因不等于没有等待。未定位文件请明确说明。'
    '总述用一两句话概括正文的主要发现。总述点到的问题必须有对应正文项，线程、帧号、频率上限和分项量测留在对应问题下。'
    '每项标题已说明的帧数、差值和调用次数不再复述。正文用一句话补充具体慢因或最有用的例帧。反例和证据缺口各写一次。'
    '供给不足按 supply_breakdown 分开核簇损失、限频、提频慢和未归因。不能把低频当限频，只按触顶区间的 origins 说明 IPA 或温控限制，不能从温度或频率上限推断触发原因。')


def depth(fact):
    """Scope is as important as depth. Never promote single-side work to a paired explanation."""
    source=fact.get('source')
    if source=='paired_state_deltas':
        return 1 if (fact.get('primary') or {}).get('kind')=='scheduler_gap' else 2
    if source=='native_frame_difference':
        return (fact.get('explanation') or {}).get('level',2)
    if source=='supply_breakdown':
        return 3 if any(k!='频率损失未归因' for k in fact['components']) else 2
    if fact.get('kind')=='root' and fact.get('frame_cause_confirmed') and fact.get('mechanism'):
        if fact['mechanism'] in ('unknown','unknown_cpu_execution','running','runnable','frame_context','cpu_supply'):
            return 2
        return 4 if fact.get('resource') or fact.get('point') else 3
    if fact.get('kind')=='preanalysis_root' and (summary:=fact.get('pair_summary')):
        if summary.get('wait_title') or fact.get('points') or fact.get('io_observation'):
            return 4
        if fact.get('category')=='io_blocking':
            return 4 if fact.get('target',{}).get('representative_io_file') else 2
    if fact.get('kind')=='paired_lock':
        return 3
    if source=='frame_followup' or fact.get('metric') in ('running_ns','runnable_ns','app_io_wait_ns',
                                                         'main.running','main.runnable','main.sleep','main.io','main.d'):
        return 2
    return None


def preserve(summary, facts, *, single=False):
    """Bind a stronger fact only on the very same operation and pair, keeping original claim order."""
    paired={(f.get('operation'),f['target_frame'],f['baseline_frame']):ref for ref,f in facts.items()
            if f.get('source')=='native_frame_difference' and f.get('explanation')
            and f.get('target_frame') and f.get('baseline_frame')}
    supply={f.get('operation'):ref for ref,f in facts.items() if f.get('source')=='supply_breakdown'}
    from .supply_breakdown import includes_placement
    if 'version_agent' not in summary and None in supply:
        # A placement ref already represented in the same single-side profile is supporting evidence.
        # Keep independent baseline comparisons and other mechanisms separate.
        ref=supply[None]
        profile=facts[ref]['profile']
        combined=None
        kept=[]
        for item in summary['items']:
            refs=item.get('refs',())
            if refs and refs[0]==ref and facts[ref].get('pair_summary'):
                # A profile already contains the signed comparison. Other root counts
                # cannot give a second, independently graded supply estimate.
                refs=[r for r in refs if r==ref or includes_placement(profile,facts[r])]
            if ref in refs and all(r==ref or includes_placement(profile,facts[r]) for r in refs):
                if combined is not None:
                    combined['refs']=list(dict.fromkeys([*combined['refs'],*refs]))
                    continue
                combined=item
                item['refs']=[ref,*(r for r in refs if r!=ref)]
                item['claim']='measurement'
            kept.append(item)
        summary['items']=kept
    shown=set()
    # Version editors may only add references to evidence actually read.
    visited=None
    if agent:=summary.get('version_agent'):
        visited={r for batch in agent.get('evidence_reads',()) for r in batch}
        visited.update(r for page in agent.get('audit',{}).get('decision_pages',()) for r in page['read'])
    for item in summary.get('items',()):
        refs=item.get('refs',())
        if not refs:
            continue
        first=facts[refs[0]]
        ref=refs[0]
        if first.get('source')=='paired_state_deltas':
            ref=paired.get((first.get('operation'),first.get('target_frame'),first.get('baseline_frame')),ref)
        elif first.get('side')!='baseline' and (first.get('category')=='cpu_supply' or first.get('root_cause_id')=='cpu_supply'):
            ref=supply.get(first.get('operation'),ref)
        if visited is not None and ref not in refs and ref not in visited:
            ref=refs[0]
        fact=facts[ref]
        level=depth(fact)
        if not level:
            continue
        if ref not in refs:
            item['refs']=[*refs,ref]
        item['attribution']=dict(level=level,ref=ref,scope=fact.get('scope'))
        if ref in shown:
            continue
        extra=''
        if fact.get('source')=='native_frame_difference' and level>=3:
            proof=fact['explanation']
            point=proof['object']
            if item.get('title') and len({facts[r].get('operation') for r in refs})==1:
                item['title']=point+(' 调用次数增加' if proof.get('driver') else
                    ' 负载增加' if proof['mechanism']=='function_load' else ' 锁等待增加')
            if proof.get('driver')=='increased_calls_without_mean_increase':
                extra=f"{point} 调用由 {proof['baseline_calls']} 次增至 {proof['calls']} 次，单次平均负载未增加"
            elif point not in item['text']:
                extra=point+(' 的负载增加' if proof['mechanism']=='function_load' else ' 的锁等待增加')
            if extra:
                extra=f"帧 {fact['target_vsync']} 对 {fact['baseline_vsync']}，"+extra+f"（该项 {fact['difference']}）"
        elif fact.get('source')=='supply_breakdown':
            # Preserve mixed comparisons. Bind the single-side issue separately below.
            if fact.get('operation') is not None or any(facts[r].get('side')=='baseline'
                    or facts[r].get('source')!='supply_breakdown' and facts[r].get('category')!='cpu_supply'
                    and not includes_placement(fact['profile'],facts[r])
                    and facts[r].get('root_cause_id')!='cpu_supply' for r in refs):
                continue
            from .supply_breakdown import operation_issue
            item.update(operation_issue(fact['profile']))
        elif fact.get('source')=='paired_state_deltas':
            if item.get('title') and len(refs)==1:
                item['title']='待查因 · '+item['title'].removeprefix('待查因 · ')
            primary=fact.get('primary') or {}
            if primary.get('kind')=='unknown_cpu_execution' and primary.get('unmarked_delta'):
                extra=f"无函数点位覆盖的运行增量为 {primary['unmarked_delta']}，具体工作未确认"
            elif primary.get('kind')=='scheduler_gap':
                extra='调度记录不完整，无法判定主要线程状态'
            elif not any(word in item['text'] for word in ('未知','未确认','待核实','尚未','未定位')):
                extra='目前仅定位到线程状态，具体原因待核实'
        if extra and extra not in item['text']:
            body=item['text'].strip()
            item['text']=body.rstrip('。')+'。'+extra.rstrip('。')+'。'
        shown.add(ref)

    if 'version_agent' not in summary and None in supply:
        from .supply_breakdown import operation_issue
        ref=supply[None]
        fact=facts[ref]
        if ref not in shown:
            summary['items'].append(dict(**operation_issue(fact['profile']),refs=[ref],claim='measurement',
                                         attribution=dict(level=depth(fact),ref=ref,scope=fact['scope'])))

    if single and supply:
        # Component estimates overlap. Only the same operation's measured
        # supply group can provide the total, never a sum of its components.
        roots={f.get('operation'):r for r,f in facts.items() if f.get('kind')=='preanalysis_root'
               and f.get('category')=='cpu_supply' and (visited is None or r in visited)}
        for item in summary['items']:
            refs=item['refs']
            if not refs or facts[refs[0]].get('source')!='supply_breakdown':
                continue
            item.setdefault('priority','P3')
            for r in list(refs):
                fact=facts[r]
                root=roots.get(fact.get('operation'))
                if (fact.get('source')=='supply_breakdown' and root and root not in refs
                        and facts[root]['target']['affected']==fact['affected']):
                    refs.append(root)

    if 'version_agent' not in summary:
        for item in summary['items']:
            samples=next((facts[r]['pair_examples'] for r in item['refs'] if facts[r].get('pair_examples')),None)
            if not samples:
                continue
            sample=samples[0]
            if str(sample['target_vsync']) not in item['text']:
                if not item.get('title'):
                    title,_,body=item['text'].partition('。')
                    item['title']=title
                    item['text']=body
                item['text']='配对差异　'+sample['observation']+'\n'+item['text']
            if len(samples)>1:
                counter='反向对照　'+samples[1]['observation']
                if counter not in item.setdefault('sample_observations',[]):
                    item['sample_observations'].append(counter)


def visible_independent_samples(fact):
    return (sample for sample in fact.get('independent_samples',()) if sample['status'] in ('observed','not_seen'))


def apply_comparisons(summary, facts, *, frame_priority=False):
    """Publish scoped measurements before editorial ranking and evidence binding."""
    kept=[]
    changed=False
    # Prefer the measured point over a second grade for its native contribution,
    # only when both refer to the very same pair and function.
    points={(sample['target_frame'],sample['baseline_frame'],point)
            for item in summary['items'] if item['refs'] and (root:=facts[item['refs'][0]]).get('category')=='function_load'
            and root.get('headline') and root.get('pair_summary',{}).get('delta_ns',0)>0
            for sample in root.get('pair_examples',()) for point in root.get('points',())}
    for item in summary['items']:
        refs=item['refs']
        if refs:
            first=facts[refs[0]]
            if (first.get('source')=='native_frame_difference' and not first.get('explanation')
                    and (first.get('target_frame'),first.get('baseline_frame'),first.get('function')) in points):
                changed=True
                continue
            if (first.get('kind')=='preanalysis_root' and not first.get('pair_summary')
                    and not first.get('sample_lead') and first.get('recorded_impact_delta') and len(refs)==1
                    and Decimal(first['recorded_impact_delta'].split()[0])<=0):
                # Counterexamples remain in the statistics, not the ranked regressions.
                changed=True
                continue
        if refs and all(facts[r].get('source')=='focus_distribution' and facts[r].get('scope')=='operation'
                        and facts[r].get('metric')=='丢帧' for r in refs):
            changed=True
            continue
        kept.append(item)
        if not refs:
            continue
        fact=facts[refs[0]]
        if not frame_priority and fact.get('duration_only'):
            changed |= item.get('priority')!='P3'
            item['priority']='P3'
        if not fact.get('headline'):
            if (fact.get('kind')=='preanalysis_root' and fact.get('baseline')
                    and not all(fact.get(side,{}).get('recorded_impact') for side in ('target','baseline'))
                    and not any(facts[r].get('headline') or facts[r].get('pair_summary')
                                or facts[r].get('recorded_impact_delta') or facts[r].get('difference')
                                or facts[r].get('comparison') for r in refs)):
                # A missing counterpart is not a zero-duration baseline. Keep
                # these observations in the original statistics, regardless of mechanism.
                kept.pop()
                changed=True
            continue
        comparison=fact.get('pair_summary') or {}
        if fact.get('sample_lead'):
            item.update(refs=[refs[0]],text='同执行独立观察，非逐帧差。'+fact['sample_lead'])
        elif 'wait_title' in comparison:
            # Preserve the main-thread observation, not a draft mixing unrelated peers or locks.
            item.update(refs=[refs[0]],text=comparison['observation'])
            item.pop('comparison_rows',None)
            item.pop('evidence_boundary',None)
        else:
            if not item.get('title'):
                _,_,body=item['text'].partition('。')
                if body.strip():
                    item['text']=body
            if (evidence:=fact.get('io_observation')) and evidence['observation'] not in item['text']:
                item['text']=evidence['observation']+'\n'+item['text']
            if comparison:
                proof=comparison['observation'].rstrip('。')+'。'
                if fact.get('source')=='native_frame_difference' and not fact.get('explanation'):
                    delta=fact['difference'].split()[0].lstrip('+')
                    if '.' in delta:
                        delta=delta.rstrip('0').rstrip('.')
                    item['text']=(f"代表帧 VSync {fact['target_vsync']} 对基线 {fact['baseline_vsync']}，"
                        f"{fact['metric']}贡献为 {fact['target']} 对 {fact['baseline']}，增加 {delta} ms。"
                        +proof.removeprefix(fact['headline']+'。'))
                elif fact.get('kind')=='preanalysis_root' and fact.get('category')=='function_load' and fact.get('pair_examples'):
                    item['text']='配对差异　'+fact['pair_examples'][0]['observation']
                    if comparison['pairs']>1:
                        item['text']+='\n'+proof
                    item['text']+=f"同类问题目标涉及 {fact['target']['affected']}，基线涉及 {fact['baseline']['affected']}。"
                    item.pop('comparison_rows',None)
                elif proof not in item['text']:
                    item['text']=proof+'\n'+item['text']
        item['title']=fact['headline']
    for item in kept:
        for sample in visible_independent_samples(facts[item['refs'][0]]) if item['refs'] else ():
            if sample['observation'] in item['text']:
                continue
            label='同执行独立观察' if sample['scope']=='anchors' else '同操作独立观察'
            note=f"{label}（{sample['execution']}）　{sample['observation']}"
            if note not in item.setdefault('sample_observations',[]):
                item['sample_observations'].append(note)
    if changed:
        kept.sort(key=lambda i:i.get('priority','P4'))
        if not kept:
            summary['overview']=dict(text='已有帧统计，尚无足够的同口径证据确认帧内劣化。',refs=summary['overview']['refs'])
    summary['items']=kept
    return changed


def is_new_issue(fact):
    """A zero on worsening pairs alone cannot establish absence in the baseline."""
    return (not fact.get('baseline_present') and not fact.get('baseline_unverified')
            and not fact.get('unmatched_frames') and fact['baseline_us']==0)


def issue_impact_order(fact):
    from .operation_conclusion_policy import worth_highlight
    count, delta = fact.get('displayed_count',fact['positive_frames']), fact['delta_us']
    minor = delta is not None and not worth_highlight(count, delta * 1000)
    return minor, -count, -(delta or 0)


def impact_headlines(items, groups, *, single):
    """Rank display copies only. Item indices still identify evidence, audit decisions and timelines."""
    import re
    from .operation_behavior_report import mean_impact

    metrics={}
    for i,bound in enumerate(groups):
        if not single:
            pairs=bound
            if not pairs:
                continue
            if len(pairs)==1:
                metrics[i]=pairs[0]
            elif (len({p.get('operation') for p in pairs})==len(pairs) and pairs[0].get('identity')
                  and all(p.get(k)==pairs[0].get(k) for p in pairs
                          for k in ('category','identity','platform','domain','baseline_status'))):
                metrics[i]=dict(positive_frames=sum(p['positive_frames'] for p in pairs),
                                baseline_present=any(not is_new_issue(p) for p in pairs),
                                delta_us=sum(p['delta_us'] for p in pairs),
                                **{k:sum(p.get('increased_only',p)[k] for p in pairs)
                                   for k in ('target_us','baseline_us')})
                metrics[i]['displayed_count']=sum(p.get('displayed_count',p['positive_frames']) for p in pairs)
            continue
        # One aggregate per operation. A supply breakdown or representative frame
        # is not an additional occurrence of the group it explains.
        roots=[f for f in bound if f.get('kind')=='preanalysis_root' and f.get('target')]
        if not roots:
            continue
        group=roots[0].get('root_group_ref')
        if len(roots)>1 and (not group or any(f.get('root_group_ref')!=group for f in roots)):
            continue
        members={f.get('operation'):f for f in roots}
        totals=[f['target'] for f in members.values()]
        if not all(t.get('affected') for t in totals):
            continue
        count=sum(int(t['affected'].split()[0]) for t in totals)
        if count:
            measured=[int(Decimal(t['recorded_impact'].split()[0])*1000) for t in totals if t.get('recorded_impact')]
            complete=len(measured)==len(totals) and not any(t.get('partial_impact') for t in totals)
            total=sum(measured) if measured else None
            metrics[i]=dict(positive_frames=count,delta_us=total,
                            displayed_count=sum(f.get('displayed_count',int(f['target']['affected'].split()[0]))
                                                for f in members.values()),
                            target_us=total,complete=complete,category=roots[0].get('category'))

    order=sorted(metrics,key=lambda i:issue_impact_order(metrics[i]))
    grades=sorted(items[i].get('priority','P3') for i in order)
    display={}
    for i,grade in zip(order,grades):
        fact=metrics[i]
        values=fact.get('increased_only',fact)
        count=fact['positive_frames']
        fields=dict(priority='P3' if issue_impact_order(fact)[0] else grade)
        estimated=single and fact['category']=='cpu_supply'
        if single:
            fields['title']=re.sub(r'(?:[（(][^（）()]*\d+\s*(?:帧|次丢帧|ms|毫秒)[^（）()]*[）)]|'
                                   r'[，, ]*(?:涉及|影响)\s*\d+\s*帧)$','',items[i].get('title','')).strip()
        if re.search(r'\d+(?:\.\d+)?\s*(?:ms|毫秒|(?:个|次)?(?:丢)?帧|次)',fields.get('title',items[i].get('title',''))):
            display[i]=dict(fields,impact_scope='',new_issue=False)
            continue
        if single:
            if not fact['complete']:
                known=values['target_us']
                label='影响时长未量化' if known is None else (
                    f"已知{'估算' if estimated else ''}影响{known/1000:.3f}ms，部分时长未量化")
                display[i]=dict(fields,impact_scope=f'，{label}，{count}次丢帧')
                continue
        total=values['target_us']-values.get('baseline_us',0)
        mean=mean_impact(total,count)[1:]
        if single:
            fields['impact_comparison']=(
                f"{count} 帧累计{'估算' if estimated else ''}影响 {total/1000:.3f} ms，帧均 {mean} ms")
        else:
            fields['new_issue']=is_new_issue(fact)
        fields['impact_scope']=(f"{'，估算' if estimated else '，'}影响{mean}ms，{count}次丢帧"
                                if single else f"，{count} 帧耗时增加，帧均增加 {mean} ms")
        display[i]=fields
    return display


def change_title(root, totals, counts, sources):
    """Keep the signed pair measurement separate from the independent root counts."""
    from .summary_statistics import displayed_root, version_issue_population
    category=root.get('category')
    load=category=='function_load' and len(root.get('points',()))==1
    wait_names={'art_runtime_lock':'ART 运行时锁竞争','lock_contention':'Java 锁竞争','sleep_dependency':'Sleep 依赖等待'}
    wait=(root.get('pair_summary') or {}).get('wait_title') if category in wait_names else None
    if not counts or not (wait or totals and (load or category in ('io_blocking','cpu_supply'))):
        return ''
    population,net,baseline=version_issue_population(counts)
    if net is not None:
        delta=f'减少 {-net} 次丢帧' if net<0 else '丢帧次数持平'
        if net>0:
            new=baseline==0
            if new:
                cause=dict(root_cause_id=category,function=root['points'][0] if load else None)
                for label in counts:
                    balance=(sources[label].get('operation_evidence') or {}).get('frame_count_balance') or {}
                    keys=[key[2:] for key in balance.get('baseline_issue_keys',())]
                    if wait:
                        present=any(k[0]=='sleep' if category=='sleep_dependency' else
                                    k[0]=='lock' and k[2]==('art_runtime_lock' if category=='art_runtime_lock' else 'java_monitor')
                                    for k in keys)
                    else:
                        present=displayed_root(cause,keys)
                    if present:
                        new=False
                        break
            delta=('新增' if new else '增加')+f' {net} 次丢帧'
        population=f'目标 {baseline+net} 帧，基线 {baseline} 帧，{delta}'
    if wait:
        return f'{wait_names[category]}，{population}，代表帧 {wait}'
    name=(root['name'].removesuffix('高负载').strip()+'负载' if load else
          '主线程 I/O 等待时间' if category=='io_blocking' else '估算 CPU 供给损失')
    ns=totals['delta_ns']
    direction='增加' if ns>0 else '减少' if ns<0 else '持平'
    measure=frame_load(dict(totals,call_delta=totals.get('calls'))) if load else (
        f'累计{direction} {abs(ns)/1e6:.3f} ms' if ns else '累计持平')
    scope=f"{totals['operations']} 项操作的" if totals['operations']<len(counts) else ''
    return f'{name}{direction}，{scope}{measure}，{population}'


def _issue_rank(counts, totals, load):
    from .summary_statistics import version_issue_population
    population, net, baseline = version_issue_population(counts)
    if net is None:
        return population, None
    gains = [max(0, t-b) for t,b in counts.values()]
    metric, duration = None, None
    if totals:
        metric, duration = totals['metric'], totals['delta_ns']
        if load:
            metric, duration = '帧均负载', duration / totals['pairs']
    return population, (net, baseline, metric, duration, max(gains)-min(gains))


def operation_ranks(row, items, facts):
    from .summary_statistics import version_issue_counts
    ranks = {}
    for i,item in enumerate(items):
        if not item['refs']:
            continue
        primary = facts[item['refs'][0]]
        # A supporting ART lock or scheduler observation cannot supply a Java lock population.
        if primary.get('source') == 'native_frame_difference':
            if primary.get('metric') != 'Java锁竞争':
                continue
            primary = next((facts[r] for r in item['refs'] if facts[r].get('category')=='lock_contention'), None)
            if not primary:
                continue
        counts = version_issue_counts([dict(primary,operation='current')], {'current':row})
        if counts:
            sample = primary.get('pair_summary') or {}
            _, rank = _issue_rank(counts, sample if sample.get('metric') and 'delta_ns' in sample else None,
                                  primary.get('category')=='function_load')
            if rank:
                ranks[i] = rank
    return ranks


def comparison_order(items, ranks):
    """Compare durations within one scale only. Grades follow the order, never override it."""
    def key(i):
        grade = items[i].get('priority','')
        if i not in ranks:
            return (1, grade)
        net, base, _, _, spread = ranks[i]
        return (0 if net>0 else 2, -net, base, -spread, grade)

    order = sorted(range(len(items)), key=key)
    slots = {}
    for pos,i in enumerate(order):
        if i in ranks:
            net, base, metric, duration, spread = ranks[i]
            if metric:
                slots.setdefault((net,base,metric),[]).append(pos)
    for positions in slots.values():
        ranked = sorted((order[pos] for pos in positions),key=lambda i:-ranks[i][3])
        for pos,i in zip(positions,ranked):
            order[pos] = i
    return order


def apply_grades(items, order, ranks):
    # Retain the editor's grade distribution without a fixed top-N cutoff.
    if not ranks or not all(i.get('priority') for i in items):
        return
    grades = sorted(i['priority'] for i in items)
    positive = any(rank[0]>0 for rank in ranks.values())
    floor='P1'
    for i,grade in zip(order,grades):
        if i in ranks and ranks[i][0]==0 and items[i]['priority']=='P3':
            floor='P3'
        if positive and (i not in ranks or ranks[i][0]<=0):
            grade = max(grade,'P2')
        items[i]['priority'] = max(grade,floor)


def apply_version_priorities(summary,facts,*,sources=None,single=False):
    """Rank the final populations, keeping review decisions attached to their original issue."""
    from .summary_statistics import (version_issue_counts,
                                     version_pair_totals, version_positive_contribution)
    items=summary['items']
    ranks = {}
    for index,item in enumerate(items):
        bound=[facts[r] for r in item['refs']]
        roots=[f for f in bound if f.get('kind')=='preanalysis_root']
        if sources and bound:
            primary=bound[0]
            # A dependency's wall wait and the ready-to-run contribution are different
            # metrics. Keep the measured scheduling difference in the title and the
            # dependency's own baseline status in the body.
            scheduler=next((f for f in bound if f.get('source')=='native_frame_difference'
                            and f.get('state')=='runnable' and f.get('headline')),None)
            mixed=scheduler and any('wait_title' in f.get('pair_summary',{}) for f in bound)
            if mixed:
                primary=scheduler
            operations={f['operation'] for f in bound}
            counts=version_issue_counts(bound,sources) if not mixed else {}
            if counts:
                # The saved group is broader than the main thread, one lock holder or one frame pair.
                root=roots[0] if roots else primary
                category=root.get('category')
                if category=='function_load' and len(root.get('points',()))==1:
                    point=root['points'][0]
                    name=next((r['name'] for r in roots if '；' not in r['name']),point+'高负载')
                    if point not in name:
                        name+=f'（{point}）'
                elif primary.get('source')=='supply_breakdown' or category=='cpu_supply':
                    name='CPU 供给不足'
                else:
                    name={'art_runtime_lock':'ART 运行时锁竞争','sleep_dependency':'Sleep 依赖等待',
                          'lock_contention':'Java 锁竞争','io_blocking':'I/O 等待'}.get(category,root.get('name'))
                if name:
                    totals=version_pair_totals(bound)
                    population,rank=_issue_rank(counts,totals,category=='function_load')
                    if rank:
                        ranks[index]=rank
                    title=name+'，'+population
                    wait=next((f['pair_summary']['wait_title'] for f in roots
                               if f.get('pair_summary',{}).get('wait_title')),None)
                    if wait:
                        title+='，代表帧 '+wait
                    elif totals:
                        delta=totals['delta_ns']
                        scope=(f"{totals['operations']} 项操作的" if totals['operations']<len(counts) else '')
                        metric=totals['metric']
                        if category=='function_load':
                            title+=f'，{scope}主线程'+frame_load(dict(totals,call_delta=totals['calls']))
                        else:
                            if primary.get('source')=='supply_breakdown':
                                metric='估算供给损失'
                            change=('增加' if delta>0 else '减少')+f' {abs(delta)/1e6:.3f} ms' if delta else '持平'
                            title+=f'，{scope}{metric}累计{change}'
                    elif len(counts)==1 and (impact:=(root.get('target') or {}).get('recorded_impact')):
                        title+='，目标记录影响 '+impact
                    else:
                        title+='，累计影响时长未核实'
                    item['title']=change_title(root,totals,counts,sources) or title
            elif primary.get('metric') and all(f.get('source')=='native_frame_difference'
                                               and f.get('metric')==primary['metric'] for f in bound):
                impact=version_positive_contribution(bound,sources)
                if impact:
                    frames,ns=impact
                    name=primary['metric'].replace('Java锁','Java 锁').replace('CPU调度','CPU 调度')
                    unit='等待' if primary.get('state') in ('sleep','d','io','runnable') else '耗时'
                    item['title']=f'{name}，目标 {frames} 帧{unit}增加，累计 {ns/1e6:.3f} ms（仅计正差）'
                else:
                    item['title']=primary['metric']+'贡献（双侧涉及帧数未核实）'
            elif len(operations)==1 and primary.get('headline') and (
                    mixed or not any(unit in item['title'] for unit in ('ms','毫秒','次调用','多调用'))):
                item['title']=primary['headline']
        if (roots and all(f.get('duration_only') for f in roots)
                and all(f in roots or f.get('function') in roots[0].get('points',()) for f in bound)
                and item.get('priority')!='P3'):
            item['priority']='P3'
    order=comparison_order(items,ranks)
    apply_grades(items,order,ranks)
    # Bind the published order before assigning finding IDs and audit positions.
    display=version_impact_headlines(items,facts,single=single,order=order)
    for i,fields in display.items():
        if fields:
            items[i]['priority']=fields['priority']
    order=list(display)
    if order!=list(range(len(items))):
        summary['items']=[items[i] for i in order]
        new={old+1:i+1 for i,old in enumerate(order)}
        for decision in summary.get('version_agent',{}).get('audit',{}).get('dispositions',()):
            if decision.get('issue'):
                decision['issue']=new[decision['issue']]


def version_impact_headlines(items,facts,*,single,order=None):
    groups=([facts[r] for r in item['refs'] if single or facts[r].get('scope')=='issue_comparison']
            if item.get('priority') and (single or all(facts[r].get('scope')=='issue_comparison'
                                                       for r in item['refs'])) else [] for item in items)
    display=impact_headlines(items,groups,single=single)
    if order is None:
        order=range(len(items))
    # A measured P3 must not displace a major finding with a different metric.
    if display:
        order=sorted([*display,*(i for i in order if i not in display)],
                     key=lambda i:display.get(i,items[i]).get('priority') or 'P3')
    return {i:display.get(i,{}) for i in order}


def version_focus(ir, rows, facts):
    """Use net occurrence coverage for editorial scope, never as a causal attribution."""
    from .finding_evidence import operation_counts, operation_key
    from .summary_statistics import _project, root_group_ref

    if not any(item.get('priority')=='P3' for item in ir['items']):
        return
    remaining={}
    for row in rows:
        evidence=row.get('operation_evidence') or {}
        if any(q.get('id')!='goal' for q in evidence.get('focus_questions',())):
            return
        counts=operation_counts(row)
        delta=counts['comparable_delta']
        if delta is None or counts['excluded_frames']:
            return
        if delta<=0:
            continue
        saved=((row.get('operation_statistics') or {}).get('retained_statistics')
               or evidence.get('preanalysis_statistics') or ())
        members={g['root_group_ref']:g['jank_members'] for g in saved if g.get('jank_members')}
        if not members:
            return
        remaining[operation_key(row)]=(delta,members,[])
    if not remaining:
        return

    covered={}
    overview=set(ir['overview'].get('refs',()))
    extra=[]
    for item in ir['items']:
        if not remaining:
            if item.get('priority')=='P3' and overview.isdisjoint(item['refs']):
                extra.append(item['finding_id'])
            continue
        if item.get('priority') not in ('P1','P2'):
            continue
        touched=set()
        for ref in item['refs']:
            op=ir['bindings'][ref]['operation_id']
            if op not in remaining:
                continue
            fact=facts[ref]
            if fact.get('source')=='supply_breakdown':
                group=root_group_ref(dict(root_cause_id='cpu_supply'))
            elif fact.get('kind')=='preanalysis_root':
                group=fact.get('root_group_ref')
            else:
                continue
            delta,members,union=remaining[op]
            if weights:=members.pop(group,None):
                union.extend((0,i,max(n,0),max(-n,0),n) for i,n in weights)
                touched.add(op)
        for op in touched:
            delta,_,union=remaining[op]
            target,base,net=map(int,_project(union,1)[:3])
            if net>=delta:
                covered[op]=dict(operation_delta=delta,target=target,baseline=base,net=net)
                del remaining[op]
    if extra:
        ir['version_focus']=dict(occurrence_coverage=covered,supplementary_ids=extra)


def audit_depth(revision, links, *, row=None):
    from .finding_evidence import evidence_id, resolve_source
    verified=links['operation_refs' if row is None else 'version_refs']
    ir=revision.get('finding_ir') or {}
    entries=[]
    for item in ir.get('items',()):
        note=item.get('attribution')
        if not note:
            continue
        ref=note['ref']
        binding=ir['bindings'][ref]
        if ref not in verified or ref not in item['refs']:
            continue
        fact=(resolve_source(row,binding) if row is not None else
              binding.get('fact') or revision.get('supplemental_evidence',{}).get(ref))
        if not fact or evidence_id(binding['operation_id'],fact)!=verified[ref]:
            continue
        entries.append(dict(ref=ref,level=depth(fact),scope=fact.get('scope'),
                            evidence_id=binding['evidence_id'],source=fact.get('source')))
    return entries
