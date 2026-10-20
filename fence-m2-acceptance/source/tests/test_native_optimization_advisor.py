"""Advice is computed in the complete native unit, not by publication Python."""
from copy import deepcopy
import re

import pytest

from test_aosp16_native_p1 import execute,trace,finding
from test_native_buffer_backpressure import execute as buffer_execute,trace as buffer_trace,packet
from test_native_parallel_1_sources_scopes import STARTUP_TRACE


def proposals(row):
    return row.get('native_optimization_proposals') or []


@pytest.mark.parametrize('marker,recipe',[
    ('ImageDecoder_nDecodeBitmap','image_target_size'),
    ('Constructing StaticLayout','text_reuse'),
    ('AndroidOwner:measureAndLayout','traversal_updates'),
    ('deliverInputEvent src=0x1002 eventTimeNano=1000000000 id=0x12ab','input_critical_path'),
])
def test_actual_work_produces_concrete_conditional_changes(tmp_path,marker,recipe):
    row=finding(execute(tmp_path,trace(tmp_path,marker)))
    p=next(p for p in proposals(row) if p['recipe_id']==recipe)
    assert p['pattern_ids'] and p['strategy'] and p['change_target']
    assert p['before_after_behavior']['before']!=p['before_after_behavior']['after']
    assert p['counterexamples'] and p['verification_plan'] and p['risks'] and p['rollback_plan']
    assert p['research_level']==1 and p['target_research_level']==2
    assert p['status']=='candidate' and p['readiness']=='conditions_required'
    assert p['expected_effect']['estimated_gain_ns'] is None
    assert p['device_source_location_verified'] is False and p['code_change_approved'] is False
    assert row['primary_conclusion']==row['hypotheses'][0]


@pytest.mark.parametrize('marker,recipe,waiting',[
    ('endCapture','capture_disable',False),('Finishing GPU work','forced_sync_disable',True),
])
def test_debug_path_requires_typed_root_and_actual_render_call(tmp_path,marker,recipe,waiting):
    row=finding(execute(tmp_path,trace(tmp_path,marker,render=True,waiting=waiting)))
    proposal=next(p for p in proposals(row) if p['recipe_id']==recipe)
    assert proposal['evidence_refs'] and proposal['evidence_refs'][0]['thread_id']==101


@pytest.mark.parametrize('kind',['trace','fence-gap'])
def test_guest_buffer_resource_chain_admits_same_recipe_in_both_paths(tmp_path,kind):
    analysis=buffer_execute(tmp_path,buffer_trace(tmp_path/'guest.ftrace'),kind=kind)
    row,_=packet(analysis)
    p=next(p for p in proposals(row) if p['recipe_id']=='buffer_release')
    assert p['root_cause_id']=='bufferqueue_wait'
    assert p['evidence_refs'][0]['queue_id']=='18446744073709551614'
    assert p['evidence_refs'][0]['delay_cause_proven'] is False
    assert p['impact_basis']['accounting']=='reference_only_not_added_to_diagnosis_or_other_proposals'
    assert analysis['native_optimization_portfolio']['groups']


def test_bare_aosp_release_cannot_generate_same_queue_change(tmp_path):
    analysis=buffer_execute(tmp_path,buffer_trace(tmp_path/'aosp.ftrace',platform='aosp'),platform='aosp')
    row,_=packet(analysis)
    assert not any(p['recipe_id']=='buffer_release' for p in proposals(row))
    assert any(g['reason']=='pattern_specific_witness_missing' for g in row['native_optimization_audit']['gaps'])


@pytest.mark.parametrize('options',[dict(async_marker=True),dict(waiting=True,wait_edge=.001)])
def test_async_or_below_threshold_work_cannot_borrow_wall_time(tmp_path,options):
    row=finding(execute(tmp_path,trace(tmp_path,'ImageDecoder_nDecodeBitmap',**options)))
    assert not any(p['recipe_id']=='image_target_size' for p in proposals(row))


@pytest.mark.parametrize('work_ns,admitted',[(7_000_000,False),(10_000_000,True),(16_000_000,True)])
def test_startup_uses_shared_advice_and_original_stage_boundaries(tmp_path,work_ns,admitted):
    text=STARTUP_TRACE.read_text(encoding='utf8')
    text=('com.example.app-100 (100) [000] .... 1.960000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120\n'+text+
          'com.example.app-100 (100) [000] .... 2.050000000: sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120\n'+
          'com.example.app-100 (100) [000] .... 2.002000000: print: B|100|Constructing StaticLayout\n'+
          'com.example.app-100 (100) [000] .... 2.%09d: print: E\n'%(2_000_000+work_ns))
    lines=text.splitlines(keepends=True)
    lines.sort(key=lambda line:float(re.search(r' (\d+\.\d+): ',line)[1]))
    path=tmp_path/'startup.ftrace';path.write_text(''.join(lines),encoding='utf8')
    analysis=execute(tmp_path,path,kind='startup',startup=dict(application='com.example.app',synthetic=False,stop_at_first_frame=True))
    rows=analysis['startup_calculations']['findings']
    assert any(p['recipe_id']=='text_reuse' for row in rows for p in proposals(row))==admitted
    assert len(analysis['startup_calculations']['startups'])==1


def test_saved_publication_keeps_native_proposals_without_deciding_or_running(monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext.external_report import _frame_summary
    from perfsage.startup_report import optimization_proposals_markup
    def forbidden(*args,**kwargs):raise AssertionError('publication must not run native analysis')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    plan=dict(title='<script>alert(1)</script>',preconditions=[dict(status='unknown',required='确认语义')],
        before_after_behavior=dict(before='旧行为',after='新行为'),change_target='调用位置',
        counterexamples=['反例'],verification_plan=['验证正确'],risks=['资源代价'])
    before=deepcopy(plan)
    html=optimization_proposals_markup([plan])
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert '条件待核实' in html and '新行为' in html and '确认语义' in html
    summary=_frame_summary(dict(target=dict(optimization_proposals=[plan],analysis_results=[])))
    assert summary['target']['optimization_proposals']==[plan] and plan==before
