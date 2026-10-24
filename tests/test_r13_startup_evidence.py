"""Raw/export input -> native -> save/reduce/read-only evidence contracts."""
from contextlib import nullcontext
from pathlib import Path
import hashlib,json,os,sqlite3
import pytest
from perfsage import native_unit
from perfsage.vnext.native_execution import _request,_reduce
from perfsage.vnext.native_checkpoints import _save_outcome,_load_outcome
from perfsage.vnext.result_store import write_result,ResultReader
from perfsage.startup_native_report import project
from test_native_parallel_1_sources_scopes import _source,_config
from test_native_presentation import database

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/'tests/fixtures/native_parallel/1/startup-aosp.ftrace'

@pytest.fixture(autouse=True)
def current_candidate():
    path=Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).resolve()
    build=json.loads(path.with_suffix(path.suffix+'.build.json').read_text('utf8'))
    assert hashlib.sha256(path.read_bytes()).hexdigest()==build['artifact_sha256']
    assert 'unit_startup_observations.cpp' in {Path(name).name for name in build['sources']}
    assert all(hashlib.sha256(Path(name).read_bytes()).hexdigest()==value for name,value in build['sources'].items())

def source(path,*,fmt='text_ftrace'):
    return _source('r13-evidence',path,format=fmt,platform='aosp',sha256=hashlib.sha256(path.read_bytes()).hexdigest())

def request(directory,path,*,rows=(),fmt='text_ftrace'):
    descriptor=source(path,fmt=fmt)
    config=_config(startup=dict(application='com.example.app',stop_at_first_frame=True,synthetic=False))
    manifest=dict(run_id='r13-evidence-run',config=config,sources=[descriptor],metrics=[],local_scopes=[],comparison_context={})
    if rows:manifest['window_rows']=list(rows)
    value=_request(manifest,'r13-evidence-unit','r13-evidence-fingerprint',native_unit.implementation_identity(),kind='startup',rows=list(rows))
    value['input_assets']=[dict(descriptor,cache_directory=str(directory/'facts'))]
    return value

def raw(path,*,birth=True,closed=True,package='com.example.app',cookie=0,reused=False,system_outcome='completed-cold'):
    lines=FIXTURE.read_text('utf8').splitlines()
    # Keep one actual process name for PID 1; the source fixture has a legacy
    # system_server-1 comm spelling on its instant event.
    lines=[line.replace('system_server-1-1 ','system_server-1 ') for line in lines]
    if birth:
        lines += [
            'init-9 (9) [000] .... 1.800000000: sched_process_fork: comm=init pid=9 child_comm=system_server child_pid=1',
            'system_server-1 (1) [000] .... 1.850000000: sched_process_fork: comm=system_server pid=1 child_comm=com.example.app child_pid=100',
        ]
    lines += [
        'com.example.app-100 (100) [000] .... 1.900000000: print: B|100|ActivityThreadMain',
        'com.example.app-100 (100) [000] .... 1.910000000: print: E',
        f'system_server-1 (1) [000] .... 1.960000000: print: S|1|launchingActivity#7|{cookie}',
        'com.example.app-100 (100) [000] .... 2.200000000: print: B|100|tail',
        'com.example.app-100 (100) [000] .... 2.210000000: print: E',
    ]
    if closed:
        lines += [f'system_server-1 (1) [000] .... 2.100000000: print: F|1|launchingActivity#7|{cookie}']
    suffix=system_outcome if system_outcome=='failed' else system_outcome+':'+package
    lines += [f'system_server-1 (1) [000] .... 2.110000000: print: C|1|launchingActivity#7:{suffix}']
    if reused:
        lines += ['system_server-1 (1) [000] .... 2.120000000: print: S|1|launchingActivity#7|0',
                  'system_server-1 (1) [000] .... 2.130000000: print: F|1|launchingActivity#7|0']
    lines.sort(key=lambda line:float(line.split(' .... ',1)[1].split(':',1)[0]))
    path.write_text('\n'.join(lines)+'\n',encoding='utf8');return path

def row_of(outcome):
    calculation=outcome['analysis']['startup_calculations']
    assert len(calculation['startups'])==1
    assert calculation==outcome['receipt']['payload']['startup_calculations']
    summary=calculation['startup_evidence_summary']
    assert summary['eligible']==summary['retained']==1 and summary['omitted']==0
    assert 0<summary['derived_reserved_bytes']<=64*1024
    assert 0<summary['string_reserved_bytes']<=16*1024
    assert summary['additional_queries']==summary['new_roots']==0
    return calculation['startups'][0]

def test_raw_same_incarnation_premain_and_complete_ams_outcome_are_additive(tmp_path):
    value=request(tmp_path,raw(tmp_path/'complete.ftrace'))
    original=native_unit.execute(value);row=row_of(original);extra=row['startup_evidence']
    assert extra['schema']=='startup-evidence/1'
    assert extra['pre_main']['status']=='observed'
    assert extra['pre_main']['entries'][0][0]=='ActivityThreadMain'
    assert extra['pre_main']['entries'][0][-1]=='outside_scope'
    assert extra['launch_measurement']['status']=='observed'
    assert extra['launch_measurement']['outcome']=='completed-cold'
    assert extra['launch_measurement']['sequence']==7
    assert extra['launch_measurement']['windows_drawn_proxy'] is None
    assert extra['launch_measurement']['fully_drawn_handler']['status']=='unknown'
    assert row['observation'].get('startup_type','unknown')=='unknown'
    assert row['first_frame_endpoint']['presentation_claim'] is False
    assert row['completion_evidence']=='not_observed'
    reference=_save_outcome(tmp_path/'checkpoints',value,original,nullcontext,lambda:False)
    restored=_load_outcome(reference)
    assert 'diagnostics' not in restored
    assert restored=={key:value for key,value in original.items() if key!='diagnostics'}
    Path(value['input_assets'][0]['path']).unlink()
    reduced=_reduce(value['manifest'],[reference,reference],value['analysis_fingerprint'],value['implementation'],kind='startup',cancelled=lambda:False)
    assert len(reduced['startups'])==1
    assert reduced['startups'][0]['startup_evidence']==extra
    assert reduced['startups'][0]['first_frame_endpoint']==row['first_frame_endpoint']
    assert reduced['startups'][0]['observation']==row['observation']
    write_result(tmp_path/'result.json',reduced)
    saved=ResultReader(tmp_path/'result.json').read()
    assert project(saved)['startups'][0]['startup_evidence']==extra

@pytest.mark.parametrize('options,part',[
    ({'birth':False},'pre_main'),({'birth':False},'launch_measurement'),
    ({'closed':False},'launch_measurement'),({'package':'other.package'},'launch_measurement'),
    ({'cookie':9},'launch_measurement'),({'reused':True},'launch_measurement'),
    ({'system_outcome':'failed'},'launch_measurement'),
])
def test_missing_or_wrong_lifecycle_does_not_certify_startup_work(tmp_path,options,part):
    value=request(tmp_path,raw(tmp_path/'missing.ftrace',**options))
    row=row_of(native_unit.execute(value))
    assert row['startup_evidence'][part]['status']=='unknown'
    assert row['observation'].get('startup_type','unknown')=='unknown'
    assert row['first_frame_endpoint']['presentation_claim'] is False

@pytest.mark.parametrize('options,expected',[
    ({},'observed'),({'app_type':'Dropped Frame'},'unknown'),
    ({'missing':True},'unknown'),({'duplicate':True},'unknown')])
def test_existing_owned_frametimeline_becomes_separate_optional_endpoint(tmp_path,options,expected):
    path=database(tmp_path/'timeline.db',**options)
    window=dict(source_id='r13-evidence',row=1,kind='startup',application_name='com.example.app',start_ms=990,end_ms=1100)
    value=request(tmp_path,path,rows=[window],fmt='trace_streamer_db')
    row=row_of(native_unit.execute(value))
    endpoint=row['startup_evidence']['first_present_endpoint']
    assert endpoint['status']==expected
    assert row['end_ns']==1_100_000_000
    assert row['first_frame_endpoint'].get('presentation_claim',False) is False
    if expected=='observed':
        assert endpoint['timestamp_ns']==1_150_000_000>row['end_ns']
        assert endpoint['target_content_visible'] is None


@pytest.mark.parametrize('kind',['completed-warm','completed-hot','completed-relaunch','completed-same-process','canceled'])
def test_explicit_system_outcome_does_not_override_declared_startup_type(tmp_path,kind):
    value=request(tmp_path,raw(tmp_path/'category.ftrace',system_outcome=kind))
    row=row_of(native_unit.execute(value))
    assert row['startup_evidence']['launch_measurement']['outcome']==kind
    assert row['observation'].get('startup_type','unknown')=='unknown'
    assert row['first_frame_endpoint']['presentation_claim'] is False
    assert row['completion_evidence']=='not_observed'
