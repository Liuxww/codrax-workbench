"""Present native dependency measurements without recomputing or repartitioning waits."""
from __future__ import annotations

_NAMES = dict(load='高负载', frequency_ramp='提频慢', priority_inversion='优先级反转',
              migration_opportunity='未迁大核', higher_capacity_busy='高算力核被占用',
              io_wait='IO阻塞', active_sleep='主动休眠', wakeup_unobserved='未观测到下层唤醒',
              relation_only='阻塞线程根因待确认', cpu_competition='CPU 竞争', thermal_limit='温控限频',
              ipa_limit='IPA 限频', other_limit='限频', power_limit='功耗限频',
              frequency_unknown='频率损失来源待确认', lower_capacity='核簇供给不足',
              unknown_priority='优先级未知', idle_wait='空闲 CPU 未调度',
              affinity_wait='CPU 亲和性限制', ready_unknown='调度原因待确认',
              cpu_quota='CPU 配额限制', affinity_capacity='CPU 亲和性限制')
_ROLES = dict(main='主线程', render='渲染线程', rs_main='RS 主线程', rs_render='RS 渲染线程')


def waiter_label(row):
    if row.get('business_grouped'):
        return _ROLES[row['role']]
    return row.get('display_waiter') or row.get('waiter') or _ROLES.get(row['role'], row['role'])


def _part(row, part, us):
    label = _NAMES.get(part, '原因待确认')
    text = f'{label} {us/1000:.3f} ms'
    if part == 'priority_inversion' and row.get('priority_pairs'):
        pairs = row['priority_pairs']
        pair = next((p for p in pairs if p.get('blocker_tid') == row.get('representative_tid')), pairs[0])
        text += f'（阻塞线程优先级 {pair["blocker_priority"]}，主线程优先级 {pair["main_priority"]}）'
    if part == 'load' and row.get('other_functions'):
        fn = row['other_functions'][0]
        text += f'（{fn["function_name"]} 排他 Running {fn["running_time"]:.3f} ms）'
    if part == 'io_wait':
        paths = [item['file'] for item in row.get('io_objects', ()) if item.get('file')]
        if paths:
            text += '（' + '、'.join(paths[:2]) + '）'
    if part == 'higher_capacity_busy':
        peers = [t for g in row.get('occupant_groups', ()) if g.get('thread_id') == row['thread_id']
                 for cpu in g['top_occupants_by_cpu'] for t in cpu['threads']]
        if peers:
            peer = max(peers, key=lambda t: t['occupied_ns'])
            text += f'（重叠最多 {peer["thread_name"]}，TID {peer["thread_id"]}）'
    return text


def wait_increases(delta):
    """Explain a rolled-up net wait using positive exclusive worker changes."""
    result = {}
    for group, rows in delta.get('wait_rows', {}).items():
        lines = []
        for r in sorted(rows, key=lambda item: -item['impact_us']):
            if r['impact_us'] <= 0:
                break
            part = r['part'].removeprefix('blocker_')
            if part not in _NAMES:
                continue
            waiter = waiter_label(r)
            worker = r.get('display_thread_name') or r['thread_name']
            amounts = (f"目标 {r['target_us']/1000:.3f} ms，基线 {r['baseline_us']/1000:.3f} ms")
            change = '新增' if r['baseline_us']==0 else '增加'
            evidence = {k[7:]:v for k,v in r.items() if k.startswith('target_')}
            detail = _part(dict(r, **evidence),part,r['impact_us'])
            reason = detail.replace(_NAMES[part]+' ', _NAMES[part]+change+' ', 1)
            lines.append(dict(title=f'{waiter}被{worker}阻塞，{reason}', text=amounts, impact_us=r['impact_us'],
                              thread_name=worker, mechanism=_NAMES[part],
                              target_us=r['target_us'], baseline_us=r['baseline_us']))
        if lines:
            result[group] = lines
    return result


def blocking_evidence(target, delta, baseline):
    """Use the native entry leader and exact lock key. Never join workers by TID across traces."""
    result = []
    paired = delta.get('status') == 'measured'
    for group in ('sleep', 'd'):
        ranked = target.get('entry_blockers', {}).get(group)
        if not ranked:
            continue
        leader = ranked[0]
        def same_worker(r):
            return not r.get('members') and not r.get('baseline_members') and all(
                r.get(k) == leader.get(k) for k in ('thread_id','incarnation','waiting_thread_id'))
        parts = [member for r in target.get('wait_rows', {}).get(group, ())
                 for member in r.get('members', (r,)) if same_worker(member)]
        if not parts or not leader.get('thread_name'):
            continue
        parts.sort(key=lambda r: -r['impact_us'])
        first = parts[0]
        who = (first.get('waiter') or _ROLES.get(first['role'], first['role'])) + '被' + leader['thread_name'] + '阻塞'
        title = who + '，' + _NAMES.get(first['part'][8:], '原因待确认')
        text = f'{who}（TID {leader["thread_id"]}），自身累计贡献 {leader["exclusive_us"]/1000:.3f} ms'
        text += '，其中' + '、'.join(_part(r, r['part'][8:], r['impact_us']) for r in parts[:5]) + '。'
        changes = []
        if paired:
            # Only native matched rows carry signed, identity-resolved changes.
            changes = [r for r in delta.get('wait_rows', {}).get(group, ())
                       if same_worker(r) and r['impact_us'] > 0]
            if changes:
                changes.sort(key=lambda r: -r['impact_us'])
                text += '该线程贡献增加项为' + '、'.join(
                    f'{_NAMES.get(r["part"][8:], "原因待确认")} {r["baseline_us"]/1000:.3f} → '
                    f'{r["target_us"]/1000:.3f} ms（+{r["impact_us"]/1000:.3f} ms）' for r in changes[:3]) + '。'
            else:
                text += ('两帧分析窗口不同，' if delta.get('window_basis_changed') else '') + '未核实该线程的同口径增量。'
        matched = [r['impact_us'] for r in delta.get('wait_rows', {}).get(group, ())
                   if paired and same_worker(r) and r['part']==first['part']]
        result.append(dict(group=group, role=first['role'], thread_id=leader['thread_id'],
                           mechanism_delta_us=sum(matched) if matched else None,
                           thread_name=leader['thread_name'], process_name=first.get('process_name'),
                           part=first['part'], mechanism_us=first['impact_us'],
                           compared=paired and bool(changes), title=title, text=text))
    if not target.get('lock_groups'):
        return result
    def key(r):
        return r['role'], tuple(r['lock_group'])
    changes = {key(r):r for r in delta.get('lock_changes', ())}
    prior = {key(r):r for r in baseline.get('lock_groups', ())}
    # A guest marker can use a different TID namespace from the scheduler.
    owners = {}
    if target.get('platform') in ('android','aosp','harmony','openharmony'):
        for wait in target.get('waits', ()):
            if wait.get('lock_group'):
                owners.setdefault((wait['thread_id'],tuple(wait['lock_group'])),set()).add(wait.get('reported_owner_tid'))
    for lock in target['lock_groups']:
        worker = lock.get('leader')
        if not worker or not worker.get('thread_name'):
            continue
        label = _ROLES.get(lock['role'], lock['role']) + '等待' + lock['title'].removesuffix('锁竞争') + '锁'
        owner = owners.get((lock.get('thread_id'),tuple(lock['lock_group']))) == {worker['thread_id']}
        relation = '持锁线程' if owner else '关联线程'
        title = label + '，'+relation+' ' + worker['thread_name'] + ' ' + _NAMES.get(worker['mechanism'], '原因待确认')
        change = changes.get(key(lock))
        text = label
        if change:
            text += (f'，同锁点账本 {change["baseline_us"]/1000:.3f} → {change["target_us"]/1000:.3f} ms'
                     f'（{change["delta_us"]/1000:+.3f} ms）')
        else:
            text += f'，目标侧 {lock["duration_us"]/1000:.3f} ms'
        for side, record in (('目标',lock), ('基线',prior.get(key(lock)))):
            peer = (record or {}).get('leader')
            if not peer or not peer.get('thread_name'):
                continue
            text += (f'。{side}侧最大贡献关联线程 {peer["thread_name"]}（TID {peer["thread_id"]}）'
                     f'自身贡献 {peer["contribution_us"]/1000:.3f} ms，其中' +
                     _part(dict(peer, occupant_groups=record.get('occupant_groups', ())),
                           peer['mechanism'], peer['mechanism_us']))
        text += '。Trace 标注的持锁线程与目标侧关联线程一致。' if owner else '。关联线程不一定是持锁者。'
        result.append(dict(group='lock', role=lock['role'], lock_group=lock['lock_group'],
                           reported_owner=owner,
                           thread_name=worker['thread_name'], part=worker['mechanism'],
                           mechanism_us=worker['mechanism_us'],
                           delta_us=change['delta_us'] if change else 0, title=title, text=text))
    return result


def lock_populations(key, observations, shared):
    """Refine a lock by recurring leaders without charging a lock interval twice."""
    from collections import defaultdict

    def leader(frame):
        return next((w for w in frame['frame_attribution_difference'].get('blocking_evidence', ())
                     if w['group']=='lock' and (w['role'],*w['lock_group'])==key[1:]), None)

    patterns = defaultdict(list)
    evidence = {}
    increases = {}
    for issue, frame in observations:
        oid = frame['observation_id']
        peer = leader(frame)
        if peer:
            evidence[oid] = peer
        extra = issue['target_us']-issue['baseline_us']
        if extra <= 0:
            continue
        increases[oid] = extra
        if not peer:
            continue
        name, part = peer['thread_name'],peer['part']
        patterns[name,None].append(frame)
        if part in _NAMES and not _NAMES[part].endswith(('待确认','未知')):
            patterns[name,part].append(frame)
            patterns[None,part].append(frame)

    # Prefer a concrete thread + mechanism. A repeated pattern must cover at least
    # half of the affected frames or half the positive wait increase at this lock.
    candidates = []
    total = sum(increases.values())
    for pattern, frames in patterns.items():
        if len({f['execution_id'] for f in frames if f.get('execution_id')}) < 2:
            continue
        ids = {f['observation_id'] for f in frames}
        amount = sum(increases[i] for i in ids)
        if 2*len(ids)>=len(increases) or 2*amount>=total:
            candidates.append((pattern, ids, amount))
    selected = []
    covered = set()
    for pattern, ids, _ in sorted(candidates, key=lambda c:(None in c[0],-len(c[1]),-c[2])):
        if not covered.intersection(ids):
            selected.append(pattern)
            covered.update(ids)

    def partition(peer):
        if peer:
            for name, part in selected:
                if (not name or name==peer['thread_name']) and (not part or part==peer['part']):
                    return name,part
        return None

    if not selected:
        yield observations,shared,{}
        return
    for name,part in selected:
        members = [(r,f) for r,f in observations if partition(evidence.get(f['observation_id']))==(name,part)]
        others = [(r,f) for r,f in shared if partition(leader(f))==(name,part)]
        peers = [evidence[f['observation_id']] for r,f in members if f['observation_id'] in increases]
        relation = '持锁线程' if all(w.get('reported_owner') for w in peers) else '关联线程'
        label = ' '.join(x for x in (relation,name,_NAMES.get(part)) if x)
        remaining = [w for oid,w in evidence.items() if oid in increases and oid not in covered]
        yield members,others,dict(lock_pattern=label,lock_frames=len(increases),lock_increase_us=total,
                                  other_leaders=lock_notes(remaining),
                                  unresolved_lock_frames=sum(i not in evidence for i in increases))


def lock_notes(peers):
    """Report the measured leader mechanism separately from the lock wait delta."""
    from collections import Counter
    counts, amounts = Counter(), Counter()
    for peer in peers:
        label = '持锁线程' if peer.get('reported_owner') else '关联线程'
        key = f"{label} {peer['thread_name']} {_NAMES.get(peer['part'],'原因待确认')}"
        counts[key] += 1
        amounts[key] += peer['mechanism_us']
    return '、'.join(f'{key}（{counts[key]} 帧，共 {amounts[key]/1000:.3f} ms）'
                    for key in sorted(counts,key=lambda k:(-counts[k],-amounts[k]))[:3])


def attach_wait_evidence(facts, evidence):
    """Bind only a matching observation, wait type, waiter role and, where known, object."""
    frames = {f['observation_id']:f for f in (evidence.get('frame_count_balance') or {}).get('target_frames', ())
              if not f.get('excluded') and f.get('frame_attribution_difference')}
    if not frames:
        return
    waits = {(p['target_frame'], w['group']):w for p in evidence.get('preanalysis_pair_differences', ())
             for w in p.get('wait_measurements', ())}
    for fact in facts:
        pair = fact.get('pair_summary') or fact
        identity = pair.get('target_frame')
        frame = frames.get(identity)
        if not frame or (pair.get('baseline_frame') and pair['baseline_frame'] != frame.get('baseline_observation_id')):
            continue
        wait = waits.get((identity, fact.get('root_group_ref')))
        primary = fact.get('primary') or {}
        group = wait['kind'] if wait else primary.get('state') or fact.get('state')
        if group not in ('sleep', 'd', 'lock'):
            continue
        delta = frame['frame_attribution_difference']
        role = 'main' if wait else primary.get('thread_role') or fact.get('thread_role')
        options = [r for r in delta.get('blocking_evidence', ()) if r['group'] == group
                   and (not role or role == r['role'])]
        if group == 'lock':
            options = [r for r in options if wait and r['lock_group'] == wait.get('lock')]
        elif wait:
            options = [r for r in options if r['thread_id'] == wait.get('tid')]
        if len(options) != 1:
            continue
        detail = options[0]
        prefix = f'目标 VSync {frame["target"]}'
        if frame.get('baseline') is not None:
            prefix += f' 对基线 {frame["baseline"]}'
        else:
            prefix += '（未匹配基线，按新增记账）'
        if group != 'lock':
            label = 'Sleep' if group == 'sleep' else 'D 状态'
            prefix += f'，整帧{label}阻塞净差 {delta["totals_us"][group]/1000:+.3f} ms'
        fact['blocking_detail'] = dict(title=detail['title'], text=prefix+'。'+detail['text'])
        # Recurrence refers to the same observed role and mechanism, not a
        # cross-capture TID match. The group total never becomes a worker delta.
        def matches(r):
            if r['group'] != group or r['role'] != detail['role']:
                return False
            if group == 'lock':
                return r['lock_group'] == detail['lock_group'] and r.get('delta_us',0)>0
            return (r['thread_name'], r['process_name'], r['part']) == (
                detail['thread_name'], detail['process_name'], detail['part'])
        sample = [f for f in frames.values() if (f['status'], f.get('platform'), f.get('domain')) ==
                  (frame['status'], frame.get('platform'), frame.get('domain'))]
        matches_by_frame = [(f,r) for f in sample for r in f['frame_attribution_difference'].get('blocking_evidence', ())
                            if matches(r)]
        if matches_by_frame:
            scope = {'normal':'新增丢帧（基线正常）','jank':'双方丢帧','unmatched':'新增丢帧（未匹配）'}[frame['status']]
            occurrences = len({f['execution_id'] for f,_ in matches_by_frame if f.get('execution_id')})
            repeat = f'，涉及 {occurrences} 次执行' if occurrences else ''
            count = len(matches_by_frame)
            what = '同锁点等待增加' if group=='lock' else '该同名线程的自身阻塞贡献最大'
            line = f'{scope}中，{len(sample)} 帧有 {count} 帧{what}{repeat}。'
            if count == 1:
                line += '仅见于单帧。'
            if group == 'lock':
                peers = dict.fromkeys(r['title'].partition('，')[2] for _,r in matches_by_frame)
                line += '各帧的主要关联线程和耗时类型包括' + '、'.join(list(peers)[:3]) + '。'
                if len(peers)>1:
                    fact['blocking_detail']['pattern_title'] = detail['title'].partition('，')[0] + '耗时增加'
            else:
                mean = sum(r['mechanism_us'] for _,r in matches_by_frame)/count
                line += f'在这些目标帧中，{detail["thread_name"]}的{_NAMES.get(detail["part"][8:], "待确认")}贡献帧均 {mean/1000:.3f} ms。'
                if any(not r['compared'] for _,r in matches_by_frame):
                    line += '缺少同口径对端量测，不能将目标侧贡献全额算作线程增量。'
            # Quantify only an identified mechanism. A wait leader is not proof
            # that the whole change in Sleep or D was caused by that worker.
            if group == 'lock':
                changes = {f['observation_id']:us for f in sample
                           for kind, role, *key, us in f['frame_attribution_difference'].get('issue_deltas', ())
                           if kind=='lock' and role==detail['role'] and key==detail['lock_group']}
                name = detail['title'].partition('，')[0]
            else:
                changes = {f['observation_id']:r['mechanism_delta_us'] for f,r in matches_by_frame
                           if r.get('mechanism_delta_us') is not None}
                name = detail['title']
            increased = sum(us>0 for us in changes.values())
            net = sum(changes.values())
            if net > 0:
                from .operation_behavior_report import mean_impact
                if group=='lock':
                    impact = f'等待时间帧均净增加 {mean_impact(net,len(sample))[1:]} ms'
                else:
                    impact = f'同线程可比样本中影响时长净增加 {net/1000:.3f} ms'
                fact['blocking_detail']['pattern_title'] = f'{name}，{impact}，影响 {increased} 个丢帧'
            elif group!='lock':
                group_changes = [f['frame_attribution_difference']['totals_us'][group] for f,_ in matches_by_frame]
                label = 'Sleep' if group=='sleep' else 'D 状态'
                longer = [us for us in group_changes if us>0]
                if longer:
                    fact['blocking_detail']['pattern_title'] = (
                        f'{detail["title"].partition("，")[0]}的样本中，{len(longer)} 帧整帧 '
                        f'{label} 阻塞合计增加 {sum(longer)/1000:.3f} ms')
                    line += '整帧增量包含其他等待，不能全额归给该线程。'
                else:
                    fact['blocking_detail']['pattern_title'] = (
                        f'{detail["title"]}，涉及 {count} 个丢帧，同线程增量未核实')
            fact['blocking_detail']['pattern'] = line
        if pair.get('wait_title'):
            # Keep point-specific observations in the original investigation.
            # Do not mix its thresholded wait with the full lock ledger.
            fact['pair_summary'] = dict(pair, wait_title=detail['title'], observation=fact['blocking_detail']['text'])
            fact['headline'] = detail['title']


def present_wait_evidence(summary, facts, *, version=False):
    """Keep the cross-frame finding in the body and a cited example in evidence."""
    for item in summary['items']:
        # Issue comparisons carry a short label, not a measured wait sample.
        details = [facts[r] for r in item['refs'] if isinstance(facts[r].get('blocking_detail'), dict)]
        if not details:
            continue
        first = details[0]['blocking_detail']
        samples = dict.fromkeys((f['operation']+'，' if version else '')+f['blocking_detail']['text'] for f in details)
        if version:
            item['text'] += '\n' + next(iter(samples))
        else:
            item['sample_observations'] = list(dict.fromkeys([*item.get('sample_observations', ()), *samples]))
        if facts[item['refs'][0]] is not details[0]:
            continue
        # Keep the writer's cross-frame pattern. A single illustrative wait is
        # not itself the operation-wide effect.
        if len(samples) == 1 and not version:
            item['title'] = first.get('pattern_title', first['title'])
            if first.get('pattern'):
                item['text'] = first['pattern']
                item.pop('chart_explanation',None)
                item['claim'] = 'measurement'
        if first.get('pattern') and set(item['refs']).intersection(summary['overview']['refs']):
            import re
            summary['overview'] = dict(summary['overview'], text=re.sub(
                r'[^。]*(?:阻塞对象未定位|未定位[^。]*阻塞对象)[^。]*。', lambda _: first.get('pattern_title', first['title'])+'。',
                summary['overview']['text'], count=1))
