from copy import deepcopy

from perfsage.vnext.report_issue_projection import merge_named_issues


def test_same_title_merges_evidence_locations_and_counts_metric_union():
    def issue(identity,evidence,app):
        return dict(issue_id=identity,root_cause='布局耗时增加',app_name=app,
            test_scene_name='case',atom_scene_operation='scroll',owner_domain='应用',
            evidence_summary=evidence,representative_frame_keys=[identity],affected_frames=99)
    def frame(identity,metric,count=1):
        return dict(observation_id=identity,metric_id=metric,count=count,metric_kind='jank')
    entries=[(issue('a','函数 A <tag>','app-A'),[frame('a','m1'),frame('b','m2',2)],10),
             (issue('b','函数 B','app-B'),[frame('b','m2',2),frame('c','m3')],10),
             (issue('c','函数 B','app-B'),[frame('c','m3')],10)]
    before=deepcopy(entries);rows=merge_named_issues(entries)
    assert len(rows)==1 and rows[0]['affected_frames']==4
    assert rows[0]['total_frame_ratio']==40
    assert rows[0]['evidence_summary']=='函数 A <tag>\n函数 B'
    assert rows[0]['app_name']=='app-A、app-B'
    assert rows[0]['representative_frame_keys']==['a','b','c']
    assert entries==before


def test_different_names_and_metric_kinds_remain_separate():
    entries=[]
    for name,kind in [('A','jank'),('B','jank'),('A','startup')]:
        issue=dict(issue_id=name,root_cause=name,evidence_summary='same evidence')
        entries.append((issue,[dict(observation_id=name,metric_kind=kind,count=1)],10))
    assert len(merge_named_issues(entries))==3
    assert merge_named_issues([])==[]


def test_single_issue_preserves_saved_accounting_without_native_recalculation(monkeypatch):
    import perfsage.vnext.report_issue_projection as projection
    def forbidden(*args):raise AssertionError('single issues must retain saved counts')
    monkeypatch.setattr(projection,'project_counts',forbidden)
    issue=dict(issue_id='a',root_cause='single',affected_frames=20,total_frame_ratio=12.3)
    assert merge_named_issues([(issue,[dict(observation_id='a',count=.5)],100)])==[issue]


def test_adapter_merges_issue_cards_without_merging_analysis_groups(monkeypatch):
    import perfsage.vnext.legacy_report_adapter as adapter
    monkeypatch.setattr(adapter,'_hypothesis_title',lambda h:'同名问题')
    monkeypatch.setattr(adapter,'_hypothesis_detail',lambda h:h['detail'])
    findings={key:dict(observation_id=key,metric_id=key,count=1,metric_kind='jank',
        scope=dict(application='app',test_case_name='case',operation_name='tap'),
        hypotheses=[dict(status='supported',mechanism='function_load',detail='evidence-'+key)])
        for key in ('a','b')}
    groups=[dict(id=key,members=[key],affected_metric_count=1) for key in findings]
    before=deepcopy((groups,findings))
    output=adapter._project_group_cases(groups,findings,set(),{}, {},10,{})
    assert len(output.issues)==1 and output.issues[0]['affected_frames']==2
    assert output.issues[0]['evidence_summary']=='evidence-a\nevidence-b'
    assert len(output.progressive)==2
    assert (groups,findings)==before
