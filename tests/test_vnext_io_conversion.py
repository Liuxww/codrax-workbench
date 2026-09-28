import json
import sys
import pytest

from perfsage.vnext.io_converter import enrich,validate_config
from perfsage.vnext.investigation import analyze_observation,_group_features
from perfsage.vnext.engine import create_run,analyze_run


def test_io_converter_requires_file_delivery_placeholders():
    with pytest.raises(ValueError,match='output_json.*required'):
        validate_config({'enabled':False,'args':['--request','{request_json}']})
    with pytest.raises(ValueError,match='unknown placeholder'):
        validate_config({'enabled':False,'args':['{request_json}','{output_json}','{typo}']})


def observation():
    return {'observation_id':'o1','source_id':'s1','side':'target','thread_id':10,
        'start_ns':100,'end_ns':500,'selection':{'selected':True},'scope':{},
        'comparison':{'status':'unpaired'},'evidence_refs':[],
        'result':{'states_ns':{'d':0,'io':400},'unknown_ns':0,
            'kernel_wait_context':{'blocked_reasons':[],'io_requests':[
                {'dev':'8:0','ino':42,'issuer_tid':10,'timestamp_ns':200,
                 'io_state_match':True,'io_state_intervals':[{'start_ns':100,'end_ns':500}]}
            ]}}}


def test_batch_io_converter_enriches_facts_is_cached_and_drives_specific_conclusion(tmp_path):
    script=tmp_path/'converter.py'
    script.write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--request-json");p.add_argument("--result-json");a=p.parse_args()\n'
        'q=json.load(open(a.request_json,encoding="utf-8"))\n'
        'print(json.dumps({"schema":"wrong-stdout"}))\n'
        'json.dump({"schema":"perfsage-io-conversion-result/1","records":['
        '{"conversion_id":q["records"][0]["conversion_id"],"status":"mapped",'
        '"mapped":{"file_identity":"inode-7","normalized_key":"app/cache/index",'
        '"display_name":"/data/app/cache/index"}}]},open(a.result_json,"w",encoding="utf-8"))\n',
        encoding='utf-8')
    config=validate_config({'enabled':True,'semantic_version':'fixture/1','executable':sys.executable,
        'args':[str(script),'--request-json','{request_json}','--result-json','{output_json}']})
    row=observation();sources=[{'source_id':'s1','path':str(tmp_path/'trace'),'sha256':'abc'}]
    first=enrich(tmp_path/'run',[row],sources,config)
    assert first['status']=='succeeded' and first['mapped']==1 and not first['cache_hit']
    request=row['result']['kernel_wait_context']['io_requests'][0]
    assert request['conversion']['mapped']['normalized_key']=='app/cache/index'
    hypotheses,_,_=analyze_observation(row,row)
    assert hypotheses[0]['mechanism']=='io_blocking'
    assert '/data/app/cache/index' in hypotheses[0]['reason']
    finding=dict(row,hypotheses=hypotheses,causal_function=None,top_function=None)
    assert _group_features(finding,hypotheses[0])['io_pattern']=='app/cache/index'
    second=enrich(tmp_path/'run',[row],sources,config)
    assert second['status']=='succeeded' and second['cache_hit']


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


def test_engine_runs_io_conversion_before_investigation_and_records_task(tmp_path):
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
    config=tmp_path/'config.json';config.write_text(json.dumps({'io_conversion':{
        'enabled':True,'semantic_version':'fixture-engine/1','executable':sys.executable,
        'args':[str(converter),'--request-json','{request_json}','--result-json','{output_json}']}}),encoding='utf-8')
    run=create_run([trace],tmp_path/'workspace',metrics=metrics,config_path=config,workers=1)
    result=analyze_run(run,workers=1)
    assert result['io_conversion']['mapped']==1
    assert any('catalog.db' in item['reason'] for finding in result['findings']
               for item in finding['hypotheses'])
    node=next(row for row in result['task_graph']['nodes'] if row['kind']=='io_conversion')
    assert node['status']=='succeeded' and node['mapped']==1
    reconciliation=json.loads((run/'reconciliation.json').read_text(encoding='utf-8'))
    assert reconciliation['io_conversion']['mapped']==1
    assert 'catalog.db' in (run/'report.html').read_text(encoding='utf-8')
