import json
import sys
import pytest

from perfsage.vnext.io_converter import enrich,validate_config
from perfsage.vnext.engine import create_run,analyze_run


def test_io_converter_requires_file_delivery_placeholders():
    with pytest.raises(ValueError,match='output_json.*required'):
        validate_config({'enabled':False,'args':['--request','{request_json}']})
    with pytest.raises(ValueError,match='unknown placeholder'):
        validate_config({'enabled':False,'args':['{request_json}','{output_json}','{typo}']})


def test_io_converter_timeout_preserves_stderr_and_input_context(tmp_path):
    from perfsage.vnext.io_converter import _execute

    config=dict(executable=sys.executable, timeout_seconds=2,
                args=['-c', 'import sys,time; print("reading map", file=sys.stderr, flush=True); time.sleep(30)'])
    with pytest.raises(TimeoutError, match=r'IO conversion exceeded 2\.0 seconds .*input_files=2') as error:
        _execute(tmp_path, dict(io_map_files=['a', 'b']), config)

    stderr_path=tmp_path/'io-conversion'/'stderr.log'
    assert str(stderr_path) in str(error.value)
    assert stderr_path.read_text(encoding='utf-8').strip()=='reading map'


def test_prepared_empty_io_inventory_does_not_scan_directory(tmp_path,monkeypatch):
    from perfsage.vnext import io_converter
    monkeypatch.setattr(io_converter,'_execute',lambda *a,**k:pytest.fail('unneeded directory scan'))
    request=io_converter._request([observation()],[dict(source_id='s1',path=str(tmp_path/'one.ftrace'),
                                                      data_directory=str(tmp_path),io_map_files=[])])
    result=io_converter._directory_map_records(tmp_path,request,dict(semantic_version='test'))
    assert result[0] and all(record['status']=='unresolved' for record in result[0].values())


def observation():
    return {'observation_id':'o1','source_id':'s1','side':'target','thread_id':10,
        'start_ns':100,'end_ns':500,'selection':{'selected':True},'scope':{},
        'comparison':{'status':'unpaired'},'evidence_refs':[],
        'result':{'states_ns':{'d':0,'io':400},'unknown_ns':0,
            'kernel_wait_context':{'blocked_reasons':[],'io_requests':[
                {'dev':'8:0','ino':42,'issuer_tid':10,'timestamp_ns':200,
                 'io_state_match':True,'io_state_intervals':[{'start_ns':100,'end_ns':500}]}
            ]}}}


def test_io_request_passes_per_source_data_and_trace_directories(tmp_path):
    from perfsage.vnext.io_converter import _request
    first=observation();second=observation()
    second.update(source_id='s2',observation_id='o2')
    sources=[dict(source_id=identity,path=str(tmp_path/directory/'traces'/'sample.trace'),
                  data_directory=str(tmp_path/directory),sha256=identity)
             for identity,directory in [('s1','case-a'),('s2','case-b')]]
    request=_request([first,second],sources)
    records={row['source_id']:row for row in request['records']}
    for source in sources:
        row=records[source['source_id']]
        assert row['data_directory']==source['data_directory']
        assert row['trace_path']==source['path']
        assert row['trace_directory']==str(tmp_path/('case-a' if source['source_id']=='s1' else 'case-b')/'traces')




def test_directory_map_loads_once_and_new_requests_only_query_the_dictionary(tmp_path):
    from perfsage.vnext.local_tools import io_converter_config
    tools=tmp_path/'tools';tools.mkdir()
    calls=tools/'calls.jsonl'
    (tools/'io_file_map.py').write_text(
        'import argparse,json\n'
        'from pathlib import Path\n'
        'p=argparse.ArgumentParser();p.add_argument("--request-json");p.add_argument("--result-json");a=p.parse_args()\n'
        'q=json.loads(Path(a.request_json).read_text(encoding="utf-8"))\n'
        'assert q["schema"]=="perfsage-io-map-request/1"\n'
        'assert "records" not in q and "trace_path" not in q\n'
        'with Path("calls.jsonl").open("a",encoding="utf-8") as f:f.write(json.dumps(q)+"\\n")\n'
        'files={"8:0":{hex(i):q["data_directory"]+"/file-"+str(i) for i in (42,43,44)}}\n'
        'Path(a.result_json).write_text(json.dumps(files),encoding="utf-8")\n',
        encoding='utf-8')
    config=io_converter_config(tools)
    assert config['mode']=='directory_map'
    root=tmp_path/'case-data'
    sources=[dict(source_id=identity,path=str(root/(identity+'.trace')),data_directory=str(root))
             for identity in ('s1','s2')]
    first=observation();second=observation();second.update(source_id='s2',observation_id='o2')
    second['result']['kernel_wait_context']['io_requests'][0]['ino']=43
    run=tmp_path/'run'
    summary=enrich(run,[first,second],sources,config)
    assert summary['mapped']==2 and summary['maps_loaded']==1
    assert len(calls.read_text(encoding='utf-8').splitlines())==1
    for row,inode in [(first,42),(second,43)]:
        assert row['result']['kernel_wait_context']['io_requests'][0]['conversion']['mapped']['path']==str(root)+'/file-'+str(inode)
    # Another inode query uses the complete map, not a converter-result cache
    # tied to the previous batch of requested identities.
    second['result']['kernel_wait_context']['io_requests'][0]['ino']=44
    summary=enrich(run,[second],sources,config)
    assert summary['mapped']==1 and summary['maps_loaded']==0 and summary['maps_reused']==1
    assert len(calls.read_text(encoding='utf-8').splitlines())==1
    # The same inode in another dataset requires that dataset's own map.
    sources[1]['data_directory']=str(tmp_path/'another-data')
    summary=enrich(run,[second],sources,config)
    assert summary['maps_loaded']==1
    assert len(calls.read_text(encoding='utf-8').splitlines())==2
    assert second['result']['kernel_wait_context']['io_requests'][0]['conversion']['mapped']['path']==str(tmp_path/'another-data')+'/file-44'


@pytest.mark.parametrize('envelope',[False,True])
def test_directory_map_device_and_hex_inode_matching(tmp_path,monkeypatch,envelope):
    from perfsage.vnext import io_converter
    files={'123:456':{'0x123':'ddd.jpg'},'123:457':{'291':'other.jpg'}}
    payload=dict(schema=io_converter.MAP_RESULT_SCHEMA,files=files) if envelope else files
    def execute(run,request,config,validator,cancel_check=None):
        return dict(records=validator(payload,request),elapsed_ms=0)
    monkeypatch.setattr(io_converter,'_execute',execute)
    row=observation();io=row['result']['kernel_wait_context']['io_requests'][0]
    io.update(dev='123:456',ino=291,ino_text='0x123')
    assert io_converter._request([row],[dict(source_id='s1')])['records'][0]['raw_identity']=={
        'dev':'123:456','ino':'0x123'}
    source=[dict(source_id='s1',path=str(tmp_path/'trace'),data_directory=str(tmp_path))]
    config=dict(enabled=True,mode='directory_map',semantic_version='fixture/1',executable=sys.executable)
    assert enrich(tmp_path/'run',[row],source,config)['mapped']==1
    assert io['conversion']['mapped']['path']=='ddd.jpg'
    io.update(dev='123:457',ino='0x123')
    assert enrich(tmp_path/'run',[row],source,config)['mapped']==1
    assert io['conversion']['mapped']['path']=='other.jpg'
    io.update(dev='999:999',ino=291)
    assert enrich(tmp_path/'run',[row],source,config)['unresolved']==1


def test_directory_map_rejects_conflicting_equivalent_inodes():
    from perfsage.vnext.io_converter import _validate_directory_map
    with pytest.raises(ValueError,match='conflicting paths'):
        _validate_directory_map({'123:456':{'0x123':'one.jpg','291':'two.jpg'}},{})




def test_io_converter_omitted_record_is_visible_not_treated_as_no_io(tmp_path):
    script=tmp_path/'converter.py'
    script.write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--result-json");a,_=p.parse_known_args()\n'
        'json.dump({"schema":"perfsage-io-conversion-result/1","records":[]},'
        'open(a.result_json,"w",encoding="utf-8"))\n',encoding='utf-8')
    config={'enabled':True,'semantic_version':'fixture-empty/1','executable':sys.executable,
        'args':[str(script),'--request-json','{request_json}','--result-json','{output_json}']}
    row=observation();summary=enrich(tmp_path/'run',[row],[{'source_id':'s1','path':'trace','sha256':'abc'}],config)
    assert summary['status']=='partial' and summary['unresolved']==1
    assert row['result']['kernel_wait_context']['io_requests'][0]['conversion']['reason']=='converter_omitted_record'


def test_io_converter_failure_is_a_visible_quality_gap_and_does_not_drop_raw_fact(tmp_path):
    script=tmp_path/'converter.py';script.write_text('raise SystemExit(3)\n',encoding='utf-8')
    row=observation();summary=enrich(tmp_path/'run',[row],[{'source_id':'s1','path':'trace','sha256':'abc'}],{
        'enabled':True,'semantic_version':'fixture-fail/1','executable':sys.executable,
        'args':[str(script),'{request_json}','{output_json}']})
    assert summary['status']=='failed' and summary['failed']==1
    assert row['result']['kernel_wait_context']['io_requests'][0]['dev']=='8:0'
    assert 'conversion' not in row['result']['kernel_wait_context']['io_requests'][0]


def test_engine_runs_io_conversion_before_investigation_and_publishes_frame_card(tmp_path,monkeypatch):
    from perfsage.vnext import io_converter
    execute=io_converter._execute
    conversions=[]
    def record_conversion(folder,request,config,**kwargs):
        converted=execute(folder,request,config,**kwargs)
        conversions.append((request,converted))
        return converted
    monkeypatch.setattr(io_converter,'_execute',record_conversion)
    def line(t,event,body,tid=10):
        return 'main-%d ( 100) [000] .... %s: %s: %s\n' % (tid,t,event,body)
    trace=tmp_path/'io.trace'
    trace.write_text(
        line('0.999000','sched_switch','prev_pid=20 prev_state=R ==> next_pid=10',20)+
        line('1.000000','tracing_mark_write','B|10|IOFrame')+
        line('1.001000','sched_switch','prev_pid=10 prev_state=D ==> next_pid=20')+
        line('1.001100','sched_blocked_reason','pid=10 io_wait=1 caller=io_schedule_timeout',20)+
        line('1.002000','mm_filemap_add_to_page_cache','dev 8:0 ino 42 page=abc pfn=1 ofs=0')+
        line('1.021000','sched_wakeup','pid=10 success=1',20)+
        line('1.022000','sched_switch','prev_pid=20 prev_state=R ==> next_pid=10',20)+
        line('1.030000','tracing_mark_write','E|10')+
        line('1.031000','sched_switch','prev_pid=10 prev_state=R ==> next_pid=20'),encoding='utf-8')
    converter=tmp_path/'converter.py'
    converter.write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--request-json");p.add_argument("--result-json");a=p.parse_args()\n'
        'q=json.load(open(a.request_json,encoding="utf-8"))\n'
        'json.dump({"schema":"perfsage-io-conversion-result/1","records":['
        '{"conversion_id":q["records"][0]["conversion_id"],"status":"mapped",'
        '"mapped":{"normalized_key":"data/cache/catalog","display_name":"catalog.db"}}]},'
        'open(a.result_json,"w",encoding="utf-8"))\n',encoding='utf-8')
    metrics=tmp_path/'metrics.json';metrics.write_text(json.dumps({'records':[{
        'record_id':'j1','side':'target','metric_kind':'jank','metric_definition_id':'jank',
        'definition_revision':'1','count':1,'locations':[{'trace_id':trace.name,'thread_id':10,
        'unit':'us','start':1000000,'end':1030000}]}]}),encoding='utf-8')
    config=tmp_path/'config.json';config.write_text(json.dumps({
        'jank_detection':{'mode':'trace_marker','marker':{
            'name':'IOFrame','match':'exact','rule':'duration','threshold_ms':20}},
        'io_conversion':{
        'enabled':True,'semantic_version':'fixture-engine/1','executable':sys.executable,
        'args':[str(converter),'--request-json','{request_json}','--result-json','{output_json}']}}),encoding='utf-8')
    run=create_run([trace],tmp_path/'workspace',metrics=metrics,config_path=config,workers=1)
    result=analyze_run(run,workers=1)
    assert len(conversions)==1
    request,converted=conversions[0]
    assert len(request['records'])==1
    reply=converted['records'][request['records'][0]['conversion_id']]
    assert reply['status']=='mapped'
    assert reply['mapped']['display_name']=='catalog.db'
    finding=next(row for row in result['findings']
                 if row['frame_card']['target']['analysis_results'][0]['root_cause_id']=='io_blocking')
    # Conversion enriches saved facts and report display; it must not rewrite
    # the kernel's diagnosis, signature or measured IO contribution.
    cause=finding['frame_card']['target']['analysis_results'][0]
    assert cause['rank']==1 and cause['status']=='supported'
    assert cause['io_detail']['file']=='catalog.db'
    assert cause['io_detail']['impact_duration_ns']==20_000_000
    assert cause['io_detail']['file_identity_kind']=='device_inode'
    saved=json.loads((run/'analysis.json').read_text(encoding='utf-8'))
    saved_cause=saved['findings'][0]['frame_card']['target']['analysis_results'][0]
    assert saved_cause==cause
    assert 'catalog.db' in (run/'codrax-report.html').read_text(encoding='utf-8')


def test_io_converter_cancel_reaps_active_process(tmp_path, monkeypatch):
    from perfsage.vnext import io_converter
    processes=[]
    original=io_converter.subprocess.Popen
    def launch(*args, **kwargs):
        process=original(*args, **kwargs)
        processes.append(process)
        return process
    monkeypatch.setattr(io_converter.subprocess, 'Popen', launch)
    checks=0
    def cancelled():
        nonlocal checks
        checks+=1
        return checks>=3
    config=dict(executable=sys.executable,timeout_seconds=10,
                args=['-c','import time; time.sleep(30)'])
    with pytest.raises(RuntimeError,match='IO conversion cancelled'):
        io_converter._execute(tmp_path,{},config,cancel_check=cancelled)
    assert len(processes)==1 and processes[0].returncode is not None


def test_io_converter_large_output_keeps_diagnostic_tail(tmp_path):
    from perfsage.vnext.io_converter import _execute
    script="import sys; sys.stdout.write('x'*2000000); sys.stderr.write('y'*2000000+'diagnostic-tail'); sys.exit(7)"
    config=dict(executable=sys.executable,timeout_seconds=10,args=['-c',script])
    with pytest.raises(RuntimeError,match='IO converter exited with code 7:') as error:
        _execute(tmp_path,{},config)
    assert str(error.value).endswith('diagnostic-tail')
    assert len(str(error.value))<2100
    assert (tmp_path/'io-conversion'/'stderr.log').stat().st_size>2000000
