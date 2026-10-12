import json
import os
from pathlib import Path
import pytest
from perfsage.stage_cache_vnext import StageCache
from perfsage.vnext import window_analysis,window_report
from test_window_task_protocol import request
from perfsage.vnext.engine import _configuration


def test_failed_windows_are_not_zero_frame_observations(tmp_path,monkeypatch):
    rows=request(tmp_path)
    def fail(*args):raise ValueError('Trace parse failed')
    monkeypatch.setattr(window_analysis,'_analyze_one_trace',fail)
    output=tmp_path/'output'
    window_analysis.run_window_rows(rows,output,kind='fence-gap',analysis_config=_configuration(None),allow_partial=True)
    result=json.loads((output/'result.json').read_text(encoding='utf-8'))
    assert result['status']=='failed'
    finding,_=window_report._window_finding(result['windows'][0])
    assert finding['hypotheses'][0]['status']=='unchecked'
    payload=window_report.build_fence_window_payload(result)
    target=payload['frame']['items'][0]['target']
    assert target['root_cause']=='区间分析失败'
    assert '不能把缺失计为0' in target['analysis_results'][0]['evidence']
    html=(output/'report.html').read_text(encoding='utf-8')
    assert json.dumps('区间分析失败',ensure_ascii=True)[1:-1] in html or '区间分析失败' in html
    assert '候选绘帧 0 帧；RenderThread swapBuffers 0 次' not in target['analysis_results'][0]['evidence']


def test_invalid_trace_windows_are_successfully_skipped_once(tmp_path,monkeypatch):
    from perfsage.trace_validity import InvalidTraceError
    rows=request(tmp_path);rows.append(dict(rows[0],row=2))
    def empty(*args):raise InvalidTraceError('no events')
    monkeypatch.setattr(window_analysis,'_analyze_one_trace',empty)
    output=tmp_path/'output'
    window_analysis.run_window_rows(rows,output,kind='fence-gap',analysis_config=_configuration(None),allow_partial=True)
    result=json.loads((output/'result.json').read_text(encoding='utf-8'))
    assert result['status']=='completed' and result['invalid_traces']==1
    assert all(row['status']=='skipped_invalid' for row in result['windows'])
    payload=window_report.build_fence_window_payload(result)
    assert payload['frame']['items']==[]
    assert '存在 1 份无效 Trace' in (output/'report.html').read_text(encoding='utf-8')


@pytest.mark.skipif(os.name!='nt',reason='Windows artifact path regression')
def test_full_key_artifact_over_max_path_roundtrips(tmp_path):
    # SQLite and its directory stay under MAX_PATH; full artifact plus .tmp
    # exceeds it, matching the actual portal failure layout.
    root=tmp_path
    while len(str(root.absolute()))<150:root=root/'nested-directory'
    root.mkdir(parents=True)
    cache=StageCache(root/('a'*64+'.sqlite'),inline_bytes=1)
    key=cache.identity('facts','1',{})
    assert len(str(cache._artifact_path(key)))>260
    cache._store(key,{'payload':'x'*2000})
    assert cache._lookup_key(key)[0]=={'payload':'x'*2000}


def test_outside_trace_does_not_report_zero_frames_or_success(tmp_path,monkeypatch):
    rows=request(tmp_path)
    def outside(path,windows,*args):
        return [dict(window=window,status='outside_trace',conclusion='时间区间不在 Trace 内',
                     trace_bounds_ms=[100,200],frame_count=0,details=[],findings=[],fence_markers=[])
                for window in windows]
    monkeypatch.setattr(window_analysis,'_analyze_one_trace',outside)
    output=tmp_path/'output'
    window_analysis.run_window_rows(rows,output,kind='fence-gap',analysis_config=_configuration(None),allow_partial=True)
    result=json.loads((output/'result.json').read_text(encoding='utf-8'))
    assert result['status']=='failed'
    finding,status=window_report._window_finding(result['windows'][0])
    assert status=='unchecked' and finding['window_evidence']['frame_count'] is None
    payload=window_report.build_fence_window_payload(result)
    target=payload['frame']['items'][0]['target']
    assert target['root_cause']=='时间区间不在 Trace 内'
    assert '100～200 ms' in target['analysis_results'][0]['evidence']
    assert 'swapBuffers 0 次' not in target['analysis_results'][0]['evidence']
    coverage=payload['progressive_diagnosis']['analysis_coverage']
    assert coverage['analyzed']==0 and coverage['outside_trace']==1
