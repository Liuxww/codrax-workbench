"""Full-file report transport, independently checked by an actual child CLI."""
from pathlib import Path
import json
import sys

import pytest

from perfsage.vnext.agent_report import invoke_report
from perfsage.vnext.importer import digest
# CLI attachment transport remains available to agent-owned callers. Version
# summaries now use direct HTTP, so the CLI protocol fixture belongs here.
def _arguments(endpoint,packet,html_path,md_path,request_path):
    prompt='完整事实：'+packet['evidence_path']+'\n'+json.dumps({key:packet.get(key)
        for key in ('saved_guidance_lines','saved_supported_lines')})
    flags={'--request','--root-causes-out','--htrace','--atrace','--report-md','--report-html','--log','--mode'}
    args=[];index=0
    while index<len(endpoint['args']):
        arg=endpoint['args'][index]
        if arg in flags:index+=2;continue
        args.append(arg.format(request_json=str(request_path),output_json=str(request_path.with_name('unused.json')),
            request_prompt=prompt,trace_path=packet['evidence_path']));index+=1
    return args+['--mode','code','--log',packet['evidence_path'],'--request',prompt,
        '--report-html',str(html_path),'--report-md',str(md_path)]


def packet_for(path):
    body=path.read_bytes()
    return dict(run_id='attachment-test',analysis_task='version_jank_summary',
        evidence_path=str(path),input_delivery='attached_log_catalog',input_sha256=digest(path),
        input_bytes=len(body),input_record_count=len(body.splitlines()),
        configured_timeout_seconds=1200,effective_timeout_seconds=1800)


def test_complete_300_frame_input_registered_once_with_host_receipt(tmp_path):
    path=tmp_path/'input.jsonl'
    records=[dict(record_kind='header',analysis_kind='version')]+[
        dict(record_kind='frame',observation_id='frame-%03d'%i,
            evidence='MIDDLE_FULL_PAYLOAD' if i==150 else 'ordinary saved fact',details='x'*1500)
        for i in range(300)]
    records[151]['optimization_proposals']=[dict(change_target='MIDDLE_FUNCTION')]
    records[201]['conclusions']=[dict(status='supported',root_cause='saved supported cause')]
    path.write_text(''.join(json.dumps(row)+'\n' for row in records),encoding='utf-8')
    script=tmp_path/'cli.py'
    script.write_text('''import argparse,json
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--mode');p.add_argument('--request');p.add_argument('--log',action='append')
p.add_argument('--report-html');p.add_argument('--report-md')
a=p.parse_args();assert a.mode=='code' and len(a.log)==1
with Path(a.log[0]).open(encoding='utf-8') as stream:records=[json.loads(line) for line in stream]
assert len(records)==301 and records[151]['evidence']=='MIDDLE_FULL_PAYLOAD'
receipt=json.loads(Path('request.json').read_text(encoding='utf-8'))
assert receipt['input_integrity']['status']=='verified'
assert receipt['input_integrity']['input_record_count']==301
assert receipt['saved_guidance_lines']==[152] and '152' in a.request
assert receipt['saved_supported_lines']==[202] and '202' in a.request
assert receipt['configured_timeout_seconds']==1200 and receipt['effective_timeout_seconds']==1800
Path(a.report_html).write_text('<h1>Answer</h1><p>MIDDLE_FULL_PAYLOAD</p>',encoding='utf-8')
Path(a.report_md).write_text('MIDDLE_FULL_PAYLOAD',encoding='utf-8')
''',encoding='utf-8')
    endpoint=dict(id='fixture',path=sys.executable,args=[str(script),'--log','old-preview-file',
        '--root-causes-out','{output_json}'])
    report=invoke_report(endpoint,tmp_path,packet_for(path),30,lambda:False,
        argument_builder=_arguments,task_name='version summary')
    assert 'MIDDLE_FULL_PAYLOAD' in Path(report['markdown_path']).read_text('utf-8')


@pytest.mark.parametrize('field',['input_bytes','input_record_count','input_sha256'])
def test_invalid_fact_receipt_fails_before_child_launch(tmp_path,monkeypatch,field):
    path=tmp_path/'input.jsonl';path.write_text('{"record_kind":"header"}\n',encoding='utf-8')
    packet=packet_for(path);packet[field]='0'*64 if field=='input_sha256' else packet[field]+1
    monkeypatch.setattr('perfsage.workbench.processes.ProcessTree',lambda *a,**k:pytest.fail('launched invalid facts'))
    with pytest.raises(ValueError,match=field):
        invoke_report(dict(id='fixture',path=sys.executable,args=[]),tmp_path,packet,30,lambda:False,
            argument_builder=_arguments,task_name='version summary')


def test_deployment_protocol_probe_accepts_complete_fact_attachment(tmp_path):
    from release_probe_service import synthetic_agent,read_agent_calls
    config,calls=synthetic_agent(tmp_path)
    path=tmp_path/'input.jsonl';path.write_text(
        '{"record_kind":"header","analysis_kind":"version"}\n{"record_kind":"frame"}\n',encoding='utf-8')
    report=invoke_report(config['executables'][0],tmp_path,packet_for(path),30,lambda:False,
        argument_builder=_arguments,task_name='version summary')
    assert read_agent_calls(calls)[0]['mode']=='summary'
    assert 'SYNTHETIC_AGENT_SUMMARY' in Path(report['html_path']).read_text('utf-8')


def test_navigation_cap_does_not_stop_integrity_check_before_eof(tmp_path,monkeypatch):
    path=tmp_path/'input.jsonl'
    rows=[dict(record_kind='header')]+[dict(record_kind='frame',tail='A',
        optimization_proposals=[dict(change_target='saved function')],
        conclusions=[dict(status='supported')]) for _ in range(40)]
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
    packet=packet_for(path)
    from perfsage.vnext.agent_report import _verified_fact_packet
    verified=_verified_fact_packet(packet,lambda:False)
    assert verified['saved_guidance_lines']==list(range(2,10))
    assert verified['saved_supported_lines']==list(range(2,10))
    assert verified['input_integrity']['input_record_count']==41
    rows[-1]['tail']='B'
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
    monkeypatch.setattr('perfsage.workbench.processes.ProcessTree',lambda *a,**k:pytest.fail('launched changed tail'))
    with pytest.raises(ValueError,match='input_sha256'):
        invoke_report(dict(id='fixture',path=sys.executable,args=[]),tmp_path,packet,30,lambda:False,
            argument_builder=_arguments,task_name='version summary')
