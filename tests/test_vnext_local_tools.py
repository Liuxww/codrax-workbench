import json
from pathlib import Path

from perfsage.vnext.local_tools import collect, apply_scopes, io_converter_config
from perfsage.vnext.engine import create_run, analyze_run


def test_repeated_operation_names_keep_execution_order_and_duplicate_identity():
    from perfsage.vnext.local_tools import _ordered_scopes
    def row(start,end,side='target'):
        return dict(side=side,data_directory='/data',test_case_name='case',
                    test_case_execution_id='1',operation_name='scroll',start_us=start,end_us=end)
    rows=[row(20,30),row(0,10),row(10,20),row(10,20),row(0,10,'baseline')]
    _ordered_scopes(rows)
    assert [r['operation_index'] for r in rows]==[3,1,2,2,1]


def test_exact_case_scope_identity_precedes_directory_and_source_id(tmp_path):
    from perfsage.vnext.local_tools import _source_matches
    root=tmp_path/'version'
    source=dict(source_id='one',side='target',path=str(root/'browse_123'/'hitrace'/'a.sys'),
                case_directory=str(root/'browse_123'),data_directory=str(root))
    scope=dict(source_id='one',side='target',data_directory=str(root),
               test_case_name='browse',test_case_execution_id='123',start_us=0,end_us=20)
    assert _source_matches(scope,source)
    for changed in (dict(test_case_name='other'),dict(test_case_execution_id='456'),
                    dict(side='baseline'),dict(source_id='other')):
        wrong=dict(scope,**changed)
        assert not _source_matches(wrong,source)
        observations=[dict(source_id='one',start_ns=1000,end_ns=2000,scope={})]
        apply_scopes(observations,[source],[wrong])
        assert observations[0]['scope']=={}


def test_scope_rows_preserve_explicit_source_id(tmp_path):
    from perfsage.vnext.local_tools import _scope_rows,_source_matches
    context=dict(side='target',data_directory=str(tmp_path))
    rows=_scope_rows([dict(source_id='two',test_case_name='case',execution_id='1',
                          operation_name='open',start_us=0,end_us=10)],context)
    assert rows[0]['source_id']=='two'
    assert not _source_matches(rows[0],dict(source_id='one',side='target',data_directory=str(tmp_path)))


def _source(tmp_path):
    return dict(source_id='source-1', side='target', path=str(tmp_path / 'a.ftrace'), sha256='abc')


def test_prepared_empty_operations_skip_directory_tool(tmp_path,monkeypatch):
    from perfsage.vnext import local_tools
    monkeypatch.setattr(local_tools,'_run_one',lambda *a,**k:(_ for _ in ()).throw(AssertionError('directory rescanned')))
    source=dict(_source(tmp_path),operation_files=[])
    result=collect(tmp_path/'run',[source],'frame_duration',tmp_path/'tools')
    assert result['scopes']==[] and result['status']['scope_catalog']['sources']==[]


def test_missing_local_tools_do_not_block(tmp_path,caplog):
    result = collect(tmp_path / 'run', [_source(tmp_path)], 'frame_duration',
                     tmp_path / 'missing')
    assert result['scopes'] == []
    assert result['jank'] == []
    assert result['status']['scope_catalog']['status'] == 'not_installed'
    assert result['status']['external_jank']['status'] == 'not_applicable'
    assert io_converter_config(tmp_path / 'missing') is None
    logs=[r.getMessage() for r in caplog.records if 'stage=operation_sequence' in r.getMessage()]
    assert len(logs)==2 and 'status=running' in logs[0]
    assert 'status=not_installed' in logs[1] and 'operations=0' in logs[1]


def test_broken_tool_is_isolated_from_successful_tool(tmp_path):
    directory = tmp_path / 'tools'
    directory.mkdir()
    (directory / 'scope_catalog.py').write_text('raise RuntimeError("broken")\n', encoding='utf-8')
    (directory / 'external_jank.py').write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--request-json");'
        'p.add_argument("--result-json");a=p.parse_args()\n'
        'json.dump({"schema":"perfsage-local-tool/1","records":[{'
        '"side":"target","trace_id":"a.ftrace","frame_id":"1",'
        '"frame_start_time_us":50,"frame_duration_ms":40,"thread_id":10}]},'
        'open(a.result_json,"w",encoding="utf-8"))\n', encoding='utf-8')
    result = collect(tmp_path / 'run', [_source(tmp_path)], 'external', directory)
    assert result['status']['scope_catalog']['status'] == 'failed'
    assert result['status']['external_jank']['status'] == 'succeeded'
    assert result['jank'][0]['metric_kind'] == 'jank'


def test_scope_attaches_only_within_trace_interval(tmp_path):
    source = _source(tmp_path)
    observations = [dict(source_id='source-1', start_ns=12_000, scope={}),
                    dict(source_id='source-1', start_ns=32_000, scope={})]
    rows = [dict(source_id='source-1', side='target', start_us=10, end_us=20,
                 test_case_name='browse',test_case_execution_id='trial1',
                 operation_name='scroll', operation_index=2)]
    apply_scopes(observations, [source], rows)
    assert observations[0]['scope']['test_case_execution_id'] == 'trial1'
    assert observations[0]['scope']['operation_name'] == 'scroll'
    assert observations[1]['scope'] == {}


def test_scope_script_runs_once_per_directory_and_side_is_injected(tmp_path,caplog):
    directory=tmp_path/'tools';directory.mkdir()
    (directory/'scope_catalog.py').write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--request-json");'
        'p.add_argument("--result-json");a=p.parse_args()\n'
        'request=json.load(open(a.request_json,encoding="utf-8"))\n'
        'assert request["data_directory"]\n'
        'json.dump(dict(schema="perfsage-local-tool/1",records=['
        'dict(test_case_name="case",execution_id="1",operation_name="open",'
        'start_us=10,end_us=20)]),open(a.result_json,"w",encoding="utf-8"))\n',
        encoding='utf-8')
    target=_source(tmp_path)
    second=dict(target,source_id='source-3',path=str(tmp_path/'c.ftrace'))
    baseline=dict(target,source_id='source-2',side='baseline',path=str(tmp_path/'b.ftrace'))
    result=collect(tmp_path/'run',[target,second,baseline],'frame_duration',directory)
    assert result['status']['scope_catalog']['status']=='succeeded'
    assert {row['side'] for row in result['scopes']}=={'target','baseline'}
    assert len(result['scopes'])==2
    assert len(result['status']['scope_catalog']['sources'])==2
    logs=[record.getMessage() for record in caplog.records if 'stage=operation_sequence' in record.getMessage()]
    assert len(logs)==2 and 'jobs=2' in logs[0]
    assert 'operations=2 target_operations=1 baseline_operations=1' in logs[1]
    assert all('test_case_name=' not in line and 'test_case_execution_id=' not in line for line in logs)
    observations=[dict(source_id=source['source_id'],start_ns=12_000,end_ns=15_000,scope={})
                  for source in (target,second,baseline)]
    apply_scopes(observations,[target,second,baseline],result['scopes'])
    assert all(row['scope']['operation_name']=='open' for row in observations)
    assert all(row['operation_index']==1 for row in result['scopes'])


def test_execution_sequence_matches_current_data_and_does_not_cross_directories(tmp_path):
    directory=tmp_path/'tools';directory.mkdir()
    (directory/'scope_catalog.py').write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--request-json");p.add_argument("--result-json");a=p.parse_args()\n'
        'json.dump([dict(test_case_name="case",execution_id="1",operation_name=name,start_us=left,end_us=right)'
        ' for name,left,right in [("open",10,20),("scroll",20,40)]],open(a.result_json,"w",encoding="utf-8"))\n',encoding='utf-8')
    source=_source(tmp_path)
    result=collect(tmp_path/'run',[source],'frame_duration',directory)
    other=dict(source,source_id='other',path=str(tmp_path/'other'/'trace'))
    observations=[dict(source_id='source-1',start_ns=12_000,end_ns=18_000,scope={}),
                  dict(source_id='source-1',start_ns=20_000,end_ns=25_000,scope={}),
                  dict(source_id='source-1',start_ns=18_000,end_ns=25_000,scope={}),
                  dict(source_id='other',start_ns=12_000,end_ns=18_000,scope={})]
    apply_scopes(observations,[source,other],result['scopes'])
    assert observations[0]['scope']['operation_name']=='open'
    assert observations[1]['scope']['operation_name']=='scroll'
    assert observations[1]['scope']['operation_index']==2
    assert observations[2]['scope']=={} and observations[3]['scope']=={}


def test_external_jank_and_scope_tools_enter_run_without_provider(tmp_path,caplog):
    trace = tmp_path / 'a.ftrace'
    trace.write_text(
        'main-10 ( 100) [000] .... 1.000000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n'
        'main-10 ( 100) [000] .... 1.000001: tracing_mark_write: B|10|Choreographer#doFrame 100\n'
        'main-10 ( 100) [000] .... 1.120001: tracing_mark_write: E\n', encoding='utf-8')
    directory = tmp_path / 'tools'
    directory.mkdir()
    helper = ('import argparse,json\n'
              'p=argparse.ArgumentParser();p.add_argument("--request-json");'
              'p.add_argument("--result-json");a=p.parse_args()\n'
              'req=json.load(open(a.request_json,encoding="utf-8"))\n'
              'row=req["sources"][0]\n')
    (directory / 'external_jank.py').write_text(helper +
        'record=dict(side="target",trace_id=row["trace_id"],trace_path=row["trace_path"],'
        'frame_id="100",frame_start_time_us=1000001,frame_duration_ms=120,thread_id=10)\n'
        'json.dump(dict(schema="perfsage-local-tool/1",records=[record]),'
        'open(a.result_json,"w",encoding="utf-8"))\n', encoding='utf-8')
    (directory / 'scope_catalog.py').write_text(helper +
        'record=dict(start_us=1000000,end_us=1200000,test_case_name="browse",'
        'execution_id="trial1",operation_name="open")\n'
        'json.dump(dict(schema="perfsage-local-tool/1",records=[record]),'
        'open(a.result_json,"w",encoding="utf-8"))\n', encoding='utf-8')
    run = create_run([trace], tmp_path / 'workspace', jank_mode='external',
                     tool_dir=directory, workers=1)
    imported = json.loads((run / 'import.json').read_text(encoding='utf-8'))
    assert imported['local_tool_status']['external_jank']['status'] == 'succeeded'
    assert imported['metrics'][0]['metric_kind'] == 'jank'
    result = analyze_run(run, workers=1)
    logs=[r.getMessage() for r in caplog.records]
    completed=next(i for i,line in enumerate(logs) if 'stage=operation_sequence' in line and 'status=succeeded' in line)
    parse=next(i for i,line in enumerate(logs) if 'stage=parse ' in line)
    assert completed<parse
    assert 'operations=1' in logs[completed]
    assert result['findings']
    assert result['findings'][0]['scope']['test_case_name'] == 'browse'
    assert result['findings'][0]['scope']['test_case_execution_id'] == 'trial1'
    assert result['findings'][0]['scope']['operation_name'] == 'open'
    assert result['findings'][0]['scope']['operation_index'] == 1
    frames = result['operation_frame_observations']
    assert len(frames['rows']) == 1
    # A provider location without a matched source is not a verified frame fault.
    assert frames['rows'][0]['is_jank'] is None
    assert frames['rows'][0]['scope']['operation_start_us'] == 1000000
    from perfsage.vnext.report import render
    assert 'timeline-overview' in render(result)


def test_stepinfo_logs_only_summary_and_validated_failure(tmp_path,monkeypatch,caplog):
    from perfsage.vnext import local_tools
    source=dict(_source(tmp_path),path=str(tmp_path/'点击_滑动_101'/'hitrace'/'a.ftrace'))
    monkeypatch.setattr(local_tools,'_run_one',lambda *a,**k:([{'bad':'row'}],dict(status='succeeded',records=1)))
    result=collect(tmp_path/'run',[source],'frame_duration',tmp_path/'tools')
    assert result['scopes']==[] and result['status']['scope_catalog']['status']=='failed'
    logs=[r.getMessage() for r in caplog.records if 'stage=operation_sequence' in r.getMessage()]
    assert len(logs)==2 and all('点击_滑动' not in line for line in logs)
    assert 'jobs=1' in logs[0]
    assert 'status=failed' in logs[1] and 'operations=0' in logs[1]
    assert 'failed=1' in logs[1]
