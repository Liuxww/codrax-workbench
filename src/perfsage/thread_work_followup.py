"""Bounded concrete work inspection via the existing thread interval provider.

These functions are measured within the dependency interval, not inferred causes.
No synthetic timeline or recursive agent exploration. Legacy providers still work.
"""
import logging
from .analysis_state import fingerprint
from .analysis_fact_access import extract_thread_requests

LOGGER=logging.getLogger('perfsage.pipeline')

def inspect_thread_work(findings, reader, data):
    memo, requests, memberships = {}, {}, []
    # Gather the whole deterministic follow-up plan before issuing queries.
    # This allows same-Trace requests from different findings to share a parse.
    for finding in findings:
        members=[]
        candidates=list(finding.get('evidence',[]))+[r for r in finding.get('function_wait_evidence',[]) if r['side']=='target']
        for member in candidates:
            explanation=member.get('wait_explanation') or {}
            code=explanation.get('code')
            running_nodes=[entry['node'] for entry in explanation.get('state_analysis',[]) if entry['state']=='running']
            if code not in {'dependency_running_load','sleep_blocked_by_running'} and not running_nodes:
                continue
            profiles=running_nodes or ([explanation['upstream']] if code=='sleep_blocked_by_running' else
                      (member.get('wait_change',{}).get('target') or {}).get('node_profiles',[]))
            frame=data.get('target_by_key',{}).get(member['frame_key'],{})
            for node in profiles:
                if any(node.get(f) is None for f in ('thread_id','start_time_us','end_time_us')) or not frame.get('trace_path_id'):
                    continue
                request=dict(side='target',trace_id=frame['trace_path_id'],thread_id=node['thread_id'],
                             start_time_us=node['start_time_us'],end_time_us=node['end_time_us'])
                key=fingerprint(['thread_work_v1',getattr(reader,'fact_version',None),request])
                requests.setdefault(key,request)
                members.append((key,member['frame_key'],node['thread_name']))
        memberships.append(list(dict.fromkeys(members)))
    state=getattr(reader,'state',None)
    for key in requests:
        cached=state.get(key) if state is not None else None
        if cached is not None and cached.get('status') in {'available','empty'}:
            memo[key]=cached
    pending=[key for key in requests if key not in memo]
    if pending:
        LOGGER.info('stage=thread_work_followup status=started intervals=%d',len(pending))
        try:
            returned=extract_thread_requests(reader.trace_provider,[requests[key] for key in pending])
        except Exception as exc:
            returned=[dict(payload=None,error=exc) for _ in pending]
        for key,result in zip(pending,returned):
            request=requests[key]
            try:
                if result['error'] is not None:
                    raise result['error']
                payload=result['payload']
                rows=[]; stack=list(payload['function_trees'])
                while stack:
                    n=stack.pop(); children=n.get('children',[]); stack.extend(children)
                    # Keep leaves, avoiding parent/child double attribution.
                    start=n['start_time_us']; end=start+n['duration_us']
                    if not children and start>=request['start_time_us'] and end<=request['end_time_us']:
                        rows.append(dict(function_name=n['function_name'],duration_ms=n['duration_us']/1000,
                            running_time_ms=n.get('running_time_ms')))
                rows.sort(key=lambda n:-(n['running_time_ms'] if n['running_time_ms'] is not None else n['duration_ms']))
                memo[key]=dict(status='available' if rows else 'empty',functions=rows[:3])
                if state is not None: state.put(key,memo[key])
            except NotImplementedError:
                memo[key]=dict(status='unsupported',functions=[])
            except Exception:
                LOGGER.exception('stage=thread_work_followup status=failed request=%s',request)
                memo[key]=dict(status='failed',functions=[])
        LOGGER.info('stage=thread_work_followup status=completed intervals=%d failed=%d',len(pending),
                    sum(memo[key]['status'] in {'failed','unsupported'} for key in pending))
    for finding,members in zip(findings,memberships):
        records=[dict(frame_key=frame,thread_name=name,request=requests[key],**memo[key])
                 for key,frame,name in members]
        if records:
            finding['thread_work_evidence']=records
            by_thread={}
            for item in records:
                for function in item['functions']:
                    if function.get('running_time_ms') is not None and function['running_time_ms']>0:
                        by_thread.setdefault(item['thread_name'],set()).add(function['function_name'])
            if by_thread:
                finding['action']=(finding.get('action') or '')+' '+' '.join('检查%s在阻塞区间执行的%s，核对处理量与重复计算；确认不影响同步返回结果的工作后移出该路径。' %
                    (name,'、'.join(sorted(functions)[:3])) for name,functions in sorted(by_thread.items()))
    return findings
