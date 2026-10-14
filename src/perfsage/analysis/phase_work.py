"""Measured child work beneath a common phase; no Trace queries or root replacement."""
from hashlib import sha256

from ..frame_behavior_context import COMMON, anchor_name
from ..trace_markers import is_non_stack_marker
from .function_load import canonical_node_key
from .rules import exclusive_function_load
from .impact import mechanism_impact_threshold


def _scope(finding):
    scope=finding.get('scope') or {}
    facts=finding.get('result') or {}
    platform=scope.get('platform') or ''
    return ('android' if platform=='aosp' else platform,
            scope.get('application') or facts.get('process_name') or '',
            scope.get('test_case') or '',scope.get('operation') or '',
            facts.get('thread_role') or scope.get('thread_role') or 'main')


def _phase_loads(finding,phase):
    """Use proven ancestry and same-thread containment, never sibling proximity."""
    facts=finding.get('result') or {}
    if facts.get('functions_truncated') or facts.get('truncated'):return None
    functions=facts.get('functions') or []
    left,right=finding.get('start_ns'),finding.get('end_ns')
    if left is None or right is None:return None
    indexed={(str(row.get('thread_id',finding.get('thread_id'))),canonical_node_key(row['id'])):row
             for row in functions if row.get('id') is not None}
    roots={key:row for key,row in indexed.items() if anchor_name(row.get('name') or '')==phase
           and row.get('complete') and row.get('marker_complete') is not False
           and row.get('scheduler_coverage_complete',True) and 'running' in (row.get('states_ns') or {})
           and not is_non_stack_marker(row) and left<=row['start_ns']<row['end_ns']<=right}
    if not roots:return None
    selected=[];descendants=[]
    for row in functions:
        tid=str(row.get('thread_id',finding.get('thread_id')))
        identity=(tid,canonical_node_key(row.get('id')))
        if identity in roots:
            selected.append(row);continue
        parent=(tid,canonical_node_key(row.get('parent_id')));visited=set()
        while parent in indexed and parent not in visited:
            visited.add(parent)
            if parent in roots:
                root=roots[parent]
                if root['start_ns']<=row['start_ns']<row['end_ns']<=root['end_ns']:
                    selected.append(row);descendants.append(row)
                break
            parent=(tid,canonical_node_key(indexed[parent].get('parent_id')))
    loads={}
    for load in exclusive_function_load(selected,(facts.get('resource_context') or {}).get('target_running_intervals')):
        template=anchor_name(load['name'])
        if template==phase or COMMON.match(template):continue
        value=loads.setdefault(template,dict(running_ns=0,calls=0))
        value['running_ns']+=load['running_ns'];value['calls']+=load['calls']
    return loads,descendants


class PhaseWorkReferences:
    """Compact sums of complete normal-frame measurements; no retained call stacks."""
    def __init__(self):
        self.groups={}
        self.seen=set()

    def observe(self,finding):
        if finding.get('metric_kind') not in ('jank','jank_reference') or finding.get('count')!=0:return
        facts=finding.get('result') or {}
        if facts.get('functions_truncated') or facts.get('truncated'):return
        identity=(finding.get('source_id') or finding.get('observation_id'),finding.get('thread_id'),
                  finding.get('start_ns'),finding.get('end_ns'))
        if identity in self.seen:return
        self.seen.add(identity)
        phases=dict.fromkeys(anchor_name(row.get('name') or '') for row in facts.get('functions') or []
                             if COMMON.match(row.get('name') or ''))
        for phase in phases:
            measured=_phase_loads(finding,phase)
            if measured is None:continue
            if any(not row.get('complete') or row.get('marker_complete') is False or
                   not row.get('scheduler_coverage_complete',True) or
                   'running' not in (row.get('states_ns') or {}) for row in measured[1]):continue
            group=self.groups.setdefault((_scope(finding),phase),dict(frames=0,functions={}))
            group['frames']+=1
            for name,value in measured[0].items():
                total=group['functions'].setdefault(name,dict(running_ns=0,calls=0))
                for field in total:total[field]+=value[field]


def build_phase_work_references(findings):
    references=PhaseWorkReferences()
    for finding in findings:references.observe(finding)
    return references


def phase_work_explanations(finding,references,policy=None):
    from .results import _display_hypothesis
    hypothesis=_display_hypothesis(finding)
    constraints=finding.get('constraints') or {}
    if hypothesis.get('mechanism')!='function_load' or hypothesis.get('status')!='supported':return []
    if 'function_load' in (constraints.get('exclude_mechanisms') or []):return []
    allowed=constraints.get('allowed_thread_ids')
    if allowed is not None and finding.get('thread_id') not in {int(tid) for tid in allowed}:return []
    phase=anchor_name((hypothesis.get('function_detail') or {}).get('name') or hypothesis.get('function') or '')
    if not COMMON.match(phase):return []
    group=references.groups.get((_scope(finding),phase))
    if not group:return []
    measured=_phase_loads(finding,phase)
    if measured is None:return []
    minimum=mechanism_impact_threshold(finding['start_ns'],finding['end_ns'],policy)
    names=list(measured[0]);ranks={name:rank for rank,name in enumerate(sorted(names))};rows=[]
    for name,value in measured[0].items():
        running,calls=value['running_ns'],value['calls']
        typical=group['functions'].get(name) or dict(running_ns=0,calls=0)
        rows.append((running,calls,typical['running_ns'],typical['calls'],ranks[name]))
    from .supplementary_decision import select_phase_work
    selected=select_phase_work(rows,group['frames'],minimum)
    if selected<0:return []
    name=names[selected];running,calls,reference_running,reference_calls,_=rows[selected]
    mean_running=reference_running/group['frames'];mean_calls=reference_calls/group['frames']
    # Projection of the already selected score, never another selection rule.
    score=running*(max(0,running-mean_running)/max(running,mean_running,1)+
                   max(0,calls-mean_calls)/max(calls,mean_calls,1))/2
    markers=[dict(name=row['name'],thread_id=row.get('thread_id',finding.get('thread_id')),
                  start_ns=row['start_ns'],end_ns=row['end_ns']) for row in measured[1]
             if anchor_name(row.get('name') or '')==name and row.get('complete')
             and row.get('marker_complete') is not False and not is_non_stack_marker(row)][:16]
    key=sha256(repr((phase,name)).encode('utf8')).hexdigest()[:12]
    return [dict(root_cause=phase+'阶段内'+name+'执行占用突出',root_cause_id='phase_work_'+key,
        source='trace_mechanism',supplementary=True,explanation_of_primary=phase,
        impact_duration_ms=running/1e6,trace_markers=markers,
        evidence='阶段 %s 内，%s 调用 %s 次，独占 Running %.2f ms；同范围 %s 个正常参考帧平均调用 %.2f 次、独占 Running %.2f ms。' %
            (phase,name,calls,running/1e6,group['frames'],mean_calls,mean_running/1e6),
        phase_work_detail=dict(phase=phase,function=name,calls=calls,running_ns=running,
            reference_frames=group['frames'],reference_mean_calls=mean_calls,
            reference_mean_running_ns=mean_running,weighted_score=score,
            duration_difference_weight=.5,call_difference_weight=.5))]
