import json
from pathlib import Path

from perfsage.vnext.local_tools import collect, io_converter_config
from perfsage.vnext.engine import create_run, analyze_run


def test_repeated_operation_names_keep_execution_order_and_duplicate_identity():
    from perfsage.vnext.local_tools import _ordered_scopes
    def row(start,end,side='target'):
        return dict(side=side,data_directory='/data',test_case_name='case',
                    test_case_execution_id='1',operation_name='scroll',start_us=start,end_us=end)
    rows=[row(20,30),row(0,10),row(10,20),row(10,20),row(0,10,'baseline')]
    _ordered_scopes(rows)
    assert [r['operation_index'] for r in rows]==[3,1,2,2,1]


def test_scope_catalog_preserves_explicit_ordinals_and_unbound_steps_are_not_windows(tmp_path):
    from perfsage.vnext.local_tools import _ordered_scopes, _scope_rows, _source_matches
    context=dict(side='baseline',data_directory=str(tmp_path),source_id='one')
    rows=[dict(test_case_name='case',execution_id='01',operation_name='scroll',
               start_us=i*10,end_us=i*10+8,**fields)
          for i,fields in enumerate([dict(operation_index='16'),{},dict(operation_index=20)])]
    scopes=_ordered_scopes(_scope_rows(rows,context))
    assert [s['operation_index'] for s in scopes]==[16,17,20]
    assert _source_matches(scopes[1],context)
    assert not _source_matches(dict(scopes[1],operation_window_basis='stepinfo_unbound'),context)



def test_scope_rows_preserve_explicit_source_id(tmp_path):
    from perfsage.vnext.local_tools import _scope_rows,_source_matches
    context=dict(side='target',data_directory=str(tmp_path))
    rows=_scope_rows([dict(source_id='two',test_case_name='case',execution_id='1',
                          operation_name='open',start_us=0,end_us=10)],context)
    assert rows[0]['source_id']=='two'
    assert not _source_matches(rows[0],dict(source_id='one',side='target',data_directory=str(tmp_path)))


def test_shared_stepinfo_keeps_88_operations_in_their_own_executions(tmp_path, monkeypatch):
    from perfsage.vnext import local_tools

    shared = tmp_path/'case_stepinfo.txt'
    start = 1_700_000_000_000_000
    original = [dict(test_case_name='case', execution_id=str(execution), operation_name=f'op-{index}',
                     start_us=start+execution*3_600_000_000+index*1000,
                     end_us=start+execution*3_600_000_000+index*1000+500)
                for execution in range(8) for index in range(11)]
    shared.write_text(json.dumps(original), encoding='utf8')
    sources = [dict(source_id=str(i), side='target', path=str(tmp_path/f'case_{i}'/'hitrace'/'trace.sys'),
                    operation_files=[str(shared)]) for i in range(8)]

    def copied_adapter(name, directory, request, *args):
        source, = json.loads(request.read_text('utf8'))['sources']
        execution = source['execution_id']
        assert source['source_id'] == execution and source['test_case_name'] == 'case'
        return [dict(row, execution_id=execution) for row in original], dict(status='succeeded', records=88)

    monkeypatch.setattr(local_tools, '_run_one', copied_adapter)
    result = collect(tmp_path/'run', sources, 'frame_duration')
    status = result['status']['scope_catalog']
    assert status['raw_records'] == 704 and status['records'] == 88 and status['status'] == 'succeeded'
    assert [(row['test_case_execution_id'], row['start_us']) for row in result['scopes']] == [
        (row['execution_id'], row['start_us']) for row in original]
    assert [row['operation_index'] for row in result['scopes']] == list(range(1, 12))*8

    shared.write_text('unstructured step times without execution IDs', encoding='utf8')
    unavailable = collect(tmp_path/'unverified', sources, 'frame_duration')
    assert not unavailable['scopes']
    assert all(row['reason'] == 'shared_stepinfo_copied_across_executions'
               for row in unavailable['status']['scope_catalog']['sources'])


def _source(tmp_path):
    return dict(source_id='source-1', side='target', path=str(tmp_path / 'a.ftrace'), sha256='abc')


def test_registered_stepinfo_rejects_cross_execution_and_changed_inputs(tmp_path):
    import hashlib
    path=tmp_path/'case_stepinfo.txt'
    sources=[dict(source_id=key,side='target',path=str(tmp_path/('case_'+key)/'hitrace'/'a.sys'),
                  data_directory=str(tmp_path/('case_'+key)),business_identity_required=True,
                  operation_files=[str(path)]) for key in ('01','02','03','04','05')]
    row=dict(test_case_name='case',execution_id='01',operation_name='swipe',name='a.sys',
             time_domain='trace',start_us=10,end_us=20)
    path.write_text(json.dumps([row,dict(row,execution_id='02',name='b.sys'),
        dict(row,execution_id='03',side='baseline'),dict(row,execution_id='04',end_us=10),
        dict(row,execution_id='5')]))
    digests={str(path):hashlib.sha256(path.read_bytes()).hexdigest()}
    def run():
        return collect(tmp_path/'run',sources,'frame_duration',tmp_path/'missing',stepinfo_digests=digests)
    facts=run()
    assert [(s['test_case_execution_id'],s['source_id']) for s in facts['scopes']]==[('01','01')]
    assert [r.get('reason') for r in facts['status']['scope_catalog']['sources']]==[
        None,'stepinfo_identity_mismatch','stepinfo_identity_mismatch','invalid_stepinfo_record',
        'stepinfo_identity_mismatch']
    path.write_text(json.dumps(dict(row,start_us=11)))
    invalid=run()
    assert not invalid['scopes']
    assert {item['reason'] for item in invalid['status']['scope_catalog']['sources']}=={'stepinfo_read_failed'}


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
    parse=next(i for i,line in enumerate(logs) if 'stage=analysis_progress status=started ' in line
               and 'execution_pass=fragment_inventory ' in line)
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
    from report_oracle import render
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
