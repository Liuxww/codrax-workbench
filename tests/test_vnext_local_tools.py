import json
from pathlib import Path

from perfsage.vnext.local_tools import collect, apply_scopes, io_converter_config
from perfsage.vnext.engine import create_run, analyze_run


def _source(tmp_path):
    return dict(source_id='source-1', side='target', path=str(tmp_path / 'a.ftrace'), sha256='abc')


def test_missing_local_tools_do_not_block(tmp_path):
    result = collect(tmp_path / 'run', [_source(tmp_path)], 'frame_duration',
                     tmp_path / 'missing')
    assert result['scopes'] == []
    assert result['jank'] == []
    assert result['status']['scope_catalog']['status'] == 'not_installed'
    assert result['status']['external_jank']['status'] == 'not_applicable'
    assert io_converter_config(tmp_path / 'missing') is None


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


def test_scope_script_runs_once_per_trace_and_side_is_injected(tmp_path):
    directory=tmp_path/'tools';directory.mkdir()
    (directory/'scope_catalog.py').write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--request-json");'
        'p.add_argument("--result-json");a=p.parse_args()\n'
        'request=json.load(open(a.request_json,encoding="utf-8"))\n'
        'assert len(request["sources"])==1\n'
        'json.dump(dict(schema="perfsage-local-tool/1",records=['
        'dict(test_case_name="case",execution_id="1",operation_name="open",'
        'start_us=10,end_us=20)]),open(a.result_json,"w",encoding="utf-8"))\n',
        encoding='utf-8')
    target=_source(tmp_path)
    baseline=dict(target,source_id='source-2',side='baseline',path=str(tmp_path/'b.ftrace'))
    result=collect(tmp_path/'run',[target,baseline],'frame_duration',directory)
    assert result['status']['scope_catalog']['status']=='succeeded'
    assert {(row['side'],row['source_id']) for row in result['scopes']}=={
        ('target','source-1'),('baseline','source-2')}
    assert all(row['operation_index']==1 for row in result['scopes'])


def test_external_jank_and_scope_tools_enter_run_without_provider(tmp_path):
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
    assert result['findings']
    assert result['findings'][0]['scope']['test_case_name'] == 'browse'
    assert result['findings'][0]['scope']['test_case_execution_id'] == 'trial1'
    assert result['findings'][0]['scope']['operation_name'] == 'open'
    assert result['findings'][0]['scope']['operation_index'] == 1
