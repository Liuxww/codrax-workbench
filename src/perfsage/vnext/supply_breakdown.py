"""Report projections of the native, non-additive CPU supply measurements."""
from collections import Counter


# Amounts are already delimited and estimated in native frame analysis.
_COMPONENTS = {'limit_saved_ns':'限频', 'ramp_saved_ns':'提频慢',
               'cluster_saved_ns':'核簇损失', 'unexplained_saved_ns':'频率损失未归因'}
_DETAILS = {'cpu_not_migrated_to_higher_capacity':'未迁至可用高算力核',
            'cpu_higher_capacity_occupied':'高算力核被占用',
            'cpu_affinity_capacity_limit':'绑核限制',
            'resource_thermal':'温控上限', 'resource_power_cap':'功耗上限'}
_ORIGINS = {'ipa':'IPA', 'thermal':'温控'}


def supply_sample(supply, causes, participants=()):
    """One already selected cpu_supply frame, independent of its number of threads/causes."""
    amounts = {label:supply[key] for key,label in _COMPONENTS.items()
               if type(supply.get(key)) is int and supply[key]>0}
    measured = all(type(supply.get(k)) is int for k in _COMPONENTS)
    tids = {c['thread_id'] for c in causes if c.get('root_cause_id')=='cpu_supply'
            and c.get('thread_id') is not None}
    tids.update(supply.get('participant_thread_ids') or ())
    details = set()
    busy=[]
    dependency=[]
    caps=set()
    for cause in causes:
        key = cause.get('root_cause_id')
        if (key not in _DETAILS or cause.get('status')=='candidate' or
                (cause.get('status')!='supported' and cause.get('impact_admission')!='admitted')):
            continue
        info=cause.get('investigation_detail') or {}
        tid=cause.get('thread_id')
        if cause.get('root_cause_scope') in ('dependency','blocking_dependency'):
            if key=='cpu_not_migrated_to_higher_capacity' and tid is not None:
                dependency.append(tid)
            continue
        if tid not in tids or (key.startswith('resource_') and cause.get('causal_claim') is False):
            continue
        if ('限频' if key.startswith('resource_') else '核簇损失') not in amounts:
            continue
        details.add(_DETAILS[key])
        if key=='cpu_higher_capacity_occupied':
            # Per-CPU rankings cover the full admitted intervals. Placements are truncated.
            for core in info.get('top_occupants_by_cpu',()):
                if core['threads']:
                    busy.append(dict(core['threads'][0],cpu=core['cpu'],subject_tid=tid))
    # Only native binding intervals contribute to limit_saved_ns. Active caps and
    # temperature samples on their own cannot identify the origin of this loss.
    origins=set()
    if '限频' in amounts:
        for part in participants:
            if part['thread_id'] not in tids:
                continue
            frequency=part.get('frequency_supply') or {}
            if not frequency.get('limit_saved_ns'):
                continue
            intervals=frequency.get('limit_intervals') or ()
            origins.update(_ORIGINS.get(segment.get('limit_origin'),'未知') for segment in intervals)
            for segment in intervals:
                origin=_ORIGINS.get(segment.get('limit_origin'))
                if origin and segment.get('frequency_cap') and segment.get('domain_id') is not None:
                    caps.add(f"{origin} 调频域 {segment['domain_id']} 上限 {segment['frequency_cap']/1000:g} MHz")
            if not intervals:
                origins.add('未知')
        if not origins:
            origins.add('未知')
    return dict(caps=sorted(caps),busy=busy,dependency=dependency,
                origins=sorted(origins),measured=measured, amounts=amounts, details=sorted(details),
                frequency=supply.get('frequency_total_saved_ns'),cluster=supply.get('cluster_saved_ns'))


def add_sample(profile, sample):
    profile['frames']=profile.get('frames',0)+1
    profile['incomplete']=profile.get('incomplete',0)+int(not sample['measured'])
    profile.setdefault('affected',Counter()).update(sample['amounts'].keys())
    profile.setdefault('estimated_ns',Counter()).update(sample['amounts'])
    profile.setdefault('related',Counter()).update(sample['details'])
    if sample['frequency'] is not None and sample['cluster'] is not None:
        profile['comparable']=profile.get('comparable',0)+1
        profile['frequency']=profile.get('frequency',0)+sample['frequency']
        profile['cluster']=profile.get('cluster',0)+sample['cluster']
    profile.setdefault('origins',Counter()).update(sample['origins'])
    profile.setdefault('caps',Counter()).update(sample['caps'])
    if sample['dependency']:
        profile['dependency_frames']=profile.get('dependency_frames',0)+1
    if '核簇损失' in sample['amounts'] and not set(sample['details']).intersection(
            ('高算力核被占用','未迁至可用高算力核','绑核限制')):
        profile['unknown_cluster']=profile.get('unknown_cluster',0)+1


def _keep_examples(profile, key, entries):
    # These are representative observations, never a sum across traces or TIDs.
    if not entries:
        return
    retained=profile.setdefault(key,[])
    retained.extend(entries)
    if key=='occupants':
        retained.sort(key=lambda item:-item['occupied_ns'])
    del retained[3:]


def version_supply(facts, sources):
    """Roll up disjoint operations within the current platform. Keep application boundaries."""
    apps={}
    for ref,fact in facts.items():
        if fact.get('source')!='supply_breakdown':
            continue
        row=sources[fact['operation']]
        app=row['app_name']
        total,refs=apps.setdefault(app,({},[]))
        refs.append(ref)
        for key,value in fact['profile'].items():
            if key=='examples':
                continue
            if key in ('occupants','dependencies'):
                _keep_examples(total,key,value)
            elif isinstance(value,dict):
                total.setdefault(key,Counter()).update(value)
            else:
                total[key]=total.get(key,0)+value
    if apps:
        app,(profile,refs)=max(apps.items(),key=lambda item:sum(item[1][0]['estimated_ns'].values()))
        row=sources[facts[refs[0]]['operation']]
        label=(' / '.join(dict.fromkeys(x for x in (app,row['test_scene_name'],row['atom_scene_operation'])
                                        if x and x!='未提供操作')) if len(refs)==1 else f'{app} 的 {len(refs)} 项操作')
        focus={}
        if len(refs)>1 and profile.get('comparable')==profile['frames']:
            # Highlight a concentration only when a single operation accounts for a majority.
            for component in ('核簇损失','限频','提频慢'):
                losses={ref:facts[ref]['profile']['estimated_ns'].get(component,0) for ref in refs}
                lead=max(losses,key=losses.get)
                if 2*losses[lead]<=sum(losses.values()):
                    continue
                source=sources[facts[lead]['operation']]
                name=source['atom_scene_operation']
                if name=='未提供操作':
                    name=source['test_scene_name']
                elif name!=facts[lead]['operation']:
                    name=source['test_scene_name']+' / '+name
                focus[component]=name
        result=dict(refs=refs,text=f'在 {label}中，目标侧有 '+headline(profile,focus=focus))
        result['title']=issue_title(profile)
        if profile.get('comparable')==profile['frames'] and profile['cluster']!=profile['frequency']:
            result['detail']=(f"按目标侧供给不足的 {profile['frames']} 帧估算，核簇损失累计 "
                              f"{profile['cluster']/1e6:.2f} ms，频率损失累计 {profile['frequency']/1e6:.2f} ms。")
            if profile['related'].get('高算力核被占用'):
                result['detail']+='高算力核同期被占用，尚不能确定其中多少损失由占用造成。'
        return result


def includes_placement(profile, fact):
    category=fact.get('category')
    if fact.get('kind')!='preanalysis_root' or category not in _DETAILS or not category.startswith('cpu_'):
        return False
    if (fact.get('baseline') or {}).get('affected') not in (None,'0 帧'):
        return False
    return bool(profile.get('related',{}).get(_DETAILS[category]) or
                category=='cpu_not_migrated_to_higher_capacity' and profile.get('dependency_frames'))


def issue_title(profile):
    title='CPU 供给不足'
    if profile.get('comparable')==profile['frames'] and profile['cluster']!=profile['frequency']:
        title+='，以'+('核簇' if profile['cluster']>profile['frequency'] else '频率')+'损失为主'
        if profile['cluster']>profile['frequency']:
            related=profile.get('related',{})
            for key,label in [('高算力核被占用','高算力核被占用'),('未迁至可用高算力核','高算力核空闲却未迁入'),('绑核限制','受绑核限制')]:
                if related.get(key):
                    title+=f'，{related[key]} 帧{label}'
            if unknown:=profile.get('unknown_cluster'):
                title+=f'，{unknown} 帧选核原因未明'
        elif caps:=profile.get('origins'):
            title+='，触及'+'、'.join(caps)+'限频上限' if '未知' not in caps else '，部分限频来源未明'
    return title


def headline(profile, *, focus=None, evidence=None):
    """Keep the full observation for queries, separate examples for the report."""
    n=profile['frames']
    counts=profile['affected']
    related=profile['related']
    lead=f'{n} 帧出现 CPU 供给不足'
    if profile.get('comparable')==n and profile['cluster']!=profile['frequency']:
        cluster=profile['cluster']>profile['frequency']
        major='核簇' if cluster else '频率'
        minor='频率' if cluster else '核簇'
        first,second=sorted((profile['cluster'],profile['frequency']),reverse=True)
        if evidence is None:
            lead+=f'，以{major}损失为主'
        if evidence is not None:
            evidence.append(f'累计估算核簇损失 {profile["cluster"]/1e6:.2f} ms，频率损失 {profile["frequency"]/1e6:.2f} ms。')
        elif focus is None:
            lead+=f'（累计估算 {first/1e6:.2f} ms，{minor}损失 {second/1e6:.2f} ms）'
        elif cluster and '核簇损失' in focus:
            lead+=f'，优先查「{focus["核簇损失"]}」的跨簇调度'
    elif not counts:
        return lead+'，缺少有效分项，无法判断是频率还是选核问题。'
    else:
        lead+='，现有分项无法区分频率和核簇哪一项损失更大'
    details=[]
    if '核簇损失' in counts:
        if busy:=related.get('高算力核被占用'):
            detail=f'{busy} 帧在较低算力核运行时，允许迁入的更高算力核均被占用'
            occupants=profile.get('occupants',())
            if occupants:
                if evidence is not None:
                    evidence.extend(f"帧 {o['vsync']} · CPU {o['cpu']} · {o.get('thread_name') or '未命名线程'}"
                                    f"（TID {o['thread_id']}）重叠 {o['occupied_ns']/1e6:.3f} ms。" for o in occupants)
                    evidence.append('同期占用时长不能当作可节省时间。')
                elif focus is None:
                    detail+='。占用较长的现场包括'+'、'.join(
                        f"帧 {o['vsync']} 的 CPU {o['cpu']} 上 {o.get('thread_name') or '未命名线程'}"
                        f"（TID {o['thread_id']}，重叠 {o['occupied_ns']/1e6:.3f} ms）" for o in occupants)
                    detail+='。重叠时间不能当作可节省时间'
                else:
                    names=list(dict.fromkeys(o.get('thread_name') or f"TID {o['thread_id']}" for o in occupants))
                    if len(names)==1 and len(occupants)>1:
                        detail+=f"。重叠最长的 {len(occupants)} 次占用都来自名为 {names[0]} 的线程"
                    else:
                        detail+='。重叠较长的占用线程有 '+'、'.join(names)
            details.append(detail)
        for key in ('未迁至可用高算力核','绑核限制'):
            if related.get(key):
                details.append(f'{related[key]} 帧观察到'+('允许的高算力核空闲但线程未迁入' if key.startswith('未迁') else key))
        if missing:=profile.get('unknown_cluster'):
            details.append(f'{missing} 帧的参与线程缺少选核原因证据')
        if profile.get('dependency_frames'):
            detail=f"{profile['dependency_frames']} 帧的依赖线程有空闲高算力核可用却未迁入"
            if evidence is not None:
                evidence.append('未迁入的依赖线程包括'+'、'.join(f"帧 {ex['vsync']} 的 TID {ex['tid']}" for ex in profile['dependencies'])+'。')
            elif focus is None:
                detail+='（'+'、'.join(f"帧 {ex['vsync']} 的 TID {ex['tid']}" for ex in profile['dependencies'])+'）'
            details.append(detail+'，不能归到主线程')
    cluster_details=len(details)
    limits=counts.get('限频',0)
    if limits:
        origins=profile['origins']
        types=origins.keys()-{'未知'}
        if len(types)==1 and origins[next(iter(types))]==limits:
            limit=f'{limits} 帧有 {next(iter(types))} 限频记录'
        else:
            limit=f'{limits} 帧触及频率上限'
            for key in _ORIGINS.values():
                if origins.get(key):
                    limit+=f'，{origins[key]} 帧有 {key} 限频记录'
        if evidence is not None:
            evidence.append(f"限频损失累计估算 {profile['estimated_ns']['限频']/1e6:.2f} ms。")
        elif focus is None:
            limit+=f"（限频损失共计估算 {profile['estimated_ns']['限频']/1e6:.2f} ms）"
        if caps:=profile.get('caps'):
            ceilings='，'.join(f'{count} 帧触及 {name}' for name,count in
                sorted(caps.items(),key=lambda entry:-entry[1])[:3])
            if evidence is not None:
                evidence.append(ceilings+'。')
            elif focus is None:
                limit+='。'+ceilings
        if missing:=origins.get('未知'):
            limit+=f'。其中 {missing} 帧存在来源未确认的触顶区间'
        for key in ('温控上限','功耗上限'):
            if related.get(key):
                limit+=f'，{related[key]} 帧同期观察到{key}'
        if origins.get('IPA'):
            limit+='，IPA 的触发原因待核实'
        if focus and '限频' in focus:
            limit+=f'。限频损失主要集中在「{focus["限频"]}」'
        details.append(limit)
    if counts.get('提频慢'):
        ramp=f"{counts['提频慢']} 帧提频慢"
        if evidence is not None:
            evidence.append(f"提频慢估算损失 {profile['estimated_ns']['提频慢']/1e6:.2f} ms。")
        elif focus is None:
            ramp+=f"（估算损失 {profile['estimated_ns']['提频慢']/1e6:.2f} ms）"
        elif '提频慢' in focus and focus['提频慢']!=focus.get('限频'):
            ramp+=f'，主要集中在「{focus["提频慢"]}」'
        details.append(ramp)
    if counts.get('频率损失未归因'):
        unknown=profile['estimated_ns']['频率损失未归因']
        if evidence is not None:
            evidence.append(f'仍有 {unknown/1e6:.2f} ms 频率损失未查明原因。')
        elif focus is None:
            details.append(f'仍有 {unknown/1e6:.2f} ms 频率损失未查明原因')
        elif profile.get('comparable')==n and 2*unknown>profile['frequency']:
            details.append('超过一半的频率损失尚未查明原因')
        else:
            details.append('部分频率损失尚未查明原因')
    if profile['incomplete']:
        details.append(f"{profile['incomplete']} 帧分项不完整")
    if len(counts)>1 and details:
        details[-1]+='（分项帧数可重叠）'
    if evidence is not None and 0<cluster_details<len(details):
        details[cluster_details]='\n'+details[cluster_details]
    return '。'.join([lead,*details])+'。'


def collect_frame(groups, row, *, operation=None):
    """Index each saved jank observation once, never count an embedded baseline twice."""
    if row.get('metric_kind')!='jank' or row.get('count',1)<=0:
        return
    frame=(row.get('frame_card') or {}).get('target') or {}
    causes=frame.get('analysis_results') or ()
    if not any(c.get('root_cause_id')=='cpu_supply' for c in causes):
        return
    scope=row.get('scope') or {}
    layer=scope.get('application_environment') or scope.get('report_platform') or scope.get('platform') or '未知平台'
    key=(layer,row.get('side'),scope.get('application') or frame.get('app_name') or '未标注应用')
    group=groups.setdefault(key if operation is None else operation,{})
    analysis=frame.get('frame_analysis') or {}
    sample=supply_sample(analysis.get('supply') or {},causes,analysis.get('participants') or ())
    add_sample(group,sample)
    identity=dict(observation_id=row.get('observation_id'),vsync=frame.get('vsync_id'))
    _keep_examples(group,'occupants',[dict(o,**identity) for o in sample['busy']])
    _keep_examples(group,'dependencies',[dict(identity,tid=tid) for tid in sample['dependency']])
    if sample['amounts'].get('限频') and len(group.setdefault('examples',[]))<3:
        group['examples'].append(dict(observation_id=row['observation_id'],vsync=frame.get('vsync_id'),
                                      origins=sample['origins'],estimated_ns=sample['amounts']['限频']))


def report_lines(groups):
    for (layer,side,app),profile in groups.items():
        label={'target':'目标','baseline':'基线'}.get(side,'侧别未确认')
        text=f'{layer} · {label} · {app}　'+headline(profile)+'估算损失不等于实际收益。'
        if examples:=profile.get('examples'):
            text+=' 限频样例 '+ '、'.join(f'{ex["observation_id"]}（VSync {ex["vsync"]}）' for ex in examples)
        yield text


def operation_issue(profile):
    evidence=[]
    text='目标侧有 '+headline(profile,evidence=evidence)
    if example:=_limit_example(profile):
        evidence.append(example)
    return dict(title=issue_title(profile),text=text,sample_observations=evidence)


def _limit_example(profile):
    if examples:=profile.get('examples'):
        sample=examples[0]
        if sample['vsync'] is not None:
            return f"例如 VSync {sample['vsync']} 的限频损失估算为 {sample['estimated_ns']/1e6:.3f} ms。"
    return ''


def operation_fact(profile,pair_examples=None,comparison=None,independent=None):
    observation='目标侧有 '+headline(profile)+_limit_example(profile)
    paired={'independent_samples':independent} if independent else {}
    if comparison:
        delta=comparison['delta_ns']
        direction=(f"较基线累计增加 {delta/1e6:.3f} ms" if delta>0 else
                   f"较基线累计减少 {-delta/1e6:.3f} ms" if delta<0 else '与基线持平')
        title=issue_title(profile)
        paired.update(pair_summary=comparison,headline=title.replace('CPU 供给不足',
            f"CPU 供给不足，{comparison['pairs']} 对可比帧估算损失{direction}"))
    return dict(kind='measurement',source='supply_breakdown',scope='single_side',side='target',**paired,
                metric='供给不足',affected=f"{profile['frames']} 帧",components=list(profile['affected']),profile=profile,
                caliber='目标侧已保存丢帧中的供给不足，估算分项有重叠',
                observation=observation,**(dict(pair_examples=pair_examples) if pair_examples else {}))
