import json
import sys

import pytest

from perfsage.vnext.engine import create_run, analyze_run
from perfsage.vnext.fact_model import FACT_SCHEMA, normalize_facts
from perfsage.vnext.trace_benchmark import benchmark_traces
from perfsage.vnext.importer import scan


def _trace(path):
    path.write_text(
        'main-10 ( 10) [000] .... 1.000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=main next_pid=10 next_prio=120\n'
        'main-10 ( 10) [000] .... 1.010000: sched_switch: prev_comm=main prev_pid=10 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n',
        encoding='utf-8')


def test_fact_model_rejects_time_regression():
    with pytest.raises(ValueError,match='precedes'):
        normalize_facts({'event_count':1,'first_ns':20,'last_ns':10})


def test_trace_benchmark_bypasses_application_cache(tmp_path):
    trace=tmp_path/'small.ftrace';_trace(trace)
    result=benchmark_traces([trace],repeat=2,backend='python')
    assert result['mode']=='no_perfsage_parse_cache'
    assert result['source_count']==1
    assert len(result['samples'])==2
    assert all(row['event_count']==2 for row in result['samples'])


def test_source_scan_parallelism_preserves_order_and_identity(tmp_path):
    first=tmp_path/'a.ftrace';second=tmp_path/'b.ftrace';_trace(first);_trace(second)
    serial=scan([first,second],workers=1)
    parallel=scan([first,second],workers=2)
    assert [(row.path,row.sha256,row.format) for row in parallel]==[
        (row.path,row.sha256,row.format) for row in serial]


def test_binary_converter_can_deliver_normalized_facts_without_text_roundtrip(tmp_path):
    binary=tmp_path/'capture.sys';binary.write_bytes(b'\x00binary')
    script=tmp_path/'facts.py'
    facts={'schema':FACT_SCHEMA,'facts':{'event_count':2,'first_ns':1_000_000_000,
        'last_ns':1_010_000_000,'thread_names':{'10':'main'},
        'states':{'10':[[1_000_000_000,1_010_000_000,'running',1,2,0]]}}}
    script.write_text(
        "import json,pathlib,sys\n"
        "out=pathlib.Path(sys.argv[sys.argv.index('--output')+1])\n"
        "out.write_text(json.dumps(%r),encoding='utf-8')\n" % facts,
        encoding='utf-8')
    config=tmp_path/'config.json';config.write_text(json.dumps({'trace_conversion':{
        'enabled':True,'semantic_version':'normalized-test/1','output_format':'normalized_facts_json',
        'executable':sys.executable,'args':[str(script),'--input','{input_path}','--output','{output_path}'],
        'extensions':['.sys']}}),encoding='utf-8')
    run=create_run([binary],tmp_path/'workspace',workers=1,config_path=config)
    result=analyze_run(run,workers=1)
    assert result['coverage']['analyzed']==1
    assert result['sources'][0]['conversion']['output_format']=='normalized_facts_json'
