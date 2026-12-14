"""Lock aliases and labels use native event receipts through both decoders."""
import pytest

from perfsage.vnext.frame_card_records import prepare
from perfsage.vnext.native_supplementary_projection import _project_saved_lock_aliases
from perfsage.analysis.results import _display_hypothesis, _hypothesis_title, project_native_cause_titles
from test_native_lock_owner_sleep import execute_case


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
@pytest.mark.parametrize('mode',['direct','runnable','sleep','ownerless'])
def test_native_lock_title_and_single_public_wait(tmp_path,format,window,mode):
    frame,result,manifest=execute_case(tmp_path,format,window,mode)
    primary=next(h for h in frame['hypotheses'] if h['mechanism']=='lock_contention')
    assert primary['impact_duration_ns']==59_750_000
    plan=frame['lock_conclusion_projection']
    assert plan['schema']=='native-lock-conclusion-projection/1'
    receipt=next(d for d in plan['decisions'] if d['source_call']==primary['wait_detail']['source_call'])
    target=frame['native_frame_explanations'][receipt['target_indices'][0]]
    assert receipt['source_call']==primary['wait_detail']['source_call']
    assert receipt['source_call']['source_call_id'] in [e['source_call_id'] for e in target['lock_event_refs']]
    assert not receipt['residual_intervals']
    page=next(f['frame_card'] for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    locks=[c for c in page['target']['analysis_results'] if c.get('lock_group') or c.get('root_cause_id')=='lock_contention']
    assert len(locks)==1
    assert locks[0]['impact_duration_ns']==59_750_000
    assert locks[0]['root_cause']==page['target']['root_cause']==target['root_cause_display']['title']
    assert locks[0]['root_cause_id']==_display_hypothesis(frame)['mechanism']
    detail,=[c for c in locks[0]['merged_explanations'] if c.get('lock_group')==target.get('lock_group')]
    title=detail['root_cause']
    assert locks[0]['root_cause']==title
    assert title.startswith('ART Test锁竞争，holder线程')
    if mode=='runnable':assert any(v in title for v in ('CPU调度延迟','优先级反转','优先级不足'))
    elif mode=='sleep':assert 'upstream' in title and 'upstreamWork高负载' in title
    else:assert 'holderWork高负载' in title


def test_saved_plan_preserves_slot_multiple_groups_and_residual():
    a=dict(root_cause='A锁竞争',lock_group=['art_runtime_lock','A'],thread_id=1)
    b=dict(root_cause='B锁竞争',lock_group=['art_runtime_lock','B'],thread_id=1)
    residual=dict(id='wait:uncovered',status='supported',mechanism='lock_contention',wait_detail=dict(caller='uncovered',intervals=[dict(start_ns=80,end_ns=90)],impact_duration_ns=10),impact_duration_ns=10,impact_admission='frame_work_threshold')
    finding=dict(native_frame_explanations=[a,b],lock_conclusion_projection=dict(schema='native-lock-conclusion-projection/1',decisions=[dict(decision_id='wait',target_indices=[0,1],residual_verdict=residual)]))
    unrelated=dict(root_cause='unrelated',native_decision_id='other')
    result=_project_saved_lock_aliases([dict(native_decision_id='wait'),unrelated,a,b],finding)
    assert [r['root_cause'] for r in result]==['A锁竞争','B锁竞争','uncovered锁竞争','unrelated']
    assert result[2]['impact_duration_ns']==10
    assert result[2]['wait_detail']==residual['wait_detail']
    assert _project_saved_lock_aliases(result,finding)==result
    reordered=_project_saved_lock_aliases([a,b,dict(native_decision_id='wait')],finding)
    assert len(reordered)==3
    assert reordered[0]['lock_wait_aliases']==finding['lock_conclusion_projection']['decisions']
    assert reordered[1]['lock_wait_aliases']==finding['lock_conclusion_projection']['decisions']


def test_old_result_without_native_plan_is_not_guessed():
    rows=[dict(root_cause='A锁竞争',impact_duration_ns=10),dict(root_cause='Java锁竞争',impact_duration_ns=10)]
    assert _project_saved_lock_aliases(rows,{}) is rows


@pytest.mark.parametrize('indices,residual,has_title,expected',[
    ([0],[],True,'ART Test锁竞争，worker线程CPU调度延迟'),
    ([0],[],False,'Java锁竞争'),
    ([0],[dict(start_ns=8,end_ns=10)],True,'Java锁竞争'),
    ([0,1],[],True,'Java锁竞争'),
])
def test_primary_display_only_uses_fully_bound_unique_native_lock(indices,residual,has_title,expected):
    first=dict(native_decision_id='main',root_cause_id='lock_contention',root_cause='Java锁竞争',
               rank=1,status='supported',impact_duration_ns=10)
    groups=[dict(root_cause_id='art_runtime_lock',root_cause='ART '+name+'锁竞争',
                 lock_group=['art_runtime_lock',name],thread_id=1,impact_duration_ns=14)
            for name in ('Test','Twin')]
    if has_title:
        groups[0]['root_cause_display']=dict(schema='native-root-cause-display/1',mechanism='art_runtime_lock',
                                             title='ART Test锁竞争，worker线程CPU调度延迟')
    decision=dict(decision_id='main',target_indices=indices,residual_intervals=residual)
    finding=dict(primary_conclusion=dict(id='main',status='supported'),native_frame_explanations=groups,
                 lock_conclusion_projection=dict(schema='native-lock-conclusion-projection/1',decisions=[decision]))
    rows=_project_saved_lock_aliases([first,*(groups[i] for i in indices)],finding)
    displayed,=project_native_cause_titles(rows)
    assert rows[0]['root_cause']==first['root_cause']=='Java锁竞争'
    assert displayed['root_cause']==expected
    assert displayed['root_cause_id']=='lock_contention' and displayed['native_decision_id']=='main'
    assert displayed['rank']==1 and displayed['impact_duration_ns']==10
    assert len(displayed['merged_explanations'])==len(indices)
    assert project_native_cause_titles([displayed])==[displayed]


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
def test_same_wait_different_call_ids_do_not_merge_distinct_locks(tmp_path,format):
    frame,result,manifest=execute_case(tmp_path,format,200,'nested')
    decision=frame['lock_conclusion_projection']['decisions'][0]
    assert len(decision['target_indices'])==1
    target=frame['native_frame_explanations'][decision['target_indices'][0]]
    assert decision['source_call']['source_call_id'] in [e['source_call_id'] for e in target['lock_event_refs']]
    page=next(f['frame_card'] for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    roots=page['target']['analysis_results']
    assert roots[0]['root_cause']==target['root_cause_display']['title']
    locks=[c for row in roots for c in [row]+row.get('merged_explanations',[]) if c.get('lock_group')]
    assert {tuple(c['lock_group']) for c in locks}=={('art_runtime_lock','Test lock'),('art_runtime_lock','Twin lock')}
    assert len(locks)==2


def test_native_primary_alias_keeps_measurement_and_supplementary_evidence():
    from copy import deepcopy
    first=dict(native_decision_id='primary',root_cause_id='lock_contention',
               root_cause='Java锁竞争',rank=1,status='supported',impact_duration_ns=10)
    art=dict(root_cause_id='art_runtime_lock',root_cause='ART Test锁竞争',
             lock_group=['art_runtime_lock','Test'],thread_id=1,
             impact_duration_ns=6,impact_is_additive=False,evidence='native wait proof')
    decision=dict(decision_id='primary',target_indices=[0],covered_intervals=[dict(start_ns=0,end_ns=6)],
                  residual_verdict=dict(id='residual',status='supported',impact_duration_ns=4))
    finding=dict(primary_conclusion=dict(id='primary',status='supported'),native_frame_explanations=[art],
                 lock_conclusion_projection=dict(schema='native-lock-conclusion-projection/1',decisions=[decision]))
    unrelated=dict(root_cause_id='function_load',root_cause='其他工作',rank=3)
    existing=[first,dict(art,rank=2),unrelated]
    before=deepcopy((existing,finding))
    result=_project_saved_lock_aliases(existing,finding)
    assert {k:result[0][k] for k in first}==first
    assert result[0]['merged_explanations']==[art]
    assert result[0]['lock_wait_aliases']==[decision]
    assert result[1]['root_cause']==unrelated['root_cause'] and len(result)==2
    assert _project_saved_lock_aliases(result,finding)==result
    assert (existing,finding)==before


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
def test_secondary_lock_title_preserves_layout_primary(tmp_path,format,window):
    frame,result,manifest=execute_case(tmp_path,format,window,'secondary')
    assert frame['primary_conclusion']['mechanism']=='function_load'
    assert frame['primary_conclusion']['function']=='layout'
    page=next(f['frame_card'] for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    roots=page['target']['analysis_results']
    assert roots[0]['root_cause']==_hypothesis_title(_display_hypothesis(frame))
    locks=[c for c in roots if c.get('lock_group')]
    assert len(locks)==1
    assert locks[0]['root_cause']=='AssetManager锁竞争，holder线程holderWork高负载'
