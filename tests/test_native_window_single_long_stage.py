"""Any one admitted drawing/composition frame can select the long-frame branch.

Synthetic traces exercise the production native execute ABI, with no oracle.
"""
import hashlib
from pathlib import Path
import re

import pytest

from test_native_pipeline_long_frame import analyze
from test_native_fence_forward_frame_restore import _make, _window
from perfsage.vnext.window_report import build_fence_window_payload


@pytest.mark.parametrize('duration,expected',[
    (32,'short_frames'),(33.333334,'short_frames'),(33.333335,'long_frame'),(34,'long_frame')])
def test_single_drawframe_duration_selects_branch_and_full_query(tmp_path,duration,expected):
    analysis,window=analyze(tmp_path,[5,5,5,duration])
    decision=window['frame_decision']
    assert decision['kind']==expected
    if expected=='long_frame':
        assert decision['basis']=='pipeline_stage_duration'
        assert decision['representative']['duration_ns']==4000000
        assert decision['pipeline_selection']['trigger_duration_ns']==round(duration*1000000)
        renderer=next(d for d in window['details'] if d['thread_id']==101)
        assert (renderer['start_ns'],renderer['end_ns'])==(1121000000,1121000000+round(duration*1000000))
        assert renderer['hypotheses']
        assert 'native_window_submission' not in window
        target=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))['frame']['items'][0]['target']
        assert target['pipeline_selection']==decision['pipeline_selection']
        assert any('单个绘制或合成阶段时长' in line for line in target['analysis_limitations'])


def test_short_stage_union_cannot_manufacture_a_long_frame(tmp_path):
    _,window=analyze(tmp_path,[32],render_offset_ms=5)
    assert window['frame_decision']['kind']=='short_frames'
    assert not window['frame_decision'].get('pipeline_selection')


@pytest.mark.parametrize('duration,expected',[(59,'long_frame'),(59.000001,'short_frames')])
def test_renderer_must_finish_by_window_end(tmp_path,duration,expected):
    _,window=analyze(tmp_path,[duration])  # Window ends at1060ms, draw starts at1001ms.
    assert window['frame_decision']['kind']==expected


@pytest.mark.parametrize('options',[dict(wrong_process=True),dict(duplicate=True)])
def test_unproven_long_renderer_does_not_select_long_branch(tmp_path,options):
    _,window=analyze(tmp_path,[34],**options)
    assert window['frame_decision']['kind']=='short_frames'


@pytest.mark.parametrize('duration,expected',[(16,'short_frames'),(16.666667,'short_frames'),
    (20,'long_frame'),(40,'long_frame')])
def test_compthread_alone_can_select_long_branch(tmp_path,duration,expected):
    source=_make(tmp_path,fault=None,app=(1055000000,1070000000),
                 render=(1060000000,1065000000))
    path=Path(source['path']);events=[]
    for position,line in enumerate(path.read_text('utf8').splitlines(True)):
        stamp=re.search(r' (\d+\.\d+):',line)
        time=round(float(stamp[1])*1e9)
        if '-302 (300)' in line and 1119990000<=time<=1140010000:
            time=1110000000+(time-1120000000)*duration//20
            line=line[:stamp.start(1)]+f'{time/1e9:.9f}'+line[stamp.end(1):]
        events.append((time,position,line))
    path.write_text(''.join(line for _,_,line in sorted(events)),encoding='utf8')
    source['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    _,window=_window(tmp_path,source)
    decision=window['frame_decision']
    assert decision['kind']==expected
    if expected=='long_frame':
        assert decision['pipeline_selection']['trigger_duration_ns']==round(duration*1000000)
        assert decision['pipeline_selection']['threshold_ns']==16666667
        assert decision['representative']['duration_ns']==15000000
        composition=next(d for d in window['details'] if d['thread_id']==302)
        assert (composition['start_ns'],composition['end_ns'])==(1110000000,1110000000+round(duration*1000000))
        assert composition['hypotheses']


def test_existing_long_main_keeps_representative_priority(tmp_path):
    _,window=analyze(tmp_path,[5,50],main_ms=40)
    assert window['frame_decision']['kind']=='long_frame'
    assert window['frame_decision']['basis']=='frame_duration'


def test_many_short_candidates_do_not_hide_one_long_renderer(tmp_path):
    _,window=analyze(tmp_path,[5]*99+[34],reuse_identity=True)
    assert window['frame_decision']['kind']=='long_frame'
    assert window['frame_decision']['pipeline_selection']['trigger_duration_ns']==34000000
