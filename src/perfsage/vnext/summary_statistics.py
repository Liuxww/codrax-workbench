"""Saved-fact report projections using the existing native integer projector."""
from decimal import Decimal,InvalidOperation
from ..analysis.decision_kernel import project_counts
from .contracts import stable_id

LOCK_OWNER_SOURCES = ('contention_payload', 'ns_span_derivation')


def cause_ref(cause):
    return stable_id('summary-cause',tuple(cause.get(key) for key in (
        'root_cause_id','root_cause','function','primary_function','resource_name',
        'thread_name','impact_caliber','impact_kind','causal_qualifier','status')))


def root_group_ref(cause):
    """Reuse the saved native type, retaining concrete function-load identity."""
    kind=cause.get('root_cause_id')
    name=cause.get('root_cause') or '原因未明确'
    subject=(cause.get('function') or cause.get('primary_function') or (cause.get('function_detail') or {}).get('name') or name) if not kind or kind=='function_load' else None
    return stable_id('summary-root-group',(kind or name,subject))


def displayed_root(cause,keys):
    """Match only kinds with a stable identity in the card's displayed rows."""
    kind=cause.get('root_cause_id')
    if kind=='function_load':
        point=cause.get('function') or cause.get('primary_function') or (cause.get('function_detail') or {}).get('name')
        return any(key[0]=='load' and key[-1]==point for key in keys)
    if cause.get('lock_group'):
        return any(key[0]=='lock' and key[2:]==cause['lock_group'] for key in keys)
    group={'cpu_supply':'supply','io_blocking':'io'}.get(kind)
    return not group or any(key[0]==group for key in keys)


def saved_impact_ns(cause):
    value=cause.get('impact_duration_ns')
    if value is None and type(cause.get('impact_duration_ms')) in (int,float):
        try:
            scaled=Decimal(str(cause['impact_duration_ms']))*1_000_000
            if scaled.is_finite() and 0<=scaled<=2**63-1 and scaled==scaled.to_integral_value():value=int(scaled)
        except InvalidOperation:pass
    return value if type(value) is int and value>=0 else None


def evidence_scope(row):
    frame=row.get('frame_metrics') or {}
    baseline=row.get('baseline') or {}
    def identity(value):
        if type(value) is int and value>=0:return value
        if isinstance(value,str) and value.isdigit():return value
        return None
    return dict(side=row.get('side'),vsync_id=identity(frame.get('vsync_id')),trace_name=row.get('trace_name'),
        baseline_vsync_id=identity(baseline.get('vsync_id')),baseline_trace_name=baseline.get('trace_name'))


def evidence_label(scope):
    side='基线' if scope.get('side')=='baseline' else '目标'
    value=scope.get('vsync_id')
    label=side+' Vsync ID '+(str(value) if value is not None else '未提供')
    if scope.get('trace_name'):label+=' · Trace '+str(scope['trace_name'])
    if scope.get('baseline_vsync_id') is not None:
        label+=' ↔ 基线 Vsync ID '+str(scope['baseline_vsync_id'])
        if scope.get('baseline_trace_name'):label+=' · Trace '+str(scope['baseline_trace_name'])
    return label


def _project(rows,groups):
    if not rows:return [0]*(groups*3)
    if not groups:return []
    result=project_counts(rows,groups,2)
    if result is None:raise RuntimeError('summary statistics native integer projection unavailable')
    return result


def version_issue_counts(bound, sources):
    """Count the same saved group in the cited apps, including baseline-only observations."""
    groups = set()
    cited = set()
    for fact in bound:
        group = fact.get('root_group_ref')
        if fact.get('source') == 'supply_breakdown':
            group = root_group_ref(dict(root_cause_id='cpu_supply'))
        if group:
            groups.add(group)
            cited.add(fact['operation'])
    # Other measurements can illustrate the issue, but cannot add a second population.
    if len(groups) != 1 or cited != {f['operation'] for f in bound}:
        return {}
    apps = {sources[label].get('app_name') for label in cited}
    counts = {}
    for label, row in sources.items():
        if label not in cited and (not row.get('app_name') or row['app_name'] not in apps):
            continue
        saved = ((row.get('operation_statistics') or {}).get('retained_statistics')
                 or (row.get('operation_evidence') or {}).get('preanalysis_statistics') or ())
        stats = next((g['statistics'] for g in saved if g.get('root_group_ref') in groups), None)
        if not stats or stats['target_frames'] is None:
            if label in cited:
                return {}
            continue
        base = stats.get('baseline_comparison') or {}
        counts[label] = (stats['target_frames'], base.get('target_frames')
                         if base.get('root_facts_complete', True) else None)
    return counts


def version_issue_population(counts):
    """Project already deduplicated operation populations once, never per citation."""
    rows = [(0, i, target, base or 0, target - (base or 0))
            for i, (target, base) in enumerate(counts.values())]
    target, baseline, delta = map(int, _project(rows, 1)[:3])
    if any(base is None for _, base in counts.values()):
        return f'目标 {target} 帧，基线证据不全', None, None
    change = f'净增 {delta} 帧' if delta > 0 else f'净减 {-delta} 帧' if delta < 0 else '持平'
    return f'目标 {target} 帧，基线 {baseline} 帧，{change}', delta, baseline


def version_issue_total(counts):
    return version_issue_population(counts)[0]


def version_pair_totals(bound):
    """Combine signed measurements once per operation. Separate positive contributions never enter this sum."""
    measured = {}
    for fact in bound:
        sample = fact.get('pair_summary') or {}
        if 'delta_ns' not in sample or not sample.get('metric'):
            continue
        label = fact['operation']
        if measured.setdefault(label, sample) != sample:
            return None
    if len({s['metric'] for s in measured.values()}) != 1:
        return None
    rows = [(0, i, s['delta_ns'], s.get('call_delta', 0), s['pairs'])
            for i, s in enumerate(measured.values())]
    delta, calls, pairs = map(int, _project(rows, 1)[:3])
    return dict(metric=next(iter(measured.values()))['metric'], delta_ns=delta, pairs=pairs,
                calls=calls if all('call_delta' in s for s in measured.values()) else None,
                operations=len(measured))


def version_positive_contribution(bound, sources):
    """Recover only the saved positive contributions behind each cited operation measurement."""
    from .operation_ledger import contribution_key
    by_operation = {f['operation']: f for f in bound}
    measured = {}
    frames = set()
    keys = set()
    for label, fact in by_operation.items():
        evidence = (sources.get(label) or {}).get('operation_evidence') or {}
        pairs = evidence.get('preanalysis_pair_differences', ())
        key = next((contribution_key(p) for p in pairs if p.get('metric') == fact['metric']
                    and p.get('function') == fact.get('function') and p.get('state') == fact.get('state')
                    and p['target_frame'] == fact.get('target_frame') and p['baseline_frame'] == fact.get('baseline_frame')), None)
        if not key:
            return None
        keys.add(key)
        for pair in pairs:
            if contribution_key(pair) == key and pair['delta_ns'] > 0:
                target = label, pair['target_frame']
                frames.add(target)
                measured.setdefault((target, pair['baseline_frame']), pair['delta_ns'])
    if len(keys) != 1 or not measured:
        return None
    total = _project([(0, i, ns, 0, 0) for i, ns in enumerate(measured.values())], 1)
    return len(frames), int(total[0])


def frame_totals(rows, check):
    """Native totals for saved primary records, including unavailable sources."""
    statistics=SavedStatistics(check)
    for row in rows:check();statistics.add(row)
    frames={frame['index']:frame for frame in statistics.frames.values()}
    encoded=[]
    for row in rows:
        check();index=statistics.observations.get(row.get('observation_id'))
        if index is None:continue
        frame=frames[index];target=frame['side']=='target';count=frame['count']
        encoded.append((0,index,count if target else 0,0 if target else count,count if target else -count))
    values=_project(encoded,1)
    return dict(target_frames=int(values[0]),baseline_frames=int(values[1]),frame_delta=int(values[2]))


def execution_coverage(rows, sources, check):
    """Project saved counts by declared execution; never infer causal matching.

    SavedStatistics owns physical identities and count validation. The existing
    native projector performs all deduplication and integer aggregation.
    """
    sources={source['source_id']:source for source in sources}
    statistics=SavedStatistics(check)
    for row in rows:
        check();statistics.add(row)
    frames={frame['index']:frame for frame in statistics.frames.values()}
    groups={};presence={};unknown=[]
    def key(source):
        case,execution=source.get('test_case_name'),source.get('test_case_execution_id')
        if not case or not execution:
            unknown.append(source['source_id'])
            return ('unknown',source['side'],source['source_id'])
        return (case,execution)
    identities={}
    for source in sources.values():
        check();identity=key(source);identities[source['source_id']]=identity
        groups.setdefault(identity,len(groups));presence.setdefault(identity,set()).add(source['side'])
    projected=[];unmapped=False
    for row in rows:
        check();index=statistics.observations.get(row.get('observation_id'))
        if index is None:continue
        identity=identities.get(row.get('source_id'))
        if identity is None:unmapped=True;continue
        frame=frames[index];target=frame['side']=='target';count=frame['count']
        projected.append((groups[identity],index,count if target else 0,0 if target else count,count if target else -count))
    values=_project(projected,len(groups))
    categories={'common':0,'target_only':1,'baseline_only':2};combined=[];executions=[]
    for identity,index in groups.items():
        sides=presence[identity]
        category='common' if sides=={'target','baseline'} else 'target_only' if sides=={'target'} else 'baseline_only'
        a,b,c=map(int,values[index*3:index*3+3]);combined.append((categories[category],index,a,b,c))
        executions.append(dict(test_case=identity[0],execution_id=identity[-1],category=category,
            target_execution_present='target' in sides,baseline_execution_present='baseline' in sides,
            target_frames=a,baseline_frames=b,frame_delta=c))
    totals=_project(combined,3)
    overall=_project([(0,index,a,b,c) for _,index,a,b,c in combined],1)
    summary={name:dict(executions=len([row for row in executions if row['category']==name]),
        target_frames=int(totals[index*3]),baseline_frames=int(totals[index*3+1]),frame_delta=int(totals[index*3+2]))
        for name,index in categories.items()}
    complete=not unknown and not unmapped
    return dict(schema='saved-execution-count-projection/1',summary=summary,executions=executions,
        totals=dict(target_frames=int(overall[0]),baseline_frames=int(overall[1]),frame_delta=int(overall[2])),
        declared_execution_identity_complete=complete,
        scope='Saved jank counts grouped by declared case/execution identity. Missing execution is not a normal baseline. Count equality does not prove equal frame cost or code behavior.')


class SavedStatistics:
    """Index saved root memberships; do not choose roots or infer impacts."""
    def __init__(self,check=lambda:None):
        self.frames={};self.roots={};self.groups={};self.known={};self.observations={};self.baseline_observed=False;self.check=check
        self.wait_threads={}
        self.expected_baseline_count=None;self.unidentified_baseline=False

    def set_baseline_scope(self,operation):
        count=operation.get('baseline_count')
        if type(count) is int and count>=0:
            self.expected_baseline_count=count;self.baseline_observed=True

    def baseline_coverage(self):
        rows=[(0,frame['index'],frame['count'],0 if frame.get('has_root_facts') else frame['count'],0)
              for frame in self.frames.values() if frame['side']=='baseline']
        values=_project(rows,1) if rows else (0,0,0)
        observed,missing=int(values[0]),int(values[1])
        complete=not missing and (self.expected_baseline_count is None or observed==self.expected_baseline_count)
        if self.unidentified_baseline and not (self.expected_baseline_count and complete):complete=False
        return dict(expected_frames=self.expected_baseline_count,observed_frames=observed,
            missing_root_frames=missing,complete=bool(complete))

    def add(self,row):
        identity=row.get('observation_id')
        if not identity:return
        self.known[identity]=dict(evidence_scope(row),**{key:row[key] for key in
            ('source_id','start_ns','end_ns') if key in row})
        side=row.get('side')
        if side not in ('target','baseline'):return
        baseline=row.get('baseline') or {}
        if side=='target' and (row.get('comparison') or {}).get('matched') is True and baseline.get('frame_status')=='jank':
            self.baseline_observed=True
            identity_fields=('observation_id','source_id','thread_id','start_ns','end_ns')
            if all(baseline.get(key) is not None for key in identity_fields):
                self.add(dict({key:baseline[key] for key in identity_fields},side='baseline',metric_kind='jank_reference',
                    count=baseline.get('count',1),conclusions=baseline.get('analysis_results') or [],
                    frame_metrics=dict(vsync_id=baseline.get('vsync_id')),trace_name=baseline.get('trace_name')))
            else:self.unidentified_baseline=True
        if side=='baseline':self.baseline_observed=True
        if row.get('metric_kind') not in ('jank','jank_reference'):return
        count=row.get('count',1)
        if type(count) is not int or count<0:raise ValueError('summary saved frame count must be a nonnegative integer')
        if not count:return
        physical=(side,row.get('source_id'),row.get('thread_id'),row.get('start_ns'),row.get('end_ns'))
        if any(value is None for value in physical):physical=(side,'saved_observation',identity)
        matched=(row.get('comparison') or {}).get('matched')
        frame=self.frames.setdefault(physical,dict(index=len(self.frames),count=count,side=side,matched=matched))
        self.observations[identity]=frame['index']
        if frame['count']!=count:raise ValueError('summary duplicate frame has conflicting saved count')
        from ..analysis.explanations import is_unresolved_placeholder
        causes=row.get('conclusions') or []
        available=bool(causes) and all(cause.get('root_cause_id') not in (None,'','unknown')
            and not is_unresolved_placeholder(cause.get('root_cause'))
            and (cause.get('root_cause_id')!='function_load' or bool(cause.get('function') or cause.get('primary_function')
                 or (cause.get('function_detail') or {}).get('name'))) for cause in causes)
        frame['has_root_facts']=frame.get('has_root_facts',False) or available
        for cause in row.get('conclusions') or []:
            ref=cause_ref(cause)
            group=root_group_ref(cause)
            root=self.roots.setdefault(ref,dict(ref=ref,group_ref=group,name=cause.get('root_cause') or '原因未明确',
                root_cause_id=cause.get('root_cause_id'),
                function=cause.get('function') or cause.get('primary_function'),
                caliber=cause.get('impact_caliber') or '保存的影响时长（口径未注明）',
                comparable=bool(cause.get('impact_caliber')),
                status=cause.get('status'),qualifier=cause.get('causal_qualifier'),members={}))
            self.groups.setdefault(group,{})[ref]=None
            impact=saved_impact_ns(cause)
            if cause.get('impact_kind') in ('estimated','upper_bound') or cause.get('impact_admission') in ('not_quantified','frequency_source_model'):
                impact=None
            if type(impact) is not int or impact<0 or count!=1:impact=None
            member=root['members'].setdefault(frame['index'],dict(frame,impact_ns=impact))
            if side=='target' and 'displayed' in cause:
                member['displayed']=cause['displayed']
            if cause.get('io_objects') and 'io_objects' not in member:
                member['io_objects']=cause['io_objects']
            if side=='target' and (cause.get('lock_peers') or cause.get('saved_sleep_dependency')):
                peers=self.wait_threads.setdefault(group,{})
                scope=row.get('scope') or {}
                for peer in cause.get('lock_peers',()):
                    source=peer.get('owner_source')
                    if source in LOCK_OWNER_SOURCES:
                        role='持锁线程'
                    elif source=='wakeup_edge':
                        role='唤醒关联线程'
                    else:
                        continue
                    peers[frame['index'],role,peer['thread_id'],peer.get('owner_tid_raw')]=(peer,identity,scope)
                dep=cause.get('saved_sleep_dependency')
                if dep and dep.get('blocker_name') and dep.get('observed_wait_ns'):
                    peers[frame['index'],'依赖线程',dep.get('blocker_tid'),None]=(dict(thread_name=dep['blocker_name']),identity,scope)

    def group_refs(self,refs):
        """Expand one saved type across all target frames, including non-TOP1 roots."""
        groups={self.roots[ref]['group_ref'] for ref in refs}
        if len(groups)!=1:raise ValueError('summary issue mixes different saved root types')
        group=next(iter(groups))
        return [ref for ref in self.groups[group] if any(member['side']=='target' for member in self.roots[ref]['members'].values())]

    def group_title(self,refs):
        return '；'.join(dict.fromkeys(self.roots[ref]['name'] for ref in self.group_refs(refs)))

    def group_evidence(self,refs,limit=3,*,side='target'):
        target_refs=self.group_refs(refs)
        refs=self.groups[self.roots[target_refs[0]]['group_ref']] if target_refs else []
        members={index for ref in refs for index,member in self.roots[ref]['members'].items() if member['side']==side}
        seen=set();result=[]
        for observation,index in self.observations.items():
            if index in members and index not in seen:
                seen.add(index);result.append(observation)
                if len(result)>=limit:break
        return result

    def display_group(self,refs):
        refs=self.group_refs(refs);value=display_statistics(self.statistics(refs));names={}
        all_refs=self.groups[self.roots[refs[0]]['group_ref']]
        comparison=self.statistics(all_refs)
        value['baseline_comparison']=self._baseline_display(comparison)
        for ref in refs:
            root=self.roots[ref];names.setdefault((root['name'],root['function']),[]).append(ref)
        value['roots']=[]
        for (name,function),members in names.items():
            part=self.statistics(members)
            value['roots'].append(dict(name=name,function=function,target_frames=part['target_frames'],
                target_ns=part['target_ns'],unquantified_roots=part['unquantified_roots']))
        return value

    def _baseline_display(self,comparison):
        value=dict(target_frames=comparison['baseline_frames'],
            target_ns=comparison['baseline_known_ns'],unquantified_roots=comparison['baseline_unquantified_roots'],
            frame_delta=comparison['frame_delta'])
        coverage=self.baseline_coverage()
        if not coverage['complete']:
            value.update(root_facts_complete=False,frame_delta=None)
        return value

    def display_groups(self,refs):
        """Version themes retain each native group's own impact, never a theme sum."""
        groups=dict.fromkeys(self.roots[ref]['group_ref'] for ref in refs)
        result=[]
        for group in groups:
            members=list(self.groups[group]);comparison=self.statistics(members)
            value=display_statistics(comparison)
            value['baseline_comparison']=self._baseline_display(comparison)
            kind=self.roots[members[0]]['root_cause_id']
            names=list(dict.fromkeys(self.roots[ref]['name'] for ref in members))
            group_display=dict(title='；'.join(names),
                               statistics=value,root_group_ref=group,root_cause_id=kind)
            visible={i for ref in members for i,m in self.roots[ref]['members'].items()
                     if m['side']=='target' and m.get('displayed',True)}
            if any(m.get('displayed') is False for ref in members for m in self.roots[ref]['members'].values()):
                group_display['displayed_frames']=len(visible)
            if (value['baseline_comparison']['frame_delta'] or 0)>0:
                # Local physical indices are shared by all groups of this operation.
                # Keep signed weights, including observations representing multiple frames.
                weights={i:m['count'] if m['side']=='target' else -m['count']
                         for ref in members for i,m in self.roots[ref]['members'].items()}
                group_display['jank_members']=[[i,n] for i,n in weights.items()]
            if peers:=self.wait_threads.get(group):
                group_display['wait_threads']=[
                    dict(frame=frame,role=role,tid=tid,name=peer.get('thread_name'),owner_tid_raw=raw,
                         vsync=self.known[identity]['vsync_id'],observation=identity,
                         layer=scope.get('application_environment') or scope.get('platform'),
                         **{k:peer[k] for k in ('activity','runnable_ns') if k in peer})
                    for (frame,role,tid,raw),(peer,identity,scope) in peers.items()]
            if len(names)>1:
                group_display['display_title']='ART 运行时锁竞争' if kind=='art_runtime_lock' else names[0]
            if kind=='io_blocking':
                # Native file counts and estimates are scoped to their own frame.
                # Choose the strongest file evidence per side without summing overlapping requests.
                group_display['io_files']={}
                for side in ('target','baseline'):
                    objects=(obj for ref in members for frame in self.roots[ref]['members'].values()
                             if frame['side']==side for obj in frame.get('io_objects',()))
                    best=max(objects,key=lambda obj:(obj.get('impact_duration_ns') or obj.get('impact_ns') or 0,
                                                     obj.get('count') or 0),default=None)
                    group_display['io_files'][side]=best
            result.append(group_display)
        return result

    def matching(self):
        self.check()
        rows=[]
        for frame in self.frames.values():
            if frame['side']!='target':continue
            matched=frame['matched'];count=frame['count']
            rows.append((0,frame['index'],count if matched is True else 0,count if matched is False else 0,
                count if matched is not True and matched is not False else 0))
        if not rows:return dict(matched_frames=0,unmatched_frames=0,unknown_frames=0)
        values=_project(rows,1)
        return dict(matched_frames=int(values[0]),unmatched_frames=int(values[1]),unknown_frames=int(values[2]))

    def statistics(self,refs):
        self.check()
        roots=[self.roots[ref] for ref in dict.fromkeys(refs) if ref in self.roots]
        rows=[];quantified=[];durations=[];baseline_durations=[]
        for index,root in enumerate(roots):
            self.check()
            for member in root['members'].values():
                target=member['side']=='target';count=member['count'];impact=member['impact_ns']
                rows.append((index,member['index'],count if target else 0,0 if target else count,count if target else -count))
                quantified.append((index,member['index'],count if target and impact is not None else 0,
                    count if not target and impact is not None else 0,count if target and impact is None else 0))
                durations.append((index,member['index'],(impact or 0) if target else 0,
                    0 if target else (impact or 0),(impact or 0) if target else -(impact or 0)))
                if not target:
                    baseline_durations.append((0,index*len(self.frames)+member['index'],impact or 0,
                        1 if impact is None else 0,1 if impact is not None else 0))
        counts=_project(rows,len(roots));known=_project(quantified,len(roots));times=_project(durations,len(roots))
        output=[]
        for index,root in enumerate(roots):
            offset=index*3;target=int(counts[offset]);baseline=int(counts[offset+1])
            target_ns=int(times[offset]) if int(known[offset]) or target==0 else None
            baseline_ns=int(times[offset+1]) if self.baseline_observed and int(known[offset+1])==baseline else None
            output.append(dict(ref=root['ref'],name=root['name'],function=root['function'],caliber=root['caliber'],
                status=root['status'],qualifier=root['qualifier'],target_frames=target,
                unquantified_records=int(known[offset+2]),
                frame_delta=int(counts[offset+2]) if self.baseline_observed else None,
                baseline_frames=baseline if self.baseline_observed else None,target_ns=target_ns,baseline_ns=baseline_ns,
                delta_ns=int(times[offset+2]) if root['comparable'] and int(known[offset])==target and baseline_ns is not None else None))
        union=[]
        for root in roots:
            self.check()
            for member in root['members'].values():
                target=member['side']=='target'
                union.append((0,member['index'],member['count'] if target else 0,0 if target else member['count'],
                    member['count'] if target else -member['count']))
        totals=_project(union,1) if roots else []
        duration_rows=[(0,index,root['target_ns'] or 0,
            1 if root['unquantified_records'] else 0,
            1 if root['target_ns'] is not None else 0)
            for index,root in enumerate(output)]
        duration_total=_project(duration_rows,1) if roots else []
        baseline_total=_project(baseline_durations,1) if baseline_durations else []
        self.check()
        return dict(target_frames=int(totals[0]) if len(totals) else None,
            baseline_frames=int(totals[1]) if len(totals) and self.baseline_observed else None,
            frame_delta=int(totals[2]) if len(totals) and self.baseline_observed else None,
            baseline_known_ns=int(baseline_total[0]) if len(baseline_total) and int(baseline_total[2]) else None,
            baseline_unquantified_roots=int(baseline_total[1]) if len(baseline_total) else 0,
            target_ns=int(duration_total[0]) if len(duration_total) and int(duration_total[2]) else None,
            unquantified_roots=int(duration_total[1]) if len(duration_total) else 0,roots=output)


def ms(value):
    return '未量化' if value is None else ('%.3f'%(value/1_000_000)).rstrip('0').rstrip('.')+' ms'


def impact_label(statistics):
    count=statistics.get('target_frames')
    frames='影响 %s 帧'%count if count is not None else '影响帧数未量化'
    duration=statistics.get('target_ns')
    missing=statistics.get('unquantified_roots',0)
    detail='影响 '+ms(duration) if duration is not None else '时长未量化'
    if duration is not None and missing:detail='已知影响 '+ms(duration)+'，部分记录时长未量化'
    return frames+'（'+detail+'）'


def baseline_impact_label(statistics):
    baseline=statistics.get('baseline_comparison') or {}
    count=baseline.get('target_frames')
    if baseline.get('root_facts_complete') is False:
        if not count:return '基线根因事实不完整，无法判断同类问题是否存在'
        return impact_label(baseline)+'；部分基线根因缺失，仅为已保存同类问题'
    if count is None:return '数据未提供'
    return impact_label(baseline) if count else '已保存范围未观测到同类问题'


def frame_delta_label(statistics):
    delta=(statistics.get('baseline_comparison') or {}).get('frame_delta')
    return '%+d 帧'%delta if delta is not None else '未提供'


def display_statistics(value):
    return dict(target_frames=value['target_frames'],target_ns=value['target_ns'],
        unquantified_roots=value.get('unquantified_roots',0),
        roots=[{key:root[key] for key in ('name','function','target_frames','target_ns')} for root in value['roots']])
