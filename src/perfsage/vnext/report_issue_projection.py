"""Merge display issues without changing saved analysis groups or evidence."""
from ..analysis.decision_kernel import project_counts


def issues_from_core(core):
    """Project existing batch problems verbatim; never select or count causes."""
    output=[]
    for problem in core:
        locations=problem.get('main_atom_operations') or []
        def location_values(name,fallback):
            return '、'.join(dict.fromkeys(row[name] for row in locations if row.get(name))) or problem.get(fallback) or ''
        output.append(dict(
            issue_id='core-issue-'+problem['mechanism_key'],
            root_cause=problem['root_cause'],affected_frames=problem['affected_frames'],
            total_frame_ratio=problem['total_frame_ratio'],
            app_name=location_values('app_name','main_app_name'),
            test_scene_name=location_values('test_scene_name','main_test_scene_name'),
            atom_scene_operation=location_values('atom_scene_operation','main_atom_scene_operation'),
            main_atom_operations=[dict(row) for row in locations],
            owner_domain='待确认',evidence_summary=problem.get('summary') or '暂无关键证据',
            representative_frame_keys=list(problem.get('representative_frame_keys') or [])))
    return output


def merge_named_issues(entries):
    """Entries contain a projected issue, saved findings and its denominator."""
    groups={};identities={};records=[];buckets=[]
    for issue,findings,denominator in entries:
        kinds=tuple(sorted({row.get('metric_kind','') for row in findings}))
        key=(issue['root_cause'],kinds)
        index=groups.get(key)
        if index is None:
            index=len(buckets);groups[key]=index
            buckets.append(dict(issue=dict(issue),evidence={},locations={name:{} for name in
                ('app_name','test_scene_name','atom_scene_operation','owner_domain')},frames={},denominator=denominator,entries=[]))
        bucket=buckets[index]
        bucket['entries'].append(findings)
        for name,values in bucket['locations'].items():values[issue.get(name,'')]=None
        if issue.get('evidence_summary'):bucket['evidence'][issue['evidence_summary']]=None
        for identity in issue.get('representative_frame_keys',[]):bucket['frames'][identity]=None
    for index,bucket in enumerate(buckets):
        if len(bucket['entries'])==1:continue
        contributions={}
        for finding in (row for members in bucket['entries'] for row in members):
            # A metric may have multiple observations and appear in multiple
            # evidence groups. Count its saved contribution only once per title.
            identity=finding.get('metric_id') or finding['observation_id']
            identity=identities.setdefault(identity,len(identities))
            value=finding.get('count',1)
            if type(value) not in (int,float) or value<0 or value!=int(value):
                raise ValueError('issue frame counts require nonnegative integral saved counts')
            if identity in contributions and contributions[identity]!=value:
                raise ValueError('conflicting saved metric counts in merged issue')
            contributions[identity]=value
            records.append((index,identity,int(value),0,0))
    if not buckets:return []
    if not records:return [bucket['issue'] for bucket in buckets]
    counts=project_counts(records,len(buckets),2)
    if counts is None:raise RuntimeError('原生问题清单去重统计接口不可用')
    output=[]
    for index,bucket in enumerate(buckets):
        if len(bucket['entries'])==1:
            output.append(bucket['issue']);continue
        issue=bucket['issue'];affected=int(counts[index*3])
        issue.update(affected_frames=affected,total_frame_ratio=round(affected/max(1,bucket['denominator'])*100,1),
            evidence_summary='\n'.join(bucket['evidence']),representative_frame_keys=list(bucket['frames'])[:3])
        issue.update({name:'、'.join(value for value in values if value) for name,values in bucket['locations'].items()})
        output.append(issue)
    return output
