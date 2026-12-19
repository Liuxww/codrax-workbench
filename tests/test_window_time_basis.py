"""Exact requested coordinates survive input admission and native resolution."""
import hashlib
import json
import re
from decimal import Decimal

import pytest
from perfsage.workbench.assistant import requested_time_range,validate_plan
from perfsage.vnext.window_inputs import validate_window_rows
from test_native_fence_window_boundaries import trace
from test_native_parallel_1_sources_scopes import _execute, _source
from test_workbench_app import service


@pytest.mark.parametrize('message,basis',[
    ('分析第5-6秒','trace-relative'),('Trace开始后5到6秒','trace-relative'),
    ('分析内核时间5000到6000秒','trace-local'),('Trace时间轴5-6秒','trace-local'),
    ('分析5-6秒','trace-auto'),('分析13762到13763秒','trace-auto')])
def test_language_preserves_requested_coordinate_basis(message,basis):
    value=requested_time_range(message)
    assert value['time_basis']==basis
    assert int(value['end_ns'])>int(value['start_ns'])


@pytest.mark.parametrize('message,basis',[
    ('分析5–6秒','trace-auto'),('分析这份Trace5–6秒','trace-auto'),
    ('分析第 5-6秒','trace-relative'),
    ('分析第 5–6秒','trace-relative'),('分析第\t5–第 6秒','trace-relative'),
    ('分析内核5–6秒','trace-local')])
def test_unicode_dash_and_spaced_ordinal_survive_real_validate_plan(message,basis):
    parameters=validate_plan({'action':'analysis'},message)['parameters']
    assert parameters['analysis_kind']=='fence-gap'
    assert parameters['time_range']==dict(start_ms=5000,end_ms=6000,
        start_ns='5000000000',end_ns='6000000000',time_basis=basis)


@pytest.mark.parametrize('message',[
    '分析第-5–6秒','分析第 5–-6秒','分析-5–6秒','分析5–-6秒',
    '分析第–5–6秒','分析第 5––6秒','分析–5–6秒','分析5––6秒'])
def test_unicode_separator_negative_range_cannot_fall_back_to_whole_trace(message):
    with pytest.raises(ValueError):validate_plan({'action':'analysis'},message)


@pytest.mark.parametrize('message',['版本v5–6秒','版本xtrace5–6秒'])
def test_literal_trace_prefix_does_not_admit_arbitrary_version_prefix(message):
    assert requested_time_range(message) is None


@pytest.mark.parametrize('phrase,basis',[
    ('5–6秒','trace-auto'),('第 5–6秒','trace-relative'),('内核5–6秒','trace-local')])
def test_unicode_window_http_stream_and_queued_request_keep_exact_basis(service,phrase,basis):
    from test_assistant_scope_regressions import _published_job
    app,client,headers,project,_=service
    data,profile,_=_published_job(service)
    message=data['id'][-8:]+'帮我分析这份Trace'+phrase+'间的丢帧问题'
    response=client.post('/api/workbench/v1/assistant/stream',headers=headers,
        json=dict(message=message,profile_id=profile))
    events=[json.loads(line) for line in response.text.splitlines()]
    assert not [event for event in events if event['type']=='error']
    result=next(event['result'] for event in events if event['type']=='result')
    interval=result['plan']['parameters']['time_range']
    assert interval==dict(start_ms=5000,end_ms=6000,start_ns='5000000000',
                         end_ns='6000000000',time_basis=basis)
    with app.state.store.db() as db:
        asset=db.execute('SELECT id FROM assets WHERE dataset_id=?',(data['id'],)).fetchone()[0]
    submitted=client.post('/api/workbench/v1/projects/'+project['id']+'/jobs',headers=headers,
        json=dict(request_key='unicode-window',profile_id=profile,dataset_ids=[data['id']],kind='fence-gap',
            windows=[dict(interval,asset_id=asset,application_name='com.example.app')]))
    assert submitted.status_code==202,submitted.text
    with app.state.store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(submitted.json()['id'],)).fetchone()[0])
    assert {key:frozen['windows'][0][key] for key in interval}==interval


def test_exact_language_nanoseconds_do_not_pass_through_float():
    value=requested_time_range('内核10000000.000000999到10000000.000001001秒')
    assert value['start_ns']=='10000000000000000'
    assert value['end_ns']=='10000000000001000'
    with pytest.raises(ValueError,match='同一微秒'):
        requested_time_range('内核10000000.000000001到10000000.000000002秒')
    with pytest.raises(ValueError):requested_time_range('第2到1秒')
    with pytest.raises(ValueError):requested_time_range('第1.0000000001到2秒')
    with pytest.raises(ValueError):requested_time_range('第1到2秒，内核时间')
    with pytest.raises(ValueError):requested_time_range('分析第-5到6秒')
    with pytest.raises(ValueError):requested_time_range('分析第5到-6秒')
    with pytest.raises(ValueError):requested_time_range('分析第5秒')


def _case(tmp_path,source_id='time',offset=0,tail=False):
    path=trace(tmp_path/(source_id+'.ftrace'),fence_serial_delta=100)
    rows=path.read_text(encoding='utf-8').splitlines(True)
    rows.insert(0,'com.example.app-100 (100) [100] .... 1.000000000: print: C|100|origin|1\n')
    if tail:rows.append('com.example.app-100 (100) [100] .... 3.000000000: print: C|100|tail|1\n')
    if offset:
        rows=[re.sub(r' (\d+\.\d+):',lambda m:' '+format(Decimal(m.group(1))+offset,'.9f')+':',line) for line in rows]
    path.write_text(''.join(rows),encoding='utf-8')
    return _source(source_id,path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def _row(source_id='time',**extra):
    return dict(row=2,source_id=source_id,kind='fence-gap',start_ms=1060,end_ms=1160,
                thread_id=100,application_name='com.example.app',**extra)


def test_relative_local_and_auto_share_exact_native_and_raw_interval(tmp_path):
    source=_case(tmp_path)
    old=_execute(tmp_path,[source],kind='fence-gap',rows=[_row()])['analysis']
    for basis,start,end,resolved in [('trace-relative',60,160,'trace-relative'),
                                   ('trace-local',1060,1160,'trace-local'),
                                   ('trace-auto',60,160,'trace-relative'),
                                   ('trace-auto',1060,1160,'trace-local')]:
        row=_row();row.update(start_ms=start,end_ms=end,time_basis=basis,
                             start_ns=str(start*1000000),end_ns=str(end*1000000))
        analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
        window=analysis['window_calculations'][0]
        raw=window['raw_trace_window']
        assert (raw['start_ns'],raw['end_ns'])==(1060000000,1160000000)
        original=window['window'] if 'window' in window else window
        # The observation retained by the planning receipt is the shared row.
        receipt=analysis['external_frame_resolution'][0]['observation']['time_range_resolution']
        assert receipt==dict(requested_time_basis=basis,resolved_time_basis=resolved,
                             trace_origin_ns='1000000000',trace_last_ns='1180000000',
                             start_ns='1060000000',end_ns='1160000000')
        assert window['frame_decision']==old['window_calculations'][0]['frame_decision']
        assert raw==old['window_calculations'][0]['raw_trace_window']


def test_each_source_uses_own_store_origin(tmp_path):
    sources=[_case(tmp_path,'one'),_case(tmp_path,'two',offset=100)]
    rows=[]
    for i,source in enumerate(sources,2):
        row=_row(source['source_id']);row.update(row=i,start_ms=60,end_ms=160,time_basis='trace-relative')
        rows.append(row)
    windows=_execute(tmp_path,sources,kind='fence-gap',rows=rows)['analysis']['window_calculations']
    assert [(w['raw_trace_window']['start_ns'],w['raw_trace_window']['end_ns']) for w in windows]==[
        (1060000000,1160000000),(101060000000,101160000000)]


def test_large_native_origin_addition_truncates_endpoints(tmp_path):
    # Stay within the existing native fact/query kMaxExact (2**53-1)
    # contract; this change does not widen the kernel's timestamp domain.
    source=_case(tmp_path,offset=7999999)
    row=_row();row.update(start_ms=0.000999,end_ms=0.001001,
        start_ns='999',end_ns='1001',time_basis='trace-relative')
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    raw=analysis['window_calculations'][0]['raw_trace_window']
    assert (raw['start_ns'],raw['end_ns'])==(8000000000000000,8000000000001000)
    receipt=analysis['external_frame_resolution'][0]['observation']['time_range_resolution']
    assert receipt['trace_origin_ns']=='8000000000000000'


def test_auto_zero_origin_has_one_identical_mapping(tmp_path):
    source=_case(tmp_path,offset=-1)
    row=_row();row.update(start_ms=60,end_ms=160,time_basis='trace-auto')
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    receipt=analysis['external_frame_resolution'][0]['observation']['time_range_resolution']
    assert receipt['resolved_time_basis']=='trace-local' and receipt['trace_origin_ns']=='0'
    assert analysis['window_calculations'][0]['raw_trace_window']['start_ns']==60000000


def test_explicit_basis_without_proven_source_is_rejected(tmp_path):
    source=_case(tmp_path)
    row=_row('missing');row['time_basis']='trace-relative'
    with pytest.raises(Exception,match='window_time_source_identity_unavailable'):
        _execute(tmp_path,[source],kind='fence-gap',rows=[row])


def test_invalid_later_window_cannot_return_partial_first_window(tmp_path):
    source=_case(tmp_path)
    bad=_row();bad.update(row=3,time_basis='trace-relative',start_ms=5000,end_ms=6000)
    with pytest.raises(Exception,match='window_time_outside_trace'):
        _execute(tmp_path,[source],kind='fence-gap',rows=[_row(),bad])


def test_old_excel_keeps_local_coordinates_and_no_new_basis(tmp_path):
    from test_vnext_window_inputs import _workbook
    from perfsage.vnext.window_inputs import read_windows
    source=_case(tmp_path)
    path=tmp_path/'old.xlsx'
    _workbook(path,trace=source['path'],start=1060,end=1160)
    row=read_windows(path)[0]
    assert 'time_basis' not in row
    row.update(source_id=source['source_id'],thread_id=100,application_name='com.example.app')
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    assert analysis['window_calculations'][0]['raw_trace_window']['start_ns']==1060000000
    assert 'time_range_resolution' not in analysis['external_frame_resolution'][0]['observation']


@pytest.mark.parametrize('basis,start,end,exact,error',[
    ('trace-auto',1060,1160,None,'window_time_basis_ambiguous'),
    ('trace-relative',-1,20,None,'window_time_invalid_half_open_range'),
    ('trace-relative',160,60,None,'window_time_invalid_half_open_range'),
    ('trace-relative',2000,2100,None,'window_time_outside_trace'),
    ('trace-local',60,160,None,'window_time_outside_trace'),
    ('guess',60,160,None,'window_time_basis_invalid'),
    ('trace-relative',60,160,'12x','window_time_invalid_half_open_range'),
    ('trace-relative',60,160,'9223372036854775808','window_time_invalid_half_open_range'),
])
def test_invalid_or_ambiguous_coordinates_fail_without_partial_analysis(tmp_path,basis,start,end,exact,error):
    source=_case(tmp_path,tail=True)
    row=_row();row.update(time_basis=basis,start_ms=start,end_ms=end)
    if exact is not None:row.update(start_ns=exact,end_ns='160000000')
    with pytest.raises(Exception,match=error):_execute(tmp_path,[source],kind='fence-gap',rows=[row])
    # The failed native planning request does not poison the decoded Store.
    assert _execute(tmp_path,[source],kind='fence-gap',rows=[_row()])['analysis']['window_calculations']


def test_structured_window_truncates_before_queueing():
    old=dict(trace='one.ftrace',application_name='app',start_ms=1.001999,end_ms=1.002001)
    row=validate_window_rows([old])[0]
    assert (row['start_ms'],row['end_ms'])==(1.001,1.002)
    exact=validate_window_rows([dict(old,time_basis='trace-local',
        start_ns='1001999',end_ns='1002001')])[0]
    assert (exact['start_ns'],exact['end_ns'])==('1001000','1002000')
    with pytest.raises(ValueError,match='microsecond'):
        validate_window_rows([dict(old,end_ms=1.0019999)])


def test_old_structured_window_remains_unlabelled_local():
    old=dict(trace='one.ftrace',application_name='app',start_ms=1060,end_ms=1160)
    row=validate_window_rows([old])[0]
    assert 'time_basis' not in row and 'start_ns' not in row
    for invalid in ('bogus','',None):
        with pytest.raises(ValueError):validate_window_rows([dict(old,time_basis=invalid)])


def test_http_queued_request_retains_exact_basis_and_native_resolves_it(service,tmp_path,monkeypatch):
    app,client,headers,project,_=service
    from perfsage.workbench.inputs import prepare_dataset
    source=_case(tmp_path)
    from pathlib import Path
    content=Path(source['path']).read_bytes()
    base='/api/workbench/v1/projects/'+project['id']
    data=client.post(base+'/uploads',params={'name':'time.ftrace'},content=content,headers=headers).json()
    prepared=prepare_dataset(app.state.store,data['id'])
    asset=prepared['entries'][0]['asset_id']
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    time=dict(start_ms=60,end_ms=160,start_ns='60000000',end_ns='160000000',time_basis='trace-relative')
    response=client.post(base+'/jobs',headers=headers,json=dict(request_key='time-basis-real',
        dataset_ids=[data['id']],profile_id=profile,kind='fence-gap',
        windows=[dict(time,asset_id=asset,application_name='com.example.app')]))
    assert response.status_code==202,response.text
    with app.state.store.db() as db:
        saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(response.json()['id'],)).fetchone())
    frozen=json.loads(saved['request'])
    window=frozen['windows'][0]
    assert {k:window[k] for k in time}==time
    # Execute the production worker's input assembly, intercepting only task
    # scheduling; then use its exact rows in the real native ABI call.
    from perfsage.workbench import worker
    from perfsage.vnext import tasks
    captured={}
    def submit(*args,**kwargs):captured.update(kwargs);captured['args']=args;return {'status':'queued'}
    monkeypatch.setattr(tasks,'submit_window_task',submit)
    saved.update(attempt=1,engine_request_id='time-native',projection='{}')
    monkeypatch.setattr(worker,'save_projection',lambda *a,**k:None)
    monkeypatch.setattr(worker,'cancellation_requested',lambda *a,**k:False)
    worker.submit_analysis(app.state.store,saved,frozen)
    rows=captured.get('rows') or captured.get('windows') or next((x for x in captured['args'] if isinstance(x,list) and x and isinstance(x[0],dict)),None)
    assert rows and rows[0]['time_basis']=='trace-relative'
    row=dict(rows[0]);row.update(source_id=source['source_id'],thread_id=100)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    assert analysis['window_calculations'][0]['raw_trace_window']['start_ns']==1060000000
