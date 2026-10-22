"""Assemble saved cause facts for the shared native version projection."""
from .saved_report_inputs import source_applications


def project(report,result):
    from ..native_unit import report_versions
    if (result.get('root_cause_categories') or {}).get('observation_domain')=='fence_window':
        return dict(schema='native-report-version-comparison/1',rows=[],coverage={})
    apps=source_applications(result);findings=[]
    for row in result.get('findings',[]):
        if row.get('metric_kind')!='jank' or row.get('side') not in ('target','baseline'):continue
        scope=dict(row.get('scope') or {})
        if not (scope.get('application') or scope.get('application_name')) and apps.get(row.get('source_id')):
            scope['application']=apps[row['source_id']]
        fields=('source_id','observation_id','metric_kind','side','count','thread_id','thread_name',
                'hypotheses','primary_conclusion','native_frame_explanations')
        findings.append(dict({key:row[key] for key in fields if key in row},scope=scope))
    if not findings:return dict(schema='native-report-version-comparison/1',rows=[],coverage={})
    counts=(report.get('overview') or {}).get('version_comparison') or {}
    def expected(side):
        value=counts.get(side+'_frame_count')
        if side=='baseline' and (result.get('analysis_mode')=='single_dataset' or
                (report.get('report_layout') or {}).get('has_baseline') is False):return None
        return int(value) if type(value) in (int,float) and 0<=value<2**63 and value==int(value) else None
    return report_versions(dict(schema='native-report-version-comparison/1',findings=findings,
        expected=dict(target=expected('target'),baseline=expected('baseline'))))


def attach_cases(view,comparison):
    """Bind by the native category identity, including baseline-only categories."""
    comparison={key:value for key,value in comparison.items() if key!='target_categories'}
    view['version_comparison']=comparison
    existing={row['id']:row for row in view.get('cases',[])}
    for row in comparison.get('rows',[]):
        case=existing.get(row['id'])
        if case is not None:
            case['version_comparison']=row
        else:
            view['cases'].append(dict(id=row['id'],title=row['title'],mechanism=row['mechanism'],
                comparison_only=True,version_comparison=row,member_count=row.get('target_observed_count',0),sample_ids=[],
                application_distribution=[],operation_distribution=[]))
    return comparison
