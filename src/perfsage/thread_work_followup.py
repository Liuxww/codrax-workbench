"""Bounded concrete work inspection via the existing thread interval provider.

These functions are measured within the dependency interval, not inferred causes.
No synthetic timeline, recursive agent exploration or new source interface.
"""
import logging
from .analysis_state import fingerprint

LOGGER=logging.getLogger('perfsage.pipeline')

def inspect_thread_work(findings, reader, data):
    memo={}
    for finding in findings:
        records=[]
        for member in finding.get('evidence',[]):
            explanation=member.get('wait_explanation') or {}
            code=explanation.get('code')
            if code not in {'dependency_running_load','sleep_blocked_by_running'}:
                continue
            profiles=([explanation['upstream']] if code=='sleep_blocked_by_running' else
                      (member.get('wait_change',{}).get('target') or {}).get('node_profiles',[]))
            frame=data.get('target_by_key',{}).get(member['frame_key'],{})
            for node in profiles:
                if any(node.get(f) is None for f in ('thread_id','start_time_us','end_time_us')) or not frame.get('trace_path_id'):
                    continue
                request=dict(side='target',trace_id=frame['trace_path_id'],thread_id=node['thread_id'],
                             start_time_us=node['start_time_us'],end_time_us=node['end_time_us'])
                key=fingerprint(['thread_work_v1',getattr(reader,'fact_version',None),request])
                if key not in memo:
                    state=getattr(reader,'state',None)
                    cached=state.get(key) if state is not None else None
                    if cached is not None:
                        memo[key]=cached
                    else:
                        LOGGER.info('stage=thread_work_followup status=started frame=%s request=%s',member['frame_key'],request)
                        try:
                            payload=reader.trace_provider.extract_thread(**request)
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
                            LOGGER.exception('stage=thread_work_followup status=failed frame=%s request=%s',member['frame_key'],request)
                            memo[key]=dict(status='failed',functions=[])
                    LOGGER.info('stage=thread_work_followup status=%s frame=%s',memo[key]['status'],member['frame_key'])
                records.append(dict(frame_key=member['frame_key'],thread_name=node['thread_name'],request=request,**memo[key]))
        if records:
            finding['thread_work_evidence']=records
            by_thread={}
            for item in records:
                for function in item['functions']:
                    by_thread.setdefault(item['thread_name'],set()).add(function['function_name'])
            if by_thread:
                finding['action']=' '.join('检查%s在阻塞区间执行的%s，核对新增处理量与重复计算；确认不影响同步返回结果的工作后移出该路径。' %
                    (name,'、'.join(sorted(functions)[:3])) for name,functions in sorted(by_thread.items()))
    return findings
