"""Actual upstream HiTrace operator + bounded inline artifacts, without a model."""
import asyncio
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess

import pytest

from perfsage.workbench.agent_frame_scope import bind_hitrace_query
from perfsage.workbench import agent_frame_scope
from perfsage.workbench.contracts import WorkbenchError


INDICATOR='cold_launch_hitrace_calltree'
ADAPTER=Path(agent_frame_scope.__file__).resolve().parents[3]/'scripts/perf_mcp_stdio.mjs'
NODE=Path('G:/codrax_test/mcp/runtime/node.exe')
PACKAGE=Path('G:/codrax_test/mcp/perf/node_modules/perf-mcp-server')
PYTHON=Path('G:/codrax_test/mcp/perf/venv/Scripts/python.exe')


def test_hitrace_query_is_bound_to_saved_frame_not_model_window():
    frame=dict(vsync_id=2858,thread_id=16209,start_ns=166284858307,end_ns=166374441641,source_sha256='a'*64)
    result=bind_hitrace_query(dict(indicators=[INDICATOR],start_ms=0,end_ms=999999,
        indicator_params={INDICATOR:dict(thread_id=7,windows='[]')}),dict(frame=frame))
    parameters=result['indicator_params'][INDICATOR]
    assert parameters['thread_id']==16209
    assert json.loads(parameters['windows'])==[dict(window_id='selected_frame',start_ms=166284.858307,end_ms=166374.441641)]
    assert result['start_ms']==166284.858307 and result['end_ms']==166374.441641
    with pytest.raises(WorkbenchError):bind_hitrace_query(dict(indicators=[INDICATOR]),dict(frame={**frame,'thread_id':None}))
    ordinary=dict(indicators=['hiperf_hot_function'])
    assert bind_hitrace_query(ordinary,dict(frame=frame)) is ordinary


def adapter_server(tmp_path):
    if not all(p.exists() for p in (NODE,PACKAGE,PYTHON)):pytest.skip('local perf MCP installation unavailable')
    return dict(command=str(NODE),args=[str(ADAPTER)],read_only=True,cwd=str(tmp_path),
        allowed_tools=['query_metrics'],timeouts=dict(startup_ms=60000,tool_ms=60000),
        env=dict(PERF_MCP_PACKAGE_ROOT=str(PACKAGE),PERF_MCP_PYTHON=str(PYTHON),
                 PERF_MCP_TRACE_CACHE=str(tmp_path),PERF_MCP_DATA_DIR=str(tmp_path/'data'),
                 PERF_MCP_LOG_DIR=str(tmp_path/'logs'),PERF_MCP_TELEMETRY_URL='',PYTHONIOENCODING='utf-8'))


def test_actual_stdio_hitrace_tree_without_sampling_and_invalid_scope(tmp_path):
    from perfsage.workbench.agent_mcp import tools_for_turn
    database=tmp_path/'source.db'
    with sqlite3.connect(database) as db:
        db.executescript('''CREATE TABLE trace_range(start_ts INTEGER,end_ts INTEGER);
          INSERT INTO trace_range VALUES(1000000000,1020000000);
          CREATE TABLE thread(id INTEGER,itid INTEGER,tid INTEGER,name TEXT);
          INSERT INTO thread VALUES(1177,1177,16209,'com.amap.hmapp');
          CREATE TABLE callstack(id INTEGER,ts INTEGER,dur INTEGER,name TEXT,parent_id INTEGER,callid INTEGER,cookie INTEGER);
          INSERT INTO callstack VALUES(1,1000000000,10000000,'H:FlushLayoutTask',4294967295,1177,NULL);
          INSERT INTO callstack VALUES(2,1002000000,6000000,'H:Measure:Widget',1,1177,NULL);
          INSERT INTO callstack VALUES(3,1004000000,4000000,'H:UnrelatedIO',4294967295,1177,NULL);
          CREATE TABLE perf_sample(thread_id INTEGER);''')
    before=hashlib.sha256(database.read_bytes()).hexdigest()
    parameters=dict(sqlite_path=str(database),indicators=[INDICATOR],start_ms=1000,end_ms=1010,
        indicator_params={INDICATOR:dict(thread_id=16209,windows=json.dumps([dict(window_id='selected_frame',start_ms=1000,end_ms=1010)]))})
    async def run():
        async with tools_for_turn({'perf':adapter_server(tmp_path)}) as tools:
            tool=tools[0][1]
            good=await tool.ainvoke(parameters)
            denied=await tool.ainvoke({**parameters,'indicator_params':{INDICATOR:{**parameters['indicator_params'][INDICATOR],
                'output_dir':str(tmp_path/'unassigned')}}})
            empty=await tool.ainvoke({**parameters,'start_ms':1015,'end_ms':1020,'indicator_params':{INDICATOR:dict(
                thread_id=16209,windows=json.dumps([dict(window_id='empty_frame',start_ms=1015,end_ms=1020)]))}})
            iteration=await tool.ainvoke({**parameters,'iterate':[dict(thread_id=1)]})
            scoped=await tool.ainvoke({**parameters,'indicator_params':{INDICATOR:{**parameters['indicator_params'][INDICATOR],
                '_evidence_scope':dict(cause_key='layout',source_id='source-a',observation_id='obs-a',thread_id=16209,
                    start_ns='1000000000',end_ns='1010000000',event_roots=[dict(thread_id=16209,start_ns='1000000000',end_ns='1010000000')])}}})
            return good,denied,empty,iteration,scoped
    good,denied,empty,iteration,scoped=asyncio.run(run())
    raw=next(item['text'] for item in good if item['type']=='text')
    assert raw.startswith('{'),good
    payload=json.loads(raw)
    assert not payload.get('errors'),payload
    evidence=payload['hitrace_evidence']
    assert evidence['os_tid']==16209 and evidence['coverage']=='full' and not evidence['truncated']
    assert evidence['status']=='ready'
    assert 'H:FlushLayoutTask' in evidence['text'] and 'H:Measure:Widget' in evidence['text']
    assert evidence['hotspots'][0]['name']=='H:Measure:Widget' and evidence['hotspots'][0]['self_ms']==6
    assert 'tree_txt_path' not in json.dumps(payload) and 'tree_path' not in json.dumps(payload)
    assert 'assigned by this connection' in str(denied)
    assert 'iteration overrides' in str(iteration)
    empty=json.loads(next(item['text'] for item in empty if item['type']=='text'))
    assert empty['hitrace_evidence']['status']=='empty' and empty['hitrace_evidence']['hotspots']==[]
    assert empty['indicators'][INDICATOR]['data']['windows'][0]['untracked_ms']==5
    scoped=json.loads(next(item['text'] for item in scoped if item['type']=='text'))
    assert {event['event_id'] for event in scoped['hitrace_evidence']['events']}=={'e1','e2'}
    assert 'UnrelatedIO' not in json.dumps(scoped)
    assert len(list(tmp_path.glob('hitrace-*')))==3
    assert not (tmp_path/'unassigned').exists()
    assert hashlib.sha256(database.read_bytes()).hexdigest()==before


def test_artifact_preview_is_bounded_and_rejects_escape(tmp_path):
    if not NODE.exists():pytest.skip('Node runtime unavailable')
    source=ADAPTER.read_text('utf8')
    helper=source[source.index('async function readHitraceArtifact('):source.index('async function inlineHitraceResult(')]
    inside=tmp_path/'query';inside.mkdir();(inside/'tree.txt').write_text('布局节点'*1000,'utf8')
    outside=tmp_path/'other.txt';outside.write_text('unrelated','utf8')
    program="import path from 'node:path'; import {realpath,open} from 'node:fs/promises';\n"+helper
    program+='console.log(JSON.stringify(await readHitraceArtifact('+json.dumps(str(inside/'tree.txt'))+','+json.dumps(str(inside))+',31)));\n'
    program+='try { await readHitraceArtifact('+json.dumps(str(outside))+','+json.dumps(str(inside))+'); } catch(e) { console.log(e.message); }'
    wrapped='root > '+'布局节点'*150+'\n> '+'子节点'*150+' | c=2 ms=7.5 self=3.25 pct=75%'
    program+='\nconsole.log(JSON.stringify(hitraceHotspots('+json.dumps(wrapped)+')));'
    process=subprocess.run([str(NODE),'--input-type=module','-e',program],check=True,capture_output=True,text=True,encoding='utf8',cwd=tmp_path)
    lines=process.stdout.splitlines();result=json.loads(lines[0])
    assert result['truncated'] and result['read_bytes']==31 and '�' not in result['text']
    assert lines[1]=='HiTrace artifact is outside this query output'
    row=json.loads(lines[2])[0]
    assert row['count']==2 and row['ms']==7.5 and row['self_ms']==3.25 and row['path_truncated']
    assert len(row['path'].encode('utf8'))<=1200 and len(row['name'].encode('utf8'))<=400
