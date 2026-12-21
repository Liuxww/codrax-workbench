import hashlib
import sqlite3

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.application_checks import application_checks
from test_native_parallel_1_sources_scopes import _source,_config,STARTUP_TRACE
from test_native_fence_application_load import trace,window_trace
from test_native_result_stream import without_probe_timings


def test_rs_fallback_is_not_an_application_warning():
    checks=[dict(application_check=dict(requested_application=app,source_id=side,
        analysis_kind='trace',status='insufficient_evidence',selection='default_analysis'))
        for app in ('render_service','com.example.app') for side in ('target','baseline')]
    rows=application_checks(dict(frame_inventory=dict(source_counts=checks)))
    assert [(row['requested_application'],row['source_id']) for row in rows]==[
        ('com.example.app','target'),('com.example.app','baseline')]


def execute(tmp_path,path,app=None,kind='trace',rows=(),configuration=None):
    config=_config() if configuration is None else configuration
    if app is not None:config['application_name']=app
    source=_source('s',path,platform='aosp',
        format='openharmony_sys_export' if path.suffix=='.db' else 'text_ftrace',
        sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    manifest=dict(run_id='requested-app',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'requested-app','test',native_unit.implementation_identity(),kind=kind,rows=rows)
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    result=native_unit.execute(request)['analysis']
    result.setdefault('findings',result.get('scope_findings',[]))
    return result


def check(result):
    return result['frame_inventory']['source_counts'][0]['application_check']


@pytest.mark.parametrize('app',['微信','WeChat','com.tencent.mm'])
def test_existing_requested_jank_only_investigates_that_application(tmp_path,app):
    result=execute(tmp_path,trace(tmp_path/'apps.db'),app)
    assert check(result)['status']=='observed'
    assert check(result)['selection']=='requested_application'
    assert result['frame_inventory']['frame_count']==1
    assert result['findings']
    assert {row['thread_id'] for row in result['findings']}=={1000}
    assert '仅分析该应用' in application_checks(result)[0]['message']


def test_no_requested_application_keeps_default_findings(tmp_path):
    path=trace(tmp_path/'missing.db')
    before=execute(tmp_path,path)
    after=execute(tmp_path,path,'com.not.recorded')
    assert check(after)['status']=='application_not_observed'
    assert check(after)['selection']=='default_analysis'
    assert after['metrics']==before['metrics']
    assert after['findings']==before['findings']


def test_requested_app_without_jank_keeps_default_analysis_and_records_negative_check(tmp_path):
    path=trace(tmp_path/'normal.db')
    with sqlite3.connect(path) as db:db.execute('UPDATE callstack SET dur=20000000 WHERE id=11')
    before=execute(tmp_path,path)
    after=execute(tmp_path,path,'微信')
    assert check(after)['status']=='no_jank_observed'
    assert check(after)['requested_problem_count']==0
    assert after['metrics']==before['metrics']
    assert after['findings']==before['findings']


def test_no_detectable_frames_is_insufficient_not_no_jank(tmp_path):
    path=trace(tmp_path/'no-frame.db')
    with sqlite3.connect(path) as db:db.execute('DELETE FROM callstack WHERE callid=1')
    result=execute(tmp_path,path,'微信')
    assert check(result)['status']=='insufficient_evidence'
    assert check(result)['selection']=='default_analysis'


def test_package_tail_fifteen_matches_without_arbitrary_substring_matching(tmp_path):
    path=trace(tmp_path/'suffix.db');package='com.example.verylongapplication'
    with sqlite3.connect(path) as db:
        db.execute('UPDATE thread SET name=? WHERE tid=1000',(package[-15:],))
        db.execute('UPDATE process SET name=? WHERE pid=1000',(package[-15:],))
    result=execute(tmp_path,path,package)
    assert check(result)['status']=='observed'
    assert {r['thread_id'] for r in result['findings']}=={1000}
    wrong=execute(tmp_path,path,'longapplication.extra')
    assert check(wrong)['selection']=='default_analysis'


def test_colliding_suffixes_keep_default_and_report_ambiguity(tmp_path):
    path=trace(tmp_path/'ambiguous.db');package='com.example.verylongapplication'
    with sqlite3.connect(path) as db:
        db.execute('UPDATE thread SET name=? WHERE tid IN (1000,2000)',(package[-15:],))
        db.execute('UPDATE process SET name=? WHERE pid IN (1000,2000)',(package[-15:],))
    result=execute(tmp_path,path,package)
    assert check(result)['status']=='application_identity_ambiguous'
    assert check(result)['selection']=='default_analysis'


def startup_trace(path):
    original=STARTUP_TRACE.read_text('utf8')
    other=''.join(line.replace('100','200').replace('101','201') for line in original.splitlines(True)
        if line.startswith(('com.example.app-','RenderThread-'))).replace('com.example.app','com.other.app')
    import re
    lines=(original.replace('com.example.app','com.tencent.mm')+other).splitlines(True)
    path.write_text(''.join(sorted(lines,key=lambda line:float(re.search(r'(\d+\.\d+):',line)[1]))),encoding='utf8')
    return path


def test_requested_startup_only_keeps_that_application(tmp_path):
    result=execute(tmp_path,startup_trace(tmp_path/'startup.ftrace'),'微信','startup')
    assert check(result)['status']=='observed'
    assert {r['application_name'] for r in result['startup_calculations']['startups']}=={'com.tencent.mm'}


def test_missing_requested_startup_preserves_other_app_startup_result(tmp_path):
    path=startup_trace(tmp_path/'startup.ftrace')
    before=execute(tmp_path,path,kind='startup')
    after=execute(tmp_path,path,'com.missing.app','startup')
    assert check(after)['selection']=='default_analysis'
    assert without_probe_timings(after['startup_calculations'])==without_probe_timings(before['startup_calculations'])


def test_app_in_trace_without_startup_is_explicitly_recorded(tmp_path):
    result=execute(tmp_path,trace(tmp_path/'no-startup.db'),'微信','startup')
    assert check(result)['status']=='no_startup_observed'
    assert result['startup_calculations']['status']=='PASS'


def test_partial_startup_is_not_misreported_as_absent(tmp_path):
    path=startup_trace(tmp_path/'partial.ftrace')
    path.write_text(''.join(line for line in path.read_text('utf8').splitlines(True)
        if 'QueuedBuffer - com.tencent.mm' not in line),encoding='utf8')
    result=execute(tmp_path,path,'微信','startup')
    assert check(result)['status'] in ('startup_evidence_incomplete','insufficient_evidence')
    assert '无法确认' in application_checks(result)[0]['message']


def test_selecting_later_application_remaps_metric_associations(tmp_path):
    result=execute(tmp_path,trace(tmp_path/'second.db'),'com.example.other')
    assert check(result)['status']=='observed'
    assert {r['thread_id'] for r in result['findings']}=={2000}
    assert all(0<=r['metric_index']<len(result['metrics']) for r in result['metric_associations'] if 'metric_index' in r)
    assert all(0<=r['frame_index']<result['frame_inventory']['frame_count'] for r in result['metric_associations'] if 'frame_index' in r)


def window_row(start=1095,end=1110):
    return dict(row=2,source_id='s',start_ms=start,end_ms=end,application_name='自动识别',platform='guest',refresh_hz=60)


def test_fence_window_requested_app_overrides_busiest_other_app(tmp_path):
    result=execute(tmp_path,trace(tmp_path/'window.db',wechat_load=20_000_000),'微信','fence-gap',[window_row()])
    decision=result['window_calculations'][0]['frame_decision']
    assert {r['thread_id'] for r in decision['candidate_frames']}=={1000}
    assert check(result)['status']=='observed'


@pytest.mark.parametrize('package',['com.tencent.mm','com.example.verylongapplication'])
def test_fence_window_without_requested_frames_restores_default_analysis(tmp_path,package):
    path=trace(tmp_path/'fallback-window.db',wechat_load=20_000_000)
    with sqlite3.connect(path) as db:
        db.execute('UPDATE thread SET name=? WHERE tid=1000',(package[-15:],))
        db.execute('UPDATE process SET name=? WHERE pid=1000',(package[-15:],))
        db.execute('UPDATE callstack SET dur=20000000 WHERE id=11')
    rows=[window_row(1110,1120)]
    before=execute(tmp_path,path,kind='fence-gap',rows=rows)
    result=execute(tmp_path,path,package,'fence-gap',rows)
    decision=result['window_calculations'][0]['frame_decision']
    assert decision==before['window_calculations'][0]['frame_decision']
    assert {r['thread_id'] for r in decision['candidate_frames']}=={2000}
    assert without_probe_timings(result['findings'])==without_probe_timings(before['findings'])
    assert check(result)['selection']=='default_analysis'
    assert check(result)['status']=='no_application_frame_in_window'


@pytest.mark.parametrize('label',['自动识别','com.missing.app'])
def test_fence_window_missing_application_restores_default_analysis(tmp_path,label):
    path=window_trace(tmp_path/'missing-window.db')
    rows=[dict(window_row(),application_name=label)]
    before=execute(tmp_path,path,kind='fence-gap',rows=rows)
    after=execute(tmp_path,path,'com.missing.app','fence-gap',rows)
    assert before['findings']
    assert before['window_calculations'][0]['frame_decision']['candidate_frames']
    assert without_probe_timings(after['window_calculations'])==without_probe_timings(before['window_calculations'])
    assert without_probe_timings(after['findings'])==without_probe_timings(before['findings'])
    assert check(after)['status']=='application_not_observed'
    assert check(after)['selection']=='default_analysis'


def test_fence_window_application_fallback_preserves_explicit_thread(tmp_path):
    path=trace(tmp_path/'explicit-thread.db')
    with sqlite3.connect(path) as db:
        db.execute('UPDATE callstack SET dur=20000000 WHERE id=11')
    rows=[dict(window_row(1110,1120),thread_id=1000)]
    before=execute(tmp_path,path,kind='fence-gap',rows=rows)
    after=execute(tmp_path,path,'com.missing.app','fence-gap',rows)
    decision=after['window_calculations'][0]['frame_decision']
    assert decision['candidate_frames']==[]
    assert decision['application_selection']['selected_thread_id']==1000
    assert decision['application_selection']['method']=='explicit_thread'
    assert after['findings']==before['findings']


def test_system_thread_name_is_not_admitted_as_requested_application(tmp_path):
    result=execute(tmp_path,trace(tmp_path/'system-name.db'),'Android.Anim')
    assert check(result)['status']=='application_not_observed'
    assert check(result)['selection']=='default_analysis'


@pytest.mark.parametrize('label',['com.missing.app','自动识别'])
def test_missing_requested_startup_window_keeps_default_startup(tmp_path,label):
    path=tmp_path/'startup-window.ftrace';path.write_bytes(STARTUP_TRACE.read_bytes())
    row=dict(row=2,source_id='s',start_ms=1970,end_ms=2040,
             application_name='com.example.app',platform='aosp')
    before=execute(tmp_path,path,kind='startup',rows=[row])
    assert before['startup_calculations']['startups']
    after=execute(tmp_path,path,'com.missing.app','startup',[dict(row,application_name=label)])
    assert check(after)['selection']=='default_analysis'
    actual=after['startup_calculations']['startups'];expected=before['startup_calculations']['startups']
    assert [(r['application_name'],r['start_ns'],r['end_ns']) for r in actual]==[(r['application_name'],r['start_ns'],r['end_ns']) for r in expected]
    assert [(r['thread_id'],r['start_ns'],r['end_ns']) for r in after['findings']]==[(r['thread_id'],r['start_ns'],r['end_ns']) for r in before['findings']]


def test_requested_startup_window_uses_shared_application_matching(tmp_path):
    path=tmp_path/'wechat-startup.ftrace'
    path.write_text(STARTUP_TRACE.read_text('utf8').replace('com.example.app','com.tencent.mm'),encoding='utf8')
    row=dict(row=2,source_id='s',start_ms=1970,end_ms=2040,application_name='微信',platform='aosp')
    result=execute(tmp_path,path,'微信','startup',[row])
    assert check(result)['status']=='observed'
    assert result['startup_calculations']['startups']


def test_inherited_startup_filter_does_not_erase_default_results(tmp_path):
    path=tmp_path/'inherited.ftrace';path.write_bytes(STARTUP_TRACE.read_bytes())
    config=_config();config['_native_startup_execution']={'application':'com.missing.app'}
    result=execute(tmp_path,path,'com.missing.app','startup',configuration=config)
    assert check(result)['selection']=='default_analysis'
    assert result['startup_calculations']['startups']
    assert {r['application_name'] for r in result['startup_calculations']['startups']}=={'com.example.app'}


def test_requested_app_without_startup_keeps_other_startup_in_window(tmp_path):
    path=tmp_path/'no-target-startup.ftrace'
    path.write_text(STARTUP_TRACE.read_text('utf8')+
        'com.target.app-777 ( 777) [001] .... 2.015000000: print: B|777|ordinaryWork\n'
        'com.target.app-777 ( 777) [001] .... 2.018000000: print: E\n',encoding='utf8')
    row=dict(row=2,source_id='s',start_ms=1970,end_ms=2040,application_name='com.target.app',platform='aosp')
    result=execute(tmp_path,path,'com.target.app','startup',[row])
    assert check(result)['selection']=='default_analysis'
    assert check(result)['status'] in ('no_startup_observed','insufficient_evidence')
    assert {r['application_name'] for r in result['startup_calculations']['startups']}=={'com.example.app'}


def test_ambiguous_requested_startup_keeps_unique_default_window_application(tmp_path):
    import re
    package='com.first.collision.shared.app';original=STARTUP_TRACE.read_text('utf8')
    lines=original.splitlines(True)
    for pid in (200,300):
        for line in original.splitlines(True):
            if not line.startswith(('com.example.app-','RenderThread-')):continue
            line=re.sub(r'(?<!\d)(100|101)(?!\d)',lambda m:str(pid+int(m[1])-100),line)
            lines.append(line.replace('com.example.app',package[-15:]))
    lines.sort(key=lambda line:float(re.search(r'(\d+\.\d+):',line)[1]))
    path=tmp_path/'ambiguous-startup-window.ftrace';path.write_text(''.join(lines),encoding='utf8')
    row=dict(row=2,source_id='s',start_ms=1970,end_ms=2040,application_name='com.example.app',platform='aosp')
    before=execute(tmp_path,path,kind='startup',rows=[row])
    after=execute(tmp_path,path,package,'startup',[row])
    assert check(after)['status']=='application_identity_ambiguous'
    assert check(after)['selection']=='default_analysis'
    assert len(before['startup_calculations']['startups'])==1
    assert {r['application_name'] for r in after['startup_calculations']['startups']}=={'com.example.app'}
