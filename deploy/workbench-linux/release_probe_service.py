"""Small, real service scenarios against isolated synthetic inputs."""
from collections import Counter
from contextlib import contextmanager,redirect_stderr
from copy import deepcopy
import base64
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from io import BytesIO,StringIO
import os
from pathlib import Path
import sys
from threading import Thread
import time
from unittest.mock import patch
from zipfile import ZipFile


SERVICE_SCENARIOS=('single_trace','multiple_traces','trace_comparison','marker_analysis','fence_window',
                   'startup_window','startup_discovery','version_target','version_comparison','sys_trace_comparison',
                   'agent_low','agent_medium','agent_high')


def check_dispatcher(anchor, scratch):
    """Read the candidate's synthetic jobs through the retained scheduler's APIs."""
    from perfsage.workbench import worker
    from perfsage.workbench.storage import Store
    from perfsage.workbench.version_source_lifecycle import owns_versions
    from perfsage.vnext import tasks

    if Path(worker.__file__).resolve() != anchor/'src/perfsage/workbench/worker.py':
        raise ValueError('dispatcher probe imported the wrong worker: '+worker.__file__)
    report=json.loads((scratch/'acceptance.json').read_text(encoding='utf8'))
    store=Store(scratch/'s')
    scenarios={row['name']:row for row in report['scenarios']}
    for name in SERVICE_SCENARIOS:
        evidence=scenarios[name]['evidence']
        with store.db() as db:
            job=db.execute('SELECT * FROM jobs WHERE id=?',(evidence['job_id'],)).fetchone()
        if not job or job['engine_run_id']!=evidence['run_id']:
            raise ValueError('dispatcher job mismatch: '+name)
        request=worker.validate_request(job)
        if owns_versions(store,request)!=(name in ('version_target','version_comparison')):
            raise ValueError('dispatcher version ownership mismatch: '+name)
        workspace=worker.execution_workspace(store,job)
        result=tasks.lookup_task(workspace,job['engine_request_id'])
        if (not result or result['run_id']!=job['engine_run_id'] or result['status']!='completed'
                or evidence['result'] not in result['artifacts'].values() or 'report.html' not in result['artifacts']):
            raise ValueError('dispatcher task or artifact mismatch: '+name)
        status,summary=worker.publication_summary(store,job,request,result)
        if (status!=job['status'] or status!=evidence['job_status'] or summary['input_error_count']
                or summary.get('goal_outcome')!=json.loads(job['projection']).get('goal_outcome')):
            raise ValueError('dispatcher recovery outcome mismatch: '+name)
    print(f'Dispatcher {anchor.name} verified {len(SERVICE_SCENARIOS)} candidate jobs',flush=True)


if __name__=='__main__':
    anchor,scratch=map(Path,sys.argv[1:3])
    check_dispatcher(anchor,scratch)
    (scratch/'dispatcher.json').write_text(json.dumps(dict(anchor=str(anchor),
        candidate=str(Path(__file__).resolve().parents[2]),files=sys.argv[3:])),encoding='utf8')


def synthetic_agent(scratch):
    """Exercise the configured CLI boundary without production tools or a model."""
    scratch=Path(scratch);script=scratch/'acceptance-agent.py';calls=scratch/'agent-calls.jsonl'
    script.write_text(r'''import argparse,hashlib,json
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--request');p.add_argument('--request-json')
p.add_argument('--workbench-frame')
p.add_argument('--htrace',action='append',default=[]);p.add_argument('--root-causes-out')
p.add_argument('--report-html');p.add_argument('--report-md');p.add_argument('--log',action='append',default=[]);p.add_argument('--mode');p.add_argument('--calls',required=True);p.add_argument('--cache-dir');p.add_argument('--pipeline-max-steps',type=int)
a=p.parse_args()
# Standard frame requests own the report path and omit --request-json.
# On Windows the child may run in a shorter working directory.
request_path=Path(a.request_json) if a.request_json else Path(a.report_md or a.root_causes_out).with_name('request.json')
packet=json.loads(request_path.read_text('utf-8'))
kind=packet.get('analysis_task');mode='frame'
interval=kind in ('trace_difference_analysis','single_trace_interval_analysis')
if kind in ('frame_difference_analysis','single_frame_analysis','trace_difference_analysis','single_trace_interval_analysis'):
 mode='frame_standard'
 assert len(a.htrace)<=1
 assert bool(a.workbench_frame)==bool(packet.get('workbench_frame'))
 if not a.workbench_frame:assert a.request==packet['question']
 assert (len(packet['clips'])==2)==(kind in ('frame_difference_analysis','trace_difference_analysis'))
 facts=Path(packet['preanalysis']['path']);assert facts.is_file()
 assert all(Path(clip['path']).is_file() and clip['start_ns']<clip['end_ns'] for clip in packet['clips'])
 raw=facts.read_bytes()
 text=raw.decode('utf-8')
 assert facts.name=='preanalysis.md' and '## 目标帧' in text
 assert not any(path.endswith('.jsonl') for path in a.log)
 assert '匹配复核' not in packet['question'] and 'reference_only' not in packet['question']
 if interval:
  assert a.root_causes_out and Path(a.root_causes_out)==Path(a.report_md).with_name('root-causes.json')
  assert not a.log, 'Trace interval requests carry the investigation context in the question'
  assert packet.get('investigation_id') and packet['frames']==[packet['frame']]
  assert hashlib.sha256(raw).hexdigest()==packet['preanalysis']['sha256']
  selected=packet['preanalysis']['observation_ids']
  assert selected[0]==packet['frame']
  assert ('## 基线帧' in text)==(len(selected)>1)
  anchor=packet['frame_scope']['current']
  target=text.split('## 目标帧',1)[1].split('## 基线帧',1)[0]
  assert f"线程 ID：{anchor['tid']}。" in target
  assert f"帧范围：[{anchor['start_ns']}, {anchor['end_ns']}) ns。" in target
  if a.workbench_frame:
   handoff_path=Path(a.workbench_frame)
   assert str(handoff_path)==packet['workbench_frame']['path']
   handoff=json.loads(handoff_path.read_text('utf-8'))
   assert handoff['schema']=='workbench-frame/1' and handoff['investigation_id']==packet['investigation_id']
   assert handoff['request']==packet['question'] and handoff['target']['frame']==anchor
  else:
   scope=f"线程号 {anchor['tid']}，时间范围 [{anchor['start_ns']}, {anchor['end_ns']}) ns。"
   assert scope in a.request, scope
  # The matched baseline is itself jank. Frame decisions investigate the target alone.
  target_only=kind=='single_trace_interval_analysis' and packet['operation']['test_scene_name'] in ('acceptance','music','scroll')
  if target_only:
   assert selected==[packet['frame']] and [clip['side'] for clip in packet['clips']]==['target']
   assert '仅分析指定的目标帧' in packet['question']
   assert '帧匹配预分析参考' not in text
  else:
   assert '帧匹配预分析参考' in text
  assert len({clip['side'] for clip in packet['clips']})==len(packet['clips'])
  for clip in packet['clips']:
   side='目标' if clip['side']=='target' else '基线'
   if a.workbench_frame:assert handoff[clip['side']]['path']==clip['path']
   else:assert f"{side} Trace 裁片：{clip['path']}" in a.request
   if target_only:
    # The saved measurement and doFrame anchor coincide.
    assert clip['export_start_ns']==clip['start_ns']==anchor['start_ns']
    assert clip['export_end_ns']==clip['end_ns']==anchor['end_ns']
   else:
    assert clip['export_start_ns']==max(clip['trace_start_ns'],clip['start_ns']-200000000)
    assert clip['export_end_ns']==min(clip['trace_end_ns'],clip['end_ns']+200000000)
   assert clip['trace_start_ns']<=clip['export_start_ns']<clip['export_end_ns']<=clip['trace_end_ns']
   assert clip['export_receipt']['start_ns']==clip['export_start_ns']
   assert clip['export_receipt']['end_ns']==clip['export_end_ns']
   assert clip['export_receipt']['event_count']>0
 else:
  assert not a.root_causes_out and str(facts) in a.log
  assert any(line.startswith('目标 Trace：') for line in a.request.splitlines())
  assert '；线程 ID：' in a.request and '；帧 Vsync：' in a.request
elif kind=='application_startup':
 mode='startup'
 assert len(a.htrace)<=1
 assert packet['startup_analysis_owner']=='codrax_agent'
 for row in packet['startups']:
  assert Path(row['trace_text_path']).is_file() and row['trace_text_path'] in a.request
  assert row['start_ns']<row['end_ns'] and row['thread_id']>0
  assert row['context_start_ns']==max(0,row['start_ns']-500000000)
  assert row['context_end_ns']==row['end_ns']+500000000
elif kind in ('version_jank_summary','fence_window_summary'):
 mode='summary'
 assert not a.htrace and not a.root_causes_out and a.mode=='code'
 path=Path(packet['evidence_path']);assert str(path) in a.request
 assert a.log==[str(path)] and packet['input_delivery']=='attached_log_catalog'
 assert packet['input_integrity']['status']=='verified'
 assert path.stat().st_size==packet['input_bytes']
 with path.open(encoding='utf-8') as stream:
  header=json.loads(next(stream));assert header['record_kind']=='header'
  assert header['analysis_kind'] in ('version','fence-gap')
  count=sum(1 for line in stream if json.loads(line));assert count>0 and count+1==packet['input_record_count']
elif kind=='operation_degradation_comparison':
 mode='operation'
 assert a.mode=='code' and not a.htrace and not a.root_causes_out
 path=Path(packet['evidence_path']);assert str(path) in a.request
 assert a.log==[str(path)] and packet['input_integrity']['status']=='verified'
 records=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
 assert len(records)==packet['input_record_count'] and path.stat().st_size==packet['input_bytes']
 assert records[0]['operation']==packet['operation']
 assert all(row['operation_id']==packet['operation']['operation_id'] for row in records[1:])

else:
 assert a.root_causes_out and len(a.htrace)==1 and Path(a.htrace[0]).is_file()
 assert a.report_md
 Path(a.report_md).write_text('Synthetic frame analysis found no confirmed cause.',encoding='utf-8')
if interval or mode=='frame':
 # Explicitly unknown: protocol acceptance must never invent a confirmed cause.
 result=dict(artifact_schema_version=1,status='unavailable',reason_code='synthetic_protocol_only')
 if a.workbench_frame:
  selection=dict(schema=handoff['schema'],investigation_id=handoff['investigation_id'],
      receipt_id='synthetic-'+handoff['investigation_id'],selection_grade='unverified',
      reason='synthetic_protocol_only')
  final=dict(selection=selection,comparison_status='incomparable',comparison_reason='synthetic_protocol_only')
  for role in ('target','baseline'):
   if role not in handoff:continue
   side=handoff[role]
   final[role]={key:side[key] for key in ('source_id','source_version','platform','search','coverage','frame','window') if key in side}
   selection[role]={key:side[key] for key in ('source_id','source_version','search','frame') if key in side}
   selection[role]['verified']=False
  if 'baseline' in handoff:selection['baseline_clue']=handoff['baseline'].get('frame')
  result['workbench_frame']=final
 Path(a.root_causes_out).write_text(json.dumps(result),encoding='utf-8')
if mode!='frame':
 text='SYNTHETIC_AGENT_'+mode.upper()
 Path(a.report_html).write_text('<!doctype html><html><body><h1>'+text+'</h1><p>'+text+' saved evidence comparison.</p></body></html>',encoding='utf-8')
 Path(a.report_md).write_text('# '+text,encoding='utf-8')
with Path(a.calls).open('a',encoding='utf-8') as stream:
 stream.write(json.dumps(dict(mode=mode,request=str(request_path),request_kind=kind))+chr(10))
''',encoding='utf-8')
    return dict(enabled=False,semantic_version='deployment-acceptance-agent/1',timeout_seconds=30,
        executables=[dict(id='acceptance',path=sys.executable,args=[str(script),'--request','{request_prompt}',
            '--request-json','{request_json}','--htrace','{trace_path}','--root-causes-out','{output_json}',
            '--calls',str(calls)])]),calls


def read_agent_calls(path):
    return [json.loads(line) for line in path.read_text('utf-8').splitlines()] if path and path.is_file() else []


def baseline_trace(raw):
    return raw.replace(b'1.080000:',b'1.050000:').replace(b'1.090000:',b'1.060000:')


def verify_trace_result(analysis,targets,baselines):
    from perfsage.vnext.frame_card_records import SCHEMA
    assert analysis['frame_card_schema']==SCHEMA
    assert analysis['findings']
    assert analysis['coverage']['invalid_traces']==0,analysis['coverage']
    assert all(source['status']=='observed' and not source.get('error') for source in analysis['sources'])
    assert sum(source['side']=='target' for source in analysis['sources'])==targets
    assert sum(source['side']=='baseline' for source in analysis['sources'])==baselines
    assert {source['side'] for source in analysis['sources']}==({'target','baseline'} if baselines else {'target'})
    rows=analysis['findings']
    assert all(row['frame_result_complete'] for row in rows)
    reverse=[r['frame_card'] for r in rows if r['side']=='baseline' and r.get('metric_kind')=='jank']
    assert len(reverse)==baselines,dict(step='reverse_frame_count',expected=baselines,observed=len(reverse))
    for card in reverse:
        assert card.get('comparison_direction')=='baseline_to_target' and card['baseline_match']['matched']
        assert card['target']['frame_duration_ms']==60.0 and card['baseline']['frame_duration_ms']==90.0
        delta=card['target']['frame_attribution_difference']
        assert delta['status']=='measured' and delta['duration_us']==-30000,dict(step='reverse_delta',observed=delta)
    if baselines:
        # The acceptance captures each contain one jank. Check the exact
        # source and VSync in both directions, even for equal durations.
        from collections import Counter
        pairs={'target':Counter(),'baseline':Counter()}
        for row in rows:
            if row.get('metric_kind','jank')!='jank':continue
            card=row['frame_card']
            own=(row['source_id'],card['target']['vsync_id'])
            peer=(card['baseline']['source_id'],card['baseline']['vsync_id'])
            score=card['baseline_match']['score']
            pair=(own,peer) if row['side']=='target' else (peer,own)
            pairs[row['side']][pair,score]+=1
        assert pairs['target']==pairs['baseline'],dict(step='reciprocal_frame_pairs',observed=pairs)
    # Final findings retain baseline cards as well as target cards.
    rows=[row for row in rows if row['side']=='target']
    assert len(rows)==targets,dict(step='target_frame_count',expected=targets,observed=len(rows))
    assert all(row['side']=='target' and row['frame_card']['target']['frame_duration_ms']==90.0 for row in rows), dict(
        step='target_frame_duration',expected_ms=90.0,observed=[dict(side=row['side'],
            duration_ms=row['frame_card']['target'].get('frame_duration_ms'),
            window_status=row['frame_card']['target'].get('frame_window_status')) for row in rows])
    counts=analysis['overview']['version_comparison']
    assert counts['target_frame_count']==targets and counts['baseline_frame_count']==baselines
    for row in rows:
        card=row['frame_card'];results=card['target']['analysis_results']
        assert results and results[0]['status']=='supported' and results[0]['evidence']
        if row['side']=='target' and baselines:
            assert card['baseline_match']['matched'] and card['baseline']['frame_duration_ms']==60.0, dict(
                step='baseline_frame_duration',expected_ms=60.0,matched=card['baseline_match']['matched'],
                duration_ms=card['baseline']['frame_duration_ms'])
            # The synthetic 60 ms baseline is itself jank. Native admission
            # preserves both single-frame causes and skips pair differences.
            assert card['difference_investigation']['status']=='baseline_jank_not_compared',dict(
                step='baseline_jank_difference_admission',observed=card['difference_investigation'])
            assert card['difference_results']==[] and card['conclusion_mode']=='target',dict(
                step='baseline_jank_difference_results',differences=card['difference_results'],
                conclusion_mode=card['conclusion_mode'])
            baseline_results=card['baseline']['analysis_results']
            assert baseline_results and baseline_results[0]['status']=='supported' and baseline_results[0]['evidence'],dict(
                step='baseline_own_root_causes',observed=baseline_results)


def verify_single_summary_phases(evidence,operations):
    phases=evidence['summary_phases']
    assert phases[:1]==['followup'],evidence
    phases=phases[1:]
    for start in ('single-first','single-revised'):
        expected={start:operations,'single-select':operations,'single-write':operations}
        if start=='single-revised':
            expected['frame-decision']=operations
        size=sum(expected.values())
        batch,phases=phases[:size],phases[size:]
        seen=Counter()
        for phase in batch:
            seen[phase]+=1
            if start=='single-revised':
                assert seen['frame-decision']>=seen[start],evidence
            assert seen[start]>=seen['single-select']>=seen['single-write'],evidence
        assert seen==expected,evidence
    assert phases==['version-plan','version-write','version-audit',
                    'application-plan','application-verify','application-write','application-audit'],evidence


def startup_discovery_trace():
    # Same launch/draw identity shape as the existing native startup fixture.
    rows=[
        'launcher-2 (2) [002] .... 1.970000: print: B|2|publishMotionEvent(inputChannel=com.launcher/home, action=1)',
        'launcher-2 (2) [002] .... 1.971000: print: E',
        'system_server-1 (1) [002] .... 1.980000: print: B|1|startActivityInner',
        'system_server-1 (1) [002] .... 1.981000: print: E',
        'system_server-1 (1) [002] .... 1.985000: print: C|1|Start proc: com.example.app',
        'com.example.app-100 (100) [000] .... 1.990000: print: B|100|bindApplication',
        'com.example.app-100 (100) [000] .... 1.991000: print: E',
        'com.example.app-100 (100) [000] .... 2.000000: print: B|100|activityStart',
        'com.example.app-100 (100) [000] .... 2.001000: print: E',
        'com.example.app-100 (100) [000] .... 2.010000: print: B|100|activityResume',
        'com.example.app-100 (100) [000] .... 2.011000: print: E',
        'com.example.app-100 (100) [000] .... 2.020000: print: B|100|Choreographer#doFrame 91',
        'RenderThread-101 (100) [001] .... 2.025000: print: B|101|DrawFrames 91',
        'com.example.app-100 (100) [000] .... 2.030000: print: E',
        'com.example.app-100 (100) [000] .... 2.035000: print: C|100|QueuedBuffer - com.example.app/surface',
        'RenderThread-101 (100) [001] .... 2.040000: print: E',
    ]
    for cpu,tid in ((0,100),(1,101)):
        rows.extend(['other-20 (20) [%03d] .... 1.900000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=%d'%(cpu,tid),
            '%s-%d (100) [%03d] .... 2.100000: sched_switch: prev_pid=%d prev_state=S ==> next_pid=20'%
            ('com.example.app' if tid==100 else 'RenderThread',tid,cpu,tid)])
    rows.sort(key=lambda line:float(line.split(' .... ')[1].split(':')[0]))
    return ('\n'.join(rows)+'\n').encode()


def window_trace(kind):
    events=[]
    def marker(tid,pid,name,stamp,tag,payload):
        if tid==42:name='com.example.app'
        events.append((stamp,'%s-%d ( %d) [000] .... %.6f: print: %s|%d|%s\n' %
                       (name,tid,pid,stamp,tag,pid,payload)))
    if kind=='startup':
        for tid,pid,name,stamp,tag,payload in (
            (20,20,'launcher',1.0,'B','publishMotionEvent(inputChannel=launcher, action=1)'),
            (20,20,'launcher',1.001,'E',''),(30,30,'system_server',1.03,'B','startActivityInner'),
            (30,30,'system_server',1.04,'E',''),(30,30,'system_server',1.09,'C','Start proc: com.example.app'),
            (42,42,'app',1.10,'B','bindApplication'),
            (42,42,'app',1.11,'B','measure'),(42,42,'app',1.24,'E',''),(42,42,'app',1.25,'E',''),
            (42,42,'app',1.26,'B','activityStart'),(42,42,'app',1.27,'E',''),
            (42,42,'app',1.30,'B','activityResume'),(42,42,'app',1.31,'E',''),
            (42,42,'app',1.35,'B','Choreographer#doFrame 91'),
            (44,42,'RenderThread',1.36,'B','DrawFrames 91'),(42,42,'app',1.38,'E',''),
            (44,42,'RenderThread',1.39,'B','eglSwapBuffers'),(44,42,'RenderThread',1.40,'E',''),
            (44,42,'RenderThread',1.405,'E',''),
            (555,555,'surfaceflinger',1.401,'C','Present Fence Layer - com.example.app/Main#0|1'),
            (42,42,'app',1.45,'B','contentDone'),(42,42,'app',1.50,'E','')):
            marker(tid,pid,name,stamp,tag,payload)
        end=1.51
    else:
        marker(42,42,'app',1.0,'B','Choreographer#doFrame 1')
        marker(42,42,'app',1.001,'B','measure')
        marker(42,42,'app',1.08,'E','');marker(42,42,'app',1.09,'E','')
        marker(555,555,'surfaceflinger',1.091,'B','Waiting for PresentFence')
        marker(555,555,'surfaceflinger',1.18,'E','');end=1.20
    events.extend([(.99,'other-20 ( 20) [000] .... 0.990000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=42\n'),
        (end,'com.example.app-42 ( 42) [000] .... %.6f: sched_switch: prev_pid=42 prev_state=S ==> next_pid=20\n'%end)])
    if kind=='startup':
        events.extend([(.99,'other-21 ( 21) [001] .... 0.990000: sched_switch: prev_pid=21 prev_state=R ==> next_pid=44\n'),
            (end,'RenderThread-44 ( 42) [001] .... %.6f: sched_switch: prev_pid=44 prev_state=S ==> next_pid=21\n'%end)])
    return ''.join(line for _,line in sorted(events)).encode()


def _restore_summary_pages(pages):
    """Reassemble the existing typed fragment contract for synthetic assertions."""
    from perfsage.vnext.summary_llm import _json
    fragments=[fragment for page in pages for fragment in page]
    if len(fragments)==1 and fragments[0].get('record_kind')!='saved_fact_fragment':return fragments[0]
    assert fragments and all(part.get('record_kind')=='saved_fact_fragment' for part in fragments)
    assert [part['fragment_index'] for part in fragments]==list(range(len(fragments)))
    checksum=fragments[0]['record_sha256'];result={};strings={}
    def assign(path,value):
        node=result
        for index,key in enumerate(path):
            if isinstance(node,list):
                while len(node)<=key:node.append(None)
            if index==len(path)-1:node[key]=value;return
            if isinstance(node,list):
                if node[key] is None:node[key]=[] if isinstance(path[index+1],int) else {}
            else:node.setdefault(key,[] if isinstance(path[index+1],int) else {})
            node=node[key]
    for part in fragments:
        assert part['record_sha256']==checksum
        path=part['path'];span=part.get('string_span')
        if span:
            if tuple(path) not in strings:assign(path,'')
            previous=strings.setdefault(tuple(path),['',span['total_chars']])
            assert len(previous[0])==span['start_char'] and previous[1]==span['total_chars']
            assert span['end_char']-span['start_char']==len(part['value'])
            previous[0]+=part['value']
        else:assign(path,part['value'])
    for path,(value,total) in strings.items():
        assert len(value)==total;assign(path,value)
    assert hashlib.sha256(_json(result).encode('utf8')).hexdigest()==checksum
    return result


def synthetic_summary_message(message):
    """Reply to the real saved-evidence tool protocol, without a model."""
    messages=message['messages']
    initial=json.loads(next(row['content'] for row in messages if row['role']=='user'))
    if isinstance(initial,dict) and initial.get('scope')=='application':
        assert not message.get('tools') and initial['facts']
        assert all(item['text'] and item['operation'] for item in initial['facts'].values())
        assert len(messages)==2
        stage=initial['stage']
        refs=list(initial['facts'])
        if stage=='plan':
            answer=dict(groups=[dict(question='界面测量是否重复出现',refs=refs)])
        elif stage=='verify':
            assert initial['groups']['G1']['refs']==refs
            assert all(f['evidence'] for f in initial['facts'].values())
            answer=dict(checks=dict(G1=dict(support=refs,counter=[],reason='已保存的测量负载')))
        elif stage=='write':
            assert initial['checks']['G1']['support']==refs
            answer=dict(issues=dict(G1=dict(title='界面测量负载',text='SYNTHETIC_APPLICATION_SUMMARY')))
        else:
            assert stage=='audit' and 'checks' not in initial and 'groups' not in initial
            assert initial['draft']['G1']['text']=='SYNTHETIC_APPLICATION_SUMMARY'
            assert initial['draft']['G1']['support']==refs
            assert all(f['evidence'] for f in initial['facts'].values())
            answer=dict(decisions=dict(G1=dict(verdict='accept',reason='原操作测量支持')))
        return dict(role='assistant',content=json.dumps(answer)),'application-'+stage
    if isinstance(initial,dict) and initial.get('scope')=='workbench_focus':
        # Keep the default candidate order and request no extra synthetic investigations.
        if initial.get('stage') in ('review','post_review'):
            assert initial['operations'] or initial['candidates']['rows']
            return dict(role='assistant',content='{"followups":[]}'),'focus-review'
        assert initial['catalogue']['rows'] and 'request' not in initial
        return dict(role='assistant',content='{"priorities":[]}'),'focus-plan'
    if isinstance(initial,dict) and initial.get('scope')=='frame_decision':
        decisions=[]
        for candidate in initial['candidates']:
            identity=candidate['id']
            assert candidate['supplement'][identity]['depth']['status']=='measured'
            decisions.append(dict(id=identity,action='investigate',verification='mechanism',
                                  reason='核实 measure 调用内的调度切换能否解释该帧耗时'))
        return dict(role='assistant',content=json.dumps(dict(decisions=decisions))),'frame-decision'
    if isinstance(initial,dict) and (initial.get('operation') or {}).get('mode')=='single':
        ref, = [key for key,fact in initial['facts'].items() if fact['kind']=='preanalysis_root'
               and 'measure' in fact['points']]
        if 'plan' in initial:
            assert initial['plan'][0]['refs']==[ref]
            answer=dict(overview='SYNTHETIC_OPERATION_SUMMARY 界面测量负载较高。',
                        items=[dict(index=0,title='界面测量（measure）',text='测量负载涉及 1 帧。')],show_timeline=False)
            phase='single-write'
        else:
            answer=dict(items=[dict(finding='界面测量负载较高',refs=[ref])])
            phase='single-revised' if initial['investigation'] else 'single-first'
        return dict(role='assistant',content=json.dumps(answer)),phase
    if isinstance(initial,dict) and 'candidates' in initial and 'focus_questions' in initial:
        assert list(initial['candidates'])==['0']
        answer={'0':dict(decision='P1',reason='代表帧有测量负载',role='core',
                         business='界面测量耗时较高',mechanism='测量负载')}
        return dict(role='assistant',content=json.dumps(answer)),'single-select'
    if isinstance(initial,dict) and initial.get('scope')=='version' and 'catalog' in initial:
        single=initial['catalog'].get('single_version')
        if 'draft' in initial:
            answer=dict(revised=None,decisions=[[key,1,'均观察到测量负载'] for key in initial['checklist']])
            phase='version-audit'
        elif 'facts' in initial:
            refs=[key for key,fact in initial['facts'].items() if fact['kind']=='preanalysis_root']
            assert sorted(initial['facts'][ref]['operation'] for ref in refs)==sorted(initial['catalog']['operations'])
            if single:
                assert len(refs)==2
                answer=dict(overview='SYNTHETIC_DIRECT_SUMMARY 两项操作均观察到测量负载。',overview_refs=refs,
                            items=[dict(priority='P1',title='界面测量负载',text='两项操作均有界面测量负载。',
                                        claim='mechanism',reason='涉及两项操作',limit='未确认共同原因',refs=refs)])
            else:
                answer=dict(overview='SYNTHETIC_DIRECT_SUMMARY 双侧均观察到测量负载。',overview_refs=refs,
                            items=[dict(priority='P3',title='界面测量负载',text='目标侧测量负载较高。',
                                        claim='mechanism',reason='两侧均有测量负载',limit='丢帧数持平',refs=refs)])
            phase='version-write'
        else:
            refs=[key for key,fact in initial['index'].items() if fact['kind']=='preanalysis_root']
            answer=dict(groups=[dict(question='界面测量负载是否重复出现',refs=refs)])
            phase='version-plan'
        return dict(role='assistant',content=json.dumps(answer)),phase
    if isinstance(initial,dict) and initial.get('scope')=='operation_comparison' and 'findings' in initial:
        assert list(initial['findings'])==['1']
        if 'issue_order' in initial:
            assert initial['issue_order']==['1']
        else:
            assert initial['regression_by_status'] and initial['unique_target_frames']
        # Keep the publication marker without copying frame counts into the priority sentence.
        marker=initial['draft_overview'].split()[0]
        answer=dict(priorities={'1':'P3'},overview=[dict(finding_id='1',text=marker+' 界面测量负载增加。')])
        return dict(role='assistant',content=json.dumps(answer)),'operation-priority'
    if isinstance(initial,dict) and initial.get('phase') in ('first','revised'):
        from perfsage.vnext.operation_summary_evidence import EVIDENCE_SCHEMA

        assert [row['role'] for row in messages]==['system','user']
        phase=initial['phase']
        fields={'schema','scope','phase','facts','investigation','omitted_facts'}
        if initial['scope']=='operation_comparison' and 'frame_count_balance' in initial:
            fields.add('frame_count_balance')
            assert initial['frame_count_balance']['text'].strip()
        if 'evidence_lookup' in initial:
            assert message['tools']
            fields.update(('frame_followup','evidence_lookup','focus_questions'))
        else:
            assert message['response_format']=={'type':'json_object'} and not message.get('tools')
        if phase=='revised' and 'first_summary' in initial:
            fields.add('first_summary')
            assert set(initial['first_summary'])=={'overview','items'}, 'invalid first_summary fields'
        assert set(initial)==fields, f'{phase} operation summary fields: {sorted(initial)}'
        assert initial['schema']==EVIDENCE_SCHEMA and initial['scope'] in ('single_operation','operation_comparison')
        facts=initial['facts']
        assert facts, f'{phase} operation summary has no facts'
        by_kind={fact['kind']:ref for ref,fact in facts.items()}
        refs=[by_kind[kind] for kind in ('startup_frame_evidence','execution_coverage','application_behavior','startup_state')
              if kind in by_kind]
        answer=dict(overview='SYNTHETIC_OPERATION_SUMMARY_'+phase.upper(),
                    overview_refs=refs or [next(iter(facts))],items=[])
        return dict(role='assistant',content=json.dumps(answer)),'operation-'+phase
    if isinstance(initial,list) or (isinstance(initial,dict) and 'sections' in initial):
        assert [row['role'] for row in messages]==['system','user']
        assert message['response_format']=={'type':'json_object'} and not message.get('tools')
        if isinstance(initial,list):
            assert initial and all(set(row) in ({'ref','kind','frames','impact_ns'},{'ref','frames','wait_ms'})
                                   for row in initial)
            assert len({row['ref'] for row in initial})==len(initial)
            return dict(role='assistant',content=json.dumps({'requests':[]})),'followup'
        sections=[]
        for section in initial['sections']:
            assigned=[ref for topic in section['topics'] for ref in topic['refs']]
            assert sorted(assigned)==sorted(row['id'] for row in section['facts'])
            paragraphs=[dict(topic=topic['topic'],title=topic['titles'][0],text=topic['draft'])
                        for topic in section['topics']]
            sections.append(dict(section=section['section'],paragraphs=paragraphs))
        return dict(role='assistant',content=json.dumps({'sections':sections})),'compose'
    assert isinstance(initial,dict), 'unsupported summary request'
    isolated=initial.get('stage') in ('final_summary','final_review')
    delivered=initial.get('delivered_data',[]) if isolated else []
    final_review=isolated and initial['stage']=='final_review'
    if isolated:
        assert message.get('tool_choice')=='none' and not message.get('tools'), 'final summary must disable tools'
        assert message.get('response_format')=={'type':'json_object'}, 'final summary JSON mode missing'
        assert [row['role'] for row in messages]==['system','user'], 'final summary retained tool control history'
        initial=initial['initial']
    assert isinstance(initial.get('inventory'),dict), 'summary agent inventory missing'
    names={call['id']:call['function']['name'] for row in messages
           for call in row.get('tool_calls',[])}
    replies=[(names[row['tool_call_id']],json.loads(row['content']))
             for row in messages if row['role']=='tool']
    if isolated:replies=[(row['tool'],row['result']) for row in delivered]
    def tool(name,arguments,phase):
        advertised={row['function']['name'] for row in message.get('tools',[])}
        assert name in advertised, 'summary tool not advertised: '+name
        return dict(role='assistant',content=None,tool_calls=[dict(id='probe-'+phase,type='function',
            function=dict(name=name,arguments=json.dumps(arguments)))]),phase
    matching=initial.get('frame_matching_inventory')
    reviewed=[value for name,value in replies if name=='review_frame_matches']
    if matching and not (reviewed and reviewed[-1]['complete']):
        inventory=reviewed[-1].get('next_inventory') if reviewed else matching
        assert inventory and inventory['frames'], 'matching review inventory missing'
        reviews=[dict(target_observation_id=row['target']['observation_id'],
            candidate_observation_id=(row.get('baseline') or {}).get('observation_id',''),
            decision='reference_only' if row.get('baseline') else 'insufficient',
            reason='Synthetic saved-candidate protocol check; no inferred correspondence.')
            for row in inventory['frames']]
        return tool('review_frame_matches',dict(frame_reviews=reviews),'matching-'+str(len(reviewed)))
    summaries=initial.get('operation_summary_status',[])
    summary_requests=[json.loads(call['function']['arguments']) for row in messages
        for call in row.get('tool_calls',[]) if call['function']['name']=='read_operation_summary']
    if isolated:summary_requests=[row['arguments'] for row in delivered if row['tool']=='read_operation_summary']
    operation_only=initial['inventory'].get('scope')=='saved_operation_results_only'
    if operation_only:
        assert {row['function']['name'] for row in message.get('tools',[])}<= {'list_operations','read_operation_summary'}
        assert all(name in ('list_operations','read_operation_summary') for name,value in replies)
    if replies and replies[-1][0]=='read_operation_summary' and replies[-1][1].get('next_part') is not None:
        return tool('read_operation_summary',dict(operation_id=summary_requests[-1]['operation_id'],
            part=replies[-1][1]['next_part']),'operation-read-'+str(replies[-1][1]['next_part']))
    unread=next((row for row in summaries if row['operation_id'] not in
        {request['operation_id'] for request in summary_requests}),None)
    if unread:
        return tool('read_operation_summary',dict(operation_id=unread['operation_id']),
            'operation-read-'+str(len(summary_requests)))
    if operation_only:
        responses=[value for name,value in replies if name=='read_operation_summary']
        assert len(responses)==len(summary_requests)
        restored=[]
        for operation in summaries:
            entries=[(request,value) for request,value in zip(summary_requests,responses)
                if request['operation_id']==operation['operation_id']]
            assert entries and entries[-1][1]['next_part'] is None, 'operation summary not fully delivered'
            assert [request.get('part',0) for request,value in entries]==list(range(len(entries)))
            assert all(value['next_part']==index+1 for index,(request,value) in enumerate(entries[:-1]))
            restored.append(_restore_summary_pages([value['summary'] for request,value in entries]))
        assert restored, 'version operation results missing'
        originals=[row['synthesis'] for row in restored if row.get('synthesis')]
        for row in restored:
            for frame in row.get('frame_results') or []:
                if frame.get('status')=='succeeded':assert frame.get('answer_markdown','').strip(), 'successful frame answer missing'
        if originals:answer=originals[0]
        else:
            frames=[frame for row in restored for frame in row.get('frame_results') or [] if frame.get('status')=='succeeded']
            assert frames, 'saved successful Codrax results missing'
            refs=list(dict.fromkeys(frame['target_frame']['observation_id'] for frame in frames))
            text='SYNTHETIC_DIRECT_SUMMARY '+frames[0]['answer_markdown'][:400]
            answer=dict(summary=text,summary_evidence_refs=refs,highlights=[],issues=[],other_issues='',
                limitations='Synthetic saved Codrax results only; no additional native evidence read.')
        return dict(role='assistant',content=json.dumps(answer)), 'review' if final_review else 'answer'
    if not any(name=='query_facts' for name,value in replies):
        return tool('query_facts',dict(side='target'),'query')
    if replies[-1][0]=='query_facts':
        facts=replies[-1][1]['facts']
        assert facts and facts[0]['side']=='target', 'summary target locator missing'
        return tool('read_evidence',dict(observation_id=facts[0]['observation_id']),'read')
    read=next(value for name,value in reversed(replies) if name=='read_evidence')
    assert read['fully_read'] and read['next_part'] is None, 'synthetic summary fact must be fully read'
    frame=read['fact'];root=frame['conclusions'][0];refs=[frame['observation_id']]
    text='SYNTHETIC_DIRECT_SUMMARY saved evidence comparison.'
    answer=dict(summary=text,summary_evidence_refs=refs,
        highlights=[dict(text='SYNTHETIC_DIRECT_SUMMARY',evidence_refs=refs)],
        issues=[dict(priority='P1',title='Synthetic saved issue',detail=text,
            recommendation='Synthetic protocol check only; no optimization claim.',
            evidence_refs=refs,root_cause_refs=[root['root_cause_ref']],patterns=[dict(
                name='Synthetic saved pattern',finding=text,evidence_refs=refs,counterevidence_refs=[],
                uncertainty='Synthetic protocol only; no Trace-wide inference.')])],
        other_issues='',limitations='Synthetic protocol check only.')
    review=final_review or messages[-1]['role']=='user' and '最后进行一次事实复核' in messages[-1]['content']
    return dict(role='assistant',content=json.dumps(answer)), 'review' if review else 'answer'


@contextmanager
def version_provider(raw):
    """Real HTTP catalog/download transport, bound only to loopback."""
    calls=[];schema='perfsage-version-source/1'
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            message=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            if self.path=='/chat/completions':
                try:
                    assert message.get('model')=='synthetic-summary', 'expected synthetic-summary model'
                    assert type(message.get('stream',False)) is bool, 'stream must be boolean'
                    if not message.get('stream',False):
                        reply,phase=synthetic_summary_message(message)
                        calls.append(dict(action='focus_model' if phase.startswith('focus-') else 'summary_model',protocol='agent',phase=phase,
                            operation_reads=[json.loads(call['function']['arguments'])['operation_id']
                                for call in reply.get('tool_calls',[]) if call['function']['name']=='read_operation_summary']))
                        data=json.dumps(dict(id='probe-summary',object='chat.completion',created=0,
                            model=message['model'],choices=[dict(index=0,message=reply,
                                finish_reason='tool_calls' if reply.get('tool_calls') else 'stop')],
                            usage=dict(prompt_tokens=0,completion_tokens=0,total_tokens=0))).encode()
                        self.send_response(200);self.send_header('Content-Type','application/json')
                        self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
                        return
                except (AssertionError,ValueError,KeyError,TypeError,StopIteration) as error:
                    data=json.dumps(dict(error=dict(step='synthetic_summary_request',
                        type=type(error).__name__,message=str(error)),model=message.get('model'),
                        stream=message.get('stream',False))).encode()
                    self.send_response(400);self.send_header('Content-Type','application/json')
                    self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
                    return
                facts=json.loads(message['messages'][-1]['content'])
                assert isinstance(facts['header'],dict) and facts['records']
                calls.append(dict(action='summary_model',protocol='stream',records=len(facts['records'])))
                answer=dict(summary='SYNTHETIC_DIRECT_SUMMARY saved evidence comparison.',
                    highlights=['SYNTHETIC_DIRECT_SUMMARY'],issues=[],other_issues='',limitations='')
                if facts['header'].get('operation'):
                    # Operation summaries replace model summary/highlights with
                    # saved statistics. Verify model prose through a real issue,
                    # bound to the supplied target frame and root cause instead.
                    frame=next(row for row in facts['records'] if row.get('side')=='target'
                               and row.get('conclusions') and row.get('observation_id'))
                    root=frame['conclusions'][0]
                    answer['issues']=[dict(priority='P1',title='Synthetic saved issue',
                        detail='SYNTHETIC_DIRECT_SUMMARY saved evidence comparison.',
                        recommendation='Synthetic protocol check only; no optimization claim.',
                        evidence_refs=[frame['observation_id']],root_cause_refs=[root['root_cause_ref']])]
                chunk=dict(choices=[dict(delta=dict(content=json.dumps(answer)),finish_reason='stop')])
                data=('data: '+json.dumps(chunk)+'\n\ndata: [DONE]\n\n').encode()
                self.send_response(200);self.send_header('Content-Type','text/event-stream')
                self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
                return
            action=message['action'];calls.append(message)
            payload=baseline_trace(raw) if message.get('version_id')=='baseline' else raw
            receipt=None
            if action in ('products','versions'):
                items=([dict(id='p',name='Probe',revision='1')] if action=='products' else
                       [dict(id=side,name=side,revision='1') for side in ('target','baseline')])
                value=dict(schema=schema,action=action,status='found',snapshot_id=action,items=items,next_cursor=None)
                if action=='versions':value['product_id']=message['product_id']
            elif action=='lookup':
                value=dict(schema=schema,status='found',snapshot_id='files-'+message['version_id'],
                    version_id=message['version_id'],next_cursor=None,items=[dict(id=case,name=case+'.ftrace',
                    trace_path='capture/'+case+'_01/hitrace/sample.ftrace',revision='1',kind='trace',
                    size=len(payload),sha256=hashlib.sha256(payload).hexdigest()) for case in ('music','scroll')])
            elif action=='download':
                receipt=dict(schema=schema,candidate_id=message['candidate_id'],revision=message['revision'],
                    offset=0,size=len(payload),sha256=hashlib.sha256(payload).hexdigest())
            else:
                self.send_error(400);return
            data=payload if receipt else json.dumps(value).encode()
            self.send_response(200)
            if receipt:self.send_header('X-Codrax-Receipt',base64.b64encode(json.dumps(receipt).encode()).decode())
            self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    url='http://127.0.0.1:'+str(server.server_port)
    try:
        # This provider is synthetic and loopback-only. A deployment shell's
        # corporate proxy must not redirect its acceptance traffic off-host.
        with patch.dict(os.environ,{'NO_PROXY':'127.0.0.1,localhost','no_proxy':'127.0.0.1,localhost'}):
            yield dict(id='acceptance',revision='1',metadata_url=url+'/catalog',download_url=url+'/download',
                       timeout_seconds=10,download_seconds=10),calls
    finally:
        server.shutdown();server.server_close();thread.join()


class ServiceProbe:
    def __init__(self,app,client,config,agent_calls=None,*,summary_model=None,summary_calls=None):
        self.app,self.client,self.store=app,client,app.state.store
        self.agent_calls=agent_calls
        self.summary_model=summary_model;self.summary_calls=summary_calls if summary_calls is not None else []
        actor=app.state.auth.create_user('acceptance','acceptance-password-1234')
        self.actor=actor['id']
        self.project=app.state.auth.create_project(actor,'acceptance',self.actor)['id']
        response=client.post('/api/workbench/v1/login',json=dict(username='acceptance',password='acceptance-password-1234'),
                             headers={'Origin':'http://testserver'})
        assert response.status_code==200,response.text
        self.headers={'Origin':'http://testserver','X-CSRF-Token':response.json()['csrf']}
        self.base='/api/workbench/v1/projects/'+self.project
        with self.store.db(write=True) as db:
            db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('probe','acceptance',json.dumps(config)))
            marker=deepcopy(config)
            marker['jank_detection'].update(mode='trace_marker',marker=dict(name='measure',match='exact',rule='duration',threshold_ms=33.3))
            db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('marker','acceptance marker',json.dumps(marker)))

    def post(self,path,value,status=202):
        response=self.client.post(self.base+path,json=value,headers=self.headers)
        if response.status_code!=status:raise ValueError('POST '+path+': '+str(response.status_code)+' '+response.text)
        return response.json()

    def execute(self,identity,*,expected_gaps=()):
        from perfsage.workbench import worker
        with self.store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='running',attempt=1 WHERE id=? AND status='queued'",(identity,))
            db.execute('INSERT INTO attempts(id,job_id,number,status,started) VALUES(?,?,?,?,?)',
                       ('attempt-'+identity,identity,1,'running',time.time()))
        diagnostic=StringIO()
        try:
            options={'summary_model':self.summary_model} if getattr(self,'summary_model',None) is not None else {}
            with redirect_stderr(diagnostic):worker.execute_job(self.store,identity,1,**options)
        finally:
            detail=diagnostic.getvalue()
            if detail:sys.stderr.write(detail)
        with self.store.db() as db:saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone())
        if saved['status']=='partial' and expected_gaps:
            # The engine must finish. Only the named synthetic evidence gaps may remain open.
            from perfsage.vnext import tasks
            from perfsage.vnext.result_store import read_result
            projection=json.loads(saved['projection'])
            result=tasks.task_status(worker.execution_workspace(self.store,saved),saved['engine_run_id'])
            assert not saved['error_code'] and not projection['input_error_count'] and result['status']=='completed',identity
            analysis=read_result(Path(result['artifacts']['analysis.json']),('overview','goal_outcome'))
            focus=analysis['overview']['main_agent']
            assert focus['status']=='planned' and focus['final'] and focus['completion']=='open',focus
            assert analysis['goal_outcome']==projection['goal_outcome']
            gaps=sorted(item['goal'] for item in focus['review']['open_goals'])
            assert gaps==sorted(expected_gaps),dict(job=identity,gaps=gaps,expected=expected_gaps)
            print('Acceptance evidence: '+identity+' open_goals='+','.join(gaps),flush=True)
        elif saved['status']!='completed':
            raise ValueError('job '+identity+' status='+saved['status']+' error='+str(saved['error_code'])+
                             ' worker_error='+detail[-6000:]+' projection='+str(saved['projection']))
        return saved

    def upload(self,name,raw):
        response=self.client.post(self.base+'/uploads',params={'name':name},content=raw,headers=self.headers)
        assert response.status_code==202,response.text
        data=response.json()
        self.execute(data['job']['id'])
        return data

    def upload_case(self,name,raw):
        """Preserve real directory identity through the public ZIP intake path."""
        archive=BytesIO()
        with ZipFile(archive,'w') as bundle:
            bundle.writestr('acceptance_001/hitrace/'+name,raw)
        return self.upload(name+'.zip',archive.getvalue())

    def analyze(self,name,datasets,kind='trace',**options):
        from perfsage.analysis_execution_policy import deterministic_configuration
        from perfsage.workbench import worker
        from perfsage.vnext import tasks
        request=dict(request_key=name,dataset_ids=[data['id'] for data in datasets],profile_id='probe',kind=kind)
        request.update(options)
        before=len(read_agent_calls(self.agent_calls))
        model_before=len(self.summary_calls)
        ack=self.post('/jobs',request)
        from perfsage import native_unit
        observed=[];native_formats=set()
        window_ms=deterministic_configuration({})['frame_fact_window_ms']
        def observe(execute):
            def call(request,*args,**kwargs):
                if (request.get('kind')=='trace' and not request.get('planning_mode') and
                    (request['manifest']['config'].get('jank_detection') or {}).get('mode') in
                        ('frame_duration','jank_event_sync')):
                    assert request.get('frame_fact_window_ms')==window_ms, (
                        'native request frame window mismatch: expected='+str(window_ms)+
                        'ms actual='+str(request.get('frame_fact_window_ms'))+'ms unit='+str(request.get('unit_identity')))
                    observed.append(request['unit_identity'])
                    native_formats.update(asset['format'] for asset in request['input_assets'])
                return execute(request,*args,**kwargs)
            return call
        # Observe the real boundary; never replace native computation/results.
        with patch.object(native_unit,'execute',observe(native_unit.execute)),\
             patch.object(native_unit,'execute_owned',observe(native_unit.execute_owned)):
            # Equal counts still enter operation review. The fixtures lack aligned
            # stages, verified mechanisms and system resource samples.
            paired=('coverage','mechanism_unresolved','system_resources')
            gaps={'comparison':paired,'sys-comparison':paired,'version-pair':paired*2}
            # Protocol-only replies leave both selected frames without a verified
            # mechanism or bottleneck. Neither case has system resource samples.
            gaps['version-single']=['bottleneck','mechanism_unresolved','system_resources']*2
            saved=self.execute(ack['id'],expected_gaps=gaps.get(name,()))
        if kind=='trace' and options.get('mode','frame_duration') in ('frame_duration','jank_event_sync'):
            assert observed, 'acceptance did not execute a native frame-window unit'
            print('Acceptance facts: '+name+' native_window_margin_ms='+str(window_ms)+' units='+str(len(set(observed))),flush=True)
        with self.store.db() as db:
            job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(ack['id'],)).fetchone())
            artifact=dict(db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='report.html'",(ack['id'],)).fetchone())
        response=self.client.get('/api/workbench/v1/artifacts/'+artifact['id']+'/online')
        assert response.status_code==200,dict(step='online_report',scenario=name,status=response.status_code)
        html=response.content
        assert b'<html' in html.lower(),dict(step='online_report_html',scenario=name)
        agent_entries=read_agent_calls(self.agent_calls)[before:]
        agent_modes=[row['mode'] for row in agent_entries]
        model_entries=[row for row in self.summary_calls[model_before:] if row.get('action')=='summary_model']
        model_calls=len(model_entries)
        phases=[row.get('phase') for row in model_entries]
        if 'version-audit' in phases:
            expected=['application-plan','application-verify','application-write','application-audit']
            assert phases[-5:]==['version-audit',*expected],phases
            assert [p for p in phases if str(p).startswith('application-')]==expected,phases
            assert b'SYNTHETIC_APPLICATION_SUMMARY' in html and 0<html.find(b'id="applicationComparisonPanel"')<html.find(b'id="operationComparisonPanel"'),name
        prose_calls=any(phase not in ('followup','compose','operation-first','operation-revised') for phase in phases)
        if 'single-write' in phases:assert b'SYNTHETIC_OPERATION_SUMMARY' in html, name
        if prose_calls:assert b'SYNTHETIC_DIRECT_SUMMARY' in html, dict(
            step='summary_model_report_publication',scenario=name,job_id=ack['id'],
            model_calls=model_calls,report=artifact['path'])
        if 'operation-first' in phases:
            final_phase='REVISED' if 'operation-revised' in phases else 'FIRST'
            assert ('SYNTHETIC_OPERATION_SUMMARY_'+final_phase).encode() in html, dict(
                step='operation_summary_report_publication',scenario=name,job_id=ack['id'],phases=phases)
        for mode in ('startup','summary','operation'):
            if mode in agent_modes:assert ('SYNTHETIC_AGENT_'+mode.upper()).encode() in html
        result=tasks.task_status(worker.execution_workspace(self.store,job),saved['engine_run_id'])
        payload=Path(result['artifacts']['analysis.json' if kind=='trace' else 'result.json'])
        from perfsage.vnext.result_store import read_result
        return read_result(payload),dict(job_id=ack['id'],run_id=saved['engine_run_id'],job_status=saved['status'],
            focus_phases=[row['phase'] for row in self.summary_calls[model_before:] if row['action']=='focus_model'],
            agent_modes=agent_modes,summary_model_calls=model_calls,
            agent_request_kinds=[row.get('request_kind') for row in agent_entries],
            summary_phases=phases,
            summary_investigations=sum(row.get('phase')=='review' for row in model_entries),
            summary_tool_calls=sum(row.get('phase') in ('query','read') for row in model_entries),
            summary_operation_ids=list(dict.fromkeys(operation for row in model_entries for operation in row.get('operation_reads',[]))),
            native_window_units=len(set(observed)),frame_fact_window_ms=window_ms if observed else None,
            native_formats=sorted(native_formats),
            report=artifact['path'],result=str(payload))

    def version(self,name,side):
        products=self.post('/version/products',{},200)
        versions=self.post('/version/versions',dict(parent_query_id=products['query_id'],selected_id='p'),200)
        files=self.post('/version/files',dict(parent_query_id=versions['query_id'],selected_id=side),200)
        group=dict(selection_id=name,side=side,product_id='p',version_id=side,query_id=files['query_id'])
        return self.post('/version-import',dict(request_key=name,groups=[group]))


def probe_service_scenarios(scratch,config,raw,run,agent_calls=None):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    with version_provider(raw) as (provider,calls):
        model=dict(enabled=True,endpoints=[dict(id='console',url=provider['metadata_url'].rsplit('/',1)[0]+'/chat/completions',
            model='synthetic-summary',api_key='synthetic')])
        app=create_app(scratch,hosts=('testserver',),origins=('http://testserver',),version_source=provider,assistant_model=model)
        with TestClient(app) as client:
            service=ServiceProbe(app,client,config,agent_calls,summary_model=model,summary_calls=calls)
            response=client.get('/api/workbench/v1/capabilities')
            response.raise_for_status()
            versions=response.json()['versions']
            inputs={}
            def trace_case(name,count,paired=False):
                if not inputs:
                    for key in ('target','second','baseline'):
                        inputs[key]=service.upload(key+'.ftrace',baseline_trace(raw) if key=='baseline' else raw)
                selected=[inputs['target']]+([inputs['baseline' if paired else 'second']] if count==2 else [])
                if paired:
                    selected=[service.upload_case('target.ftrace',raw),
                              service.upload_case('baseline.ftrace',baseline_trace(raw))]
                roles={data['id']:('baseline' if paired and index else 'target') for index,data in enumerate(selected)}
                analysis,evidence=service.analyze(name,selected,dataset_roles=roles,
                    **({'test_case_names':['acceptance']} if paired else {}))
                verify_trace_result(analysis,1 if paired else count,1 if paired else 0)
                return dict(evidence,analyzed=count,sides=sorted(set(roles.values())))
            run('single_trace',lambda:trace_case('single',1))
            run('multiple_traces',lambda:trace_case('multiple',2))
            run('trace_comparison',lambda:trace_case('comparison',2,True))
            def marker_case():
                analysis,evidence=service.analyze('marker',[inputs['target']],profile_id='marker',mode='trace_marker')
                assert analysis['findings']
                markers=[row for row in analysis['findings'] if row['side']=='target']
                assert len(markers)==1 and markers[0]['frame_card']['target']['frame_duration_ms']==79.0
                return evidence
            run('marker_analysis',marker_case)
            def window_case(kind,automatic=False):
                data=service.upload(kind+('-auto' if automatic else '')+'.ftrace',
                                    startup_discovery_trace() if automatic else window_trace(kind))
                options={} if automatic else dict(windows=[dict(asset_id=data['asset_id'],application_name='com.example.app',
                    start_ms=1000,end_ms=1500 if kind=='startup' else 1185)])
                if kind=='startup':
                    options['analysis_intensity']='high'
                result,evidence=service.analyze(kind+('-auto' if automatic else ''),[data],kind,**options)
                if kind=='startup':
                    assert result['startups'],result
                    schema=result.get('schema_version')
                    root_executed=result.get('root_analysis_executed')
                    assert schema=='startup-agent-report/1' and root_executed is False, (
                        'high startup expected startup-agent-report/1 with root_analysis_executed=False, '
                        f'got schema_version={schema!r}, root_analysis_executed={root_executed!r}')
                    assert evidence['agent_modes']==['startup'],evidence['agent_modes']
                    if automatic:
                        assert result['startups'][0]['start_ns']==1970000000
                        assert result['startups'][0]['preanalysis']
                    else:
                        assert result['startups'][0]['end_ns']-result['startups'][0]['start_ns']==500000000
                else:
                    assert result['windows'] and result['windows'][0]['conclusion']
                    assert result['windows'][0]['frame_count']>0
                    summary=result['overview']['agent_version_summary']
                    assert summary['status']=='succeeded',summary
                    assert evidence['summary_model_calls']==1 and summary['transport']=='direct_llm'
                    assert not evidence['agent_modes']
                return evidence
            run('fence_window',lambda:window_case('fence-gap'))
            run('startup_window',lambda:window_case('startup'))
            run('startup_discovery',lambda:window_case('startup',True))
            def version_case(paired):
                name='version-pair' if paired else 'version-single'
                before=sum(row['action']=='download' for row in calls)
                target=service.version(name+'-target','target');selected=[target]
                if paired:selected.append(service.version(name+'-baseline','baseline'))
                roles={data['id']:('target' if index==0 else 'baseline') for index,data in enumerate(selected)}
                analysis,evidence=service.analyze(name,selected,dataset_roles=roles,
                    test_case_names=['music','scroll'])
                count=4 if paired else 2
                verify_trace_result(analysis,2,2 if paired else 0)
                # Exercise the Web reader against both published operation
                # summaries. The paired report must expose the revised text.
                from perfsage.workbench.report_findings import compact_overview,project
                from perfsage.vnext.result_store import ResultReader
                reader=ResultReader(Path(evidence['result']))
                excerpts=project(reader,compact_overview(reader,lambda:None))
                marker='SYNTHETIC_OPERATION_SUMMARY_REVISED' if paired else 'SYNTHETIC_OPERATION_SUMMARY'
                operations={index for section,index,_,text in excerpts if section=='operation' and marker in text}
                if operations!={1,2}:
                    raise ValueError(f'{name} report query missing operation summaries: found={sorted(operations)}')
                summary=analysis['overview']['agent_version_summary']
                assert summary['status']=='succeeded',summary
                operation_rows=analysis['overview'].get('operation_comparison',{}).get('rows',[])
                app,=analysis['overview']['application_comparison']['rows']
                assert app['target_count']==len(app['operations'])==2 and app['coverage_complete'],app
                assert app['application_summary']['status']=='succeeded',app
                review=app['application_summary']['review']
                assert [t['stage'] for t in review['turns']]==['plan','verify','write','audit']
                assert review['audits']==[dict(G1=dict(verdict='accept',reason='原操作测量支持'))]
                assert {s['operation'] for s in app['application_summary']['issues'][0]['sources']}=={0,1}
                if not paired:
                    from perfsage.vnext.single_version_summary import SCHEMA as SINGLE_VERSION_SCHEMA
                    assert summary['schema']==SINGLE_VERSION_SCHEMA
                    assert summary['editor_receipt']['status']=='langchain_verified'
                    assert len(operation_rows)==2,operation_rows
                    for row in operation_rows:
                        operation_summary=row['operation_evidence']['operation_summary']
                        attempt=operation_summary['last_attempt']
                        assert attempt['status']=='succeeded' and attempt['phase']=='revised',attempt
                        assert row['target_count']==1 and operation_summary['phase']=='revised',operation_summary
                        assert attempt['investigation']['without_structured_evidence']==1,attempt
                    assert evidence['focus_phases']==['focus-plan','focus-review'],evidence
                    verify_single_summary_phases(evidence,len(operation_rows))
                    assert evidence['summary_tool_calls']==0,evidence
                    groups=analysis['overview']['trace_frame_analysis']['groups']
                    for group in groups:
                        review=group['agent_analysis']['frame_decisions']
                        assert review['review']=='reviewed' and len(review['selected'])==1,review['review']
                    frames=[frame for group in groups for frame in group['agent_analysis']['frame_comparisons']]
                    assert len(frames)==count,evidence
                    for frame in frames:
                        assert frame['status']=='succeeded',dict(evidence,error=frame.get('error'),attempts=frame.get('attempts'))
                    assert evidence['agent_modes']==['frame_standard']*count,evidence
                    assert evidence['agent_request_kinds']==['single_trace_interval_analysis']*count,evidence
                    assert sum(row['action']=='download' for row in calls)-before>=count
                    return dict(evidence,analyzed=count,cases=['music','scroll'],sides=['target'])
                operations=[row['agent_analysis'] for row in operation_rows if row.get('agent_analysis')]
                frames=[frame for operation in operations for frame in operation.get('frame_comparisons',[])]
                assert all(frame['status']=='succeeded' for frame in frames),frames
                assert evidence['summary_tool_calls']==0,evidence  # Native matching bypasses model fact review.
                counts=analysis['overview']['version_comparison']
                assert (counts['target_frame_count'],counts['baseline_frame_count'],counts['frame_count_delta'])==(2,2,0)
                assert len(operations)==len(operation_rows)==len(frames)==2
                assert all(row['frame_count_delta']==0 for row in operation_rows)
                assert analysis['overview']['operation_summary_completed_stages']==[1,2,6]
                assert summary['transport']=='langgraph-version-review/1',summary
                assert summary['generation_mode']=='langchain_verified_operations',summary
                assert summary['input_coverage']=='saved_operation_findings',summary
                assert summary['investigated_operation_count']==summary['operation_count']==2
                assert evidence['summary_phases'][-7:]==['version-plan','version-write','version-audit',
                    'application-plan','application-verify','application-write','application-audit'],evidence
                intervals={frame.get('investigation_id') or frame['comparison_id']:frame for frame in frames}
                assert evidence['agent_modes']==['frame_standard']*len(intervals),evidence
                assert evidence['agent_request_kinds']==['single_trace_interval_analysis']*len(intervals),evidence
                assert not any(str(phase).startswith('matching-') for phase in evidence['summary_phases'])
                assert evidence['summary_phases'].count('operation-revised')==len(operations),evidence
                targets=[row for row in analysis['findings'] if row['side']=='target']
                assert {row['frame_card']['test_scene_name'] for row in targets}=={'music','scroll'}
                # Each operation reads both sides for point pairing and again for
                # investigation. The supply query reuses the investigation lease.
                startup_downloads=sum(len({item['source_id'] for item in row['operation_evidence'].get(
                    'startup_frame_evidence',())}) for row in operation_rows)
                summary_downloads=startup_downloads+2*count
                downloads=sum(row['action']=='download' for row in calls)-before
                assert downloads==count+summary_downloads,dict(downloads=downloads,
                    native_downloads=count,startup_downloads=startup_downloads,summary_downloads=summary_downloads)
                return dict(evidence,analyzed=count,summary_source_downloads=summary_downloads,
                    cases=['music','scroll'],sides=sorted(set(roles.values())))
            run('version_target',lambda:version_case(False))
            run('version_comparison',lambda:version_case(True))
            def sys_case():
                fixture=json.loads(Path(__file__).with_name('acceptance-sys.json').read_text('utf8'))
                assert fixture['schema']=='codrax-synthetic-sys-acceptance/1'
                selected=[];roles={}
                for side in ('target','baseline'):
                    item=fixture['traces'][side];payload=base64.b64decode(item['base64'],validate=True)
                    assert hashlib.sha256(payload).hexdigest()==item['sha256']
                    data=service.upload_case('acceptance-'+side+'.sys',payload);selected.append(data);roles[data['id']]=side
                analysis,evidence=service.analyze('sys-comparison',selected,dataset_roles=roles,
                    test_case_names=['acceptance'])
                assert evidence['native_formats']==['openharmony_sys']
                verify_trace_result(analysis,1,1)
                assert evidence['native_window_units']>0
                return dict(evidence,analyzed=2,sides=['baseline','target'])
            run('sys_trace_comparison',sys_case)
            def intensity_case(level):
                data=service.upload('agent-'+level+'.ftrace',raw.replace(b'sched_switch:',b'unused_event:'))
                result,evidence=service.analyze('agent-'+level,[data],analysis_intensity=level)
                assert result['findings']
                agent=result['findings'][0]['frame_card']['target'].get('agent_investigation')
                assert agent is None, 'native preanalysis must not dispatch the frame Agent'
                if level in ('low','medium'):
                    assert not evidence['agent_modes'] and evidence['summary_model_calls']==0
                    assert 'agent_version_summary' not in result['overview']
                    assert 'trace_frame_analysis' not in result['overview']
                else:
                    assert evidence['agent_modes']==['frame_standard'],evidence
                    assert evidence['summary_model_calls']==0,evidence
                    assert 'agent_version_summary' not in result['overview'],result['overview']
                    stage=result['overview']['trace_frame_analysis']
                    assert stage['status']=='succeeded' and stage['finished']==stage['total']==1,stage
                    frames=[frame for row in stage['groups'] for frame in row['agent_analysis']['frame_comparisons']]
                    assert len(frames)==1 and frames[0]['status']=='succeeded',frames
                    assert frames[0]['investigation_json']['reason_code']=='synthetic_protocol_only',frames
                return dict(evidence,analysis_intensity=level)
            for level in ('low','medium','high'):
                run('agent_'+level,lambda level=level:intensity_case(level))
            return {key:versions[key] for key in ('workbench','workbench_revision','workbench_dirty','workbench_date_source')}
