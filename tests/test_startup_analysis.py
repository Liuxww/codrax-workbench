import importlib.util
import json
import logging
import re
from pathlib import Path

import pytest

from perfsage.startup_report import render_startup_report
from perfsage.startup_segments import execution_segments


@pytest.fixture(autouse=True)
def restore_pipeline_logger():
    logger=logging.getLogger('perfsage.pipeline')
    handlers,level,propagate=list(logger.handlers),logger.level,logger.propagate
    yield
    logger.handlers=handlers
    logger.setLevel(level)
    logger.propagate=propagate


def row(side='target',sid='1',**kw):
    return dict(dict(side=side,startup_id=sid,trace_id=side,application_name='app',trace_path='unused',
                     process_id=10,start_us=0,response_us=1000,first_frame_us=100000,complete_us=150000),**kw)


def facts(duration=20000,name='work'):
    return dict(start_us=0,end_us=2200000,diagnostics={},states=[],slices=[dict(id=1,thread_id=10,thread_name='app',
        process_id=10,thread_role='main',name=name,path=[name],start_us=2000,end_us=2000+duration,depth=0)])












def test_startup_flow_names_follow_trace_markers():
    from perfsage.startup_flow import lifecycle_label, flow_display_name
    assert lifecycle_label('H:JsUIAbility::Init','harmony')=='JsUIAbility::Init'
    assert lifecycle_label('bindApplication','aosp')=='bindApplication'
    assert flow_display_name('启动事务分发','harmony')=='未识别'
    assert flow_display_name('应用模块加载','harmony')=='JsAbilityStage::LoadModule'


def test_adjacent_unknown_startup_flow_is_one_measured_range():
    from perfsage.startup_flow import official_flow_stages,flow_range_label
    parts=[dict(stage='未识别',group='启动过程',start_us=i*1000,end_us=(i+1)*1000,
        duration_ms=1,causes=[{'cause_id':str(i),'title':'work'}],render_work=[]) for i in range(2)]
    grouped=official_flow_stages(parts)
    assert len(grouped)==1
    assert grouped[0]['duration_ms']==2
    assert len(grouped[0]['work_segments'])==2
    assert len(grouped[0]['causes'])==2
    assert flow_range_label(grouped[0],0)=='0.00ms～2.00ms'
    assert parts[0]['end_us']==1000




def test_missing_response_and_completion_do_not_invent_phase_boundaries():
    from perfsage.startup_milestones import startup_phase_data
    row=dict(start_us=1000,first_frame_us=101000,response_us=None,complete_us=201000,
        evidence_end_us=201000,milestone_evidence=dict(response='desktop_presentation_not_observed',
            first_frame='application_swapBuffers_fallback',complete='external_Excel_interval_end'))
    phases=startup_phase_data(row)['overview_phases']
    assert [p['label'] for p in phases]==['0.00ms～100.00ms','完成']
    assert phases[0]['status']=='boundary_not_observed'
    row['first_frame_us']=None
    phases=startup_phase_data(row)['overview_phases']
    assert len(phases)==1 and phases[0]['label']=='0.00ms～200.00ms'
    row.update(response_us=21000,first_frame_us=101000)
    row['milestone_evidence']['response']='desktop_owned_swapBuffers_fallback'
    assert [p['label'] for p in startup_phase_data(row)['overview_phases']]==['响应','首帧','完成']


def test_official_startup_flow_groups_nested_work_and_gaps_without_changing_costs():
    from perfsage.startup_flow import official_flow_stages
    names=['JsAbilityStage::LoadModule','未识别','JSPandaFileExecutor::ExecuteFromAbcFile',
           'JsAbilityStage::OnCreate','JsUIAbility::Init','FlushLayoutTask']
    parts=[dict(stage=name,group='首帧',start_us=i*1000,end_us=(i+1)*1000,
                duration_ms=1,causes=[{'title':name}],render_work=[]) for i,name in enumerate(names)]
    grouped=official_flow_stages(parts,'harmony')
    assert [p['stage'] for p in grouped]==['Application & Ability 初始化','Ability / AbilityStage 生命周期','加载绘制首页']
    assert [p['duration_ms'] for p in grouped]==[3,2,1]
    assert [c for p in grouped for c in p['causes']]==[c for p in parts for c in p['causes']]
    assert parts[0]['end_us']==1000
    assert official_flow_stages([dict(parts[0],stage='未识别')],'harmony')[0]['stage']=='阶段边界未确认'


































def demo_provider(tmp_path):
    spec=importlib.util.spec_from_file_location('startup_demo',Path(__file__).resolve().parents[1]/'scripts/demo_startup_analysis.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.DemoProvider(tmp_path/'inputs')




















def test_execution_segments_are_disjoint_and_not_milestone_divisions():
    r=row();r.update(evidence_end_us=150000,slices=[
        dict(id=1,name='parent',path=['parent'],thread_role='main',thread_id=10,thread_name='app',depth=0,start_us=10000,end_us=120000),
        dict(id=2,name='child',path=['parent','child'],thread_role='main',thread_id=10,thread_name='app',depth=1,start_us=20000,end_us=40000)])
    segments=execution_segments(r)[0]['segments']
    assert [s['name'] for s in segments]==['未定位片段','parent','child','parent','未定位片段']
    assert sum(s['end_us']-s['start_us'] for s in segments)==150000
    assert all(a['end_us']==b['start_us'] for a,b in zip(segments,segments[1:]))
    assert 100000 not in [s['start_us'] for s in segments] # first-frame milestone is not a work boundary








