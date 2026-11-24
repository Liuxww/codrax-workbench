import sys
import pytest
from perfsage.vnext import codrax_runner as runner


def execute_batch(tmp_path,monkeypatch,total,timeout=False,overrides=None):
    trace=tmp_path/'test.ftrace';trace.write_text('text')
    findings=[dict(observation_id='frame-%03d'%i,metric_id='metric-%d'%i,source_id='s',
        side='target',metric_kind='jank',count=1,thread_id=10,start_ns=0,end_ns=100_000_000,
        selection={'selected':True},analysis_depth='deep',result={},hypotheses=[]) for i in range(50)]
    calls=[]
    def execute(endpoint,directory,request,limit,cancel):
        calls.append(request['observation_id'])
        assert limit==4500
        if timeout:raise TimeoutError('test timeout')
        return dict(result={'status':'unknown','conclusions':[]},elapsed_ms=1,endpoint_id='one')
    monkeypatch.setattr(runner,'_execute',execute)
    config={'enabled':True,'semantic_version':'test','executables':[{'id':'one','path':sys.executable}]}
    config.update(overrides or {})
    summary,_=runner.delegate(tmp_path/'run',findings,[{'source_id':'s','path':str(trace),'format':'text_ftrace','sha256':'a'*64}],
                             config,total_target_jank=total)
    return summary,calls


@pytest.mark.parametrize('total,quota',[(0,0),(1,1),(9,1),(10,1),(11,2),(111,12),(400,40)])
def test_quota_uses_complete_jank_population(tmp_path,monkeypatch,total,quota):
    summary,calls=execute_batch(tmp_path,monkeypatch,total)
    assert summary['delegation_limit']==quota and len(calls)==quota


def test_repeated_timeouts_stop_pending_submissions(tmp_path,monkeypatch):
    summary,calls=execute_batch(tmp_path,monkeypatch,400,timeout=True)
    assert summary['circuit_open'] and summary['timeout_count']>=3
    assert len(calls)<40 and summary['circuit_deferred']>0
    assert summary['submitted']==len(calls)


def test_default_configuration_allows_peak_budget_and_preserves_explicit_shorter_timeouts():
    config=runner.validate_config({'enabled':False,'timeout_seconds':900,'max_tasks_per_run':32})
    assert config['timeout_seconds']==4500 and 'max_tasks_per_run' not in config
    assert runner.validate_config({})['timeout_seconds']==4500
    assert runner.validate_config({'timeout_seconds':7200})['timeout_seconds']==4500
    for seconds in (30,900,1200,1800,2700,3600):
        assert runner.validate_config({'timeout_seconds':seconds})['timeout_seconds']==seconds
    from pathlib import Path
    import json
    default=json.loads(Path(runner.__file__).with_name('default_config.json').read_text(encoding='utf-8'))
    assert runner.validate_config(default['codrax'])['timeout_seconds']==4500


def test_binary_sys_is_handed_to_cli_without_text_conversion(tmp_path,monkeypatch):
    trace=tmp_path/'capture.sys';body=b'\x00\x13\x01\x02binary';trace.write_bytes(body)
    script=tmp_path/'agent.py'
    script.write_text('import argparse,json\nfrom pathlib import Path\n'
        'p=argparse.ArgumentParser();p.add_argument("--htrace");p.add_argument("--request");p.add_argument("--root-causes-out");a=p.parse_args()\n'
        'assert Path(a.htrace).suffix==".sys"\n'
        'assert Path(a.htrace).read_bytes()==b"\\x00\\x13\\x01\\x02binary"\n'
        'Path(a.root_causes_out).write_text(json.dumps({"artifact_schema_version":1,"status":"unavailable","reason_code":"test"}))\n',encoding='utf-8')
    def text_conversion(*args,**kwargs):raise AssertionError('binary input must not use text clipping')
    monkeypatch.setattr(runner,'_bounded_codrax_text',text_conversion)
    source={'source_id':'s','path':str(trace),'format':'openharmony_sys','sha256':'a'*64}
    finding=dict(observation_id='binary',side='target',source_id='s',metric_kind='jank',count=1,
                 thread_id=10,start_ns=0,end_ns=100_000_000,selection={'selected':True},analysis_depth='deep')
    config={'enabled':True,'semantic_version':'test','executables':[{'path':sys.executable,'args':[
        str(script),'--htrace','{trace_path}','--request','{request_prompt}','--root-causes-out','{output_json}']}]}
    summary,_=runner.delegate(tmp_path/'run',[finding],[source],config)
    assert summary['submitted']==1 and summary['failed']==0
    assert trace.read_bytes()==body and source['codrax_input_binary']
