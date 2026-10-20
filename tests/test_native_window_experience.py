"""Real production ABI parity with the mature, side-effect-free context oracle."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.experience_impact import classify_experience
from test_native_window_direct import request, window
from test_native_unit_sources_production import TRACE


CASES=[
    ('first_draw',[(10,'FIRST_DRAW_FRAME',1.010,1.011)],'first_window_draw'),
    ('other_thread',[(20,'FIRST_DRAW_FRAME',1.010,1.011)],'visibility_unverified'),
    ('up',[(10,'ACTION_UP',.998,.999)],'first_frame_after_event'),
    ('lifecycle',[(10,'ActivityResume',.998,.999)],'first_frame_after_event'),
    ('old_up',[(10,'ACTION_UP',.400,.401)],'visibility_unverified'),
    ('foreign_up',[(20,'ACTION_UP',.998,.999)],'visibility_unverified'),
    ('intervening',[(10,'ACTION_UP',.994,.995),
        (10,'Choreographer#doFrame 41',.996,.997)],'visibility_unverified'),
    ('click',[(10,'ACTION_DOWN',.990,.991),(10,'ACTION_MOVE',.995,.996),
        (10,'ACTION_MOVE',1.010,1.011)],'click_first_frame'),
    ('too_many_moves',[(10,'ACTION_DOWN',.990,.991)]+
        [(10,'ACTION_MOVE',stamp,stamp+.0001) for stamp in (.992,.994,.996,.998)],'visibility_unverified'),
    ('priority',[(10,'ACTION_UP',.998,.999),(10,'FIRST_DRAW_FRAME',1.010,1.011)],'first_window_draw'),
    ('prediction',[(20,'PredictionError',1.010,1.011)],'isolated_prediction_error'),
    ('name_only',[],'visibility_unverified'),
]


@pytest.mark.parametrize('name,markers,expected',CASES,ids=[case[0] for case in CASES])
def test_native_context_uses_same_source_selected_thread_and_real_markers(tmp_path,name,markers,expected):
    data=request(tmp_path,rows=[window(name='ACTION_UP 点击首帧')])
    lines=TRACE.splitlines(True)
    raw={'functions':{'10':[dict(name='Choreographer#doFrame 42',start_ns=1_001_000_000,end_ns=1_121_000_000)]}}
    for tid,label,start,end in markers:
        lines += ['com.demo.app-%d (%d) [000] .... %.9f: print: %s\n' %
            (tid,tid,stamp,payload) for stamp,payload in
            [(start,'B|%d|%s'%(tid,label)),(end,'E')]]
        raw['functions'].setdefault(str(tid),[]).append(dict(name=label,
            start_ns=round(start*1e9),end_ns=round(end*1e9)))
    lines.sort(key=lambda line:float(re.search(r' ([0-9]+\.[0-9]+):',line).group(1)))
    path=data['manifest']['sources'][0]['path']
    from pathlib import Path
    Path(path).write_text(''.join(lines),encoding='utf8')
    digest=hashlib.sha256(Path(path).read_bytes()).hexdigest()
    for source in data['manifest']['sources']+data['input_assets']:source['sha256']=digest
    outcome=native_unit.execute(data)
    row=outcome['analysis']['window_calculations'][0]
    decision=row['frame_decision']
    assert decision['kind']=='long_frame'
    selected=decision['representative']
    oracle=classify_experience(raw,selected['start_ns'],selected['end_ns'],frames=[selected])
    assert oracle['code']==expected
    assert row['experience_impact']==oracle
    # Context never replaces the common root or upgrades touch to invisibility.
    assert row['details'][0]['primary_conclusion']['mechanism']=='function_load'
    data['input_assets']=outcome['continuation']['assets']
    recovered=native_unit.execute(data)
    assert recovered['analysis']['window_calculations'][0]['experience_impact']==oracle


def test_no_frame_has_unavailable_scope_instead_of_incomplete_identity(tmp_path):
    data=request(tmp_path)
    from pathlib import Path
    path=Path(data['manifest']['sources'][0]['path'])
    path.write_text(TRACE.replace('Choreographer#doFrame','NotAFrame'),encoding='utf8')
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    for source in data['manifest']['sources']+data['input_assets']:source['sha256']=digest
    outcome=native_unit.execute(data)
    row=outcome['analysis']['window_calculations'][0]
    assert row['frame_decision']['kind']=='no_frame'
    assert not row['_native_explanation_coverage_inputs']['expected_scopes']
    assert row['explanation_coverage']['reason']=='window_scope_unavailable'
    assert row['explanation_coverage']['status']=='insufficient'


def test_bounded_fence_adds_uncovered_pre_frame_analysis_without_replacing_long_frame(tmp_path):
    from test_native_fence_window_boundaries import trace
    from test_native_parallel_1_sources_scopes import _execute,_source
    from perfsage.vnext.native_preview_projection import project_previews
    from perfsage.vnext.window_report import _report_windows,_window_finding
    path=trace(tmp_path/'pre-frame.ftrace')
    lines=path.read_text(encoding='utf8').splitlines(True)
    events=[(1.029,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120'),
        (1.030,'print: B|100|Choreographer#doFrame 41'),(1.035,'print: E'),
        (1.036,'print: B|100|CompileBeforeFrame'),(1.054,'print: E')]
    lines += ['com.example.app-100 (100) [000] .... %.9f: %s\n'%(stamp,body) for stamp,body in events]
    lines.sort(key=lambda line:float(re.search(r' ([0-9]+\.[0-9]+):',line).group(1)))
    path.write_text(''.join(lines),encoding='utf8')
    source=_source('pre-frame',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='pre-frame',kind='fence-gap',start_ms=1060,end_ms=1160,
        platform='guest',thread_id=100,refresh_hz=60,application_name='com.example.app')
    outcome=_execute(tmp_path,[source],kind='fence-gap',rows=[row])
    saved=outcome['analysis']['window_calculations'][0]
    assert saved['frame_decision']['kind']=='long_frame'
    supplement=saved['pre_frame_analysis']
    assert supplement['status']=='analyzed'
    assert (supplement['start_ns'],supplement['end_ns'])==(1_035_000_000,1_055_000_000)
    assert supplement['explanations'][0]['id']=='pre_frame_observation'
    assert supplement['trace_evidence']['frame_trace_window']['end_ns']==1_105_000_000
    primary=saved['native_window_conclusion']
    assert primary['mechanism']=='function_load'
    assert not any(item.get('analysis_purpose')=='pre_frame' for item in saved['details'])
    projected=next(_report_windows(project_previews([saved])))
    assert any(item['id']=='pre_frame_observation' for item in projected['explanations'])
    assert projected['interval_trace_evidence']['target']['start_ns']<=1_035_000_000
    report,_=_window_finding(projected)
    assert report['hypotheses'][0]==primary
    assert report['window_evidence']['pre_frame_analysis']['start_ns']==1_035_000_000
    recovered=_execute(tmp_path,[source],kind='fence-gap',rows=[row],input_assets=outcome['continuation']['assets'])
    again=recovered['analysis']['window_calculations'][0]
    assert again['pre_frame_analysis']==supplement
    assert again['native_window_conclusion']==primary and again['frame_count']==saved['frame_count']
