"""Bounded name-independent retrieval from observed dependency edges.

Wakeup-source edges are not synchronous IPC proof. Similarity only schedules
revalidation; it cannot merge issues, count causal influence or promise benefit.
"""
from collections import defaultdict,deque
from .contracts import stable_id
from .cohort_identity import cohort_scope

VERSION='behavior-pattern/1'
STATES=('running','runnable','sleep','d','io','unknown')


def extract(finding,max_nodes=32,max_depth=4):
    if not 1<=max_nodes<=256 or not 1<=max_depth<=8:raise ValueError('invalid behavior graph budget')
    result=finding.get('result') or {};main=finding.get('thread_id')
    segments=(result.get('sleep_investigation') or {}).get('segments') or []
    graphs=[segment.get('wakeup_source_graph') or {} for segment in segments]
    if not graphs:graphs=[result.get('wakeup_source_graph') or {}]
    output=[]
    for graph in graphs[:16]:
        nodes={};edges=[];remaining=max_nodes
        for node in graph.get('nodes') or []:
            if remaining==0:break
            if node.get('thread_id') is None:continue
            remaining-=1
            nodes.setdefault(node['thread_id'],[]).append(node)
        for edge in graph.get('edges') or []:
            if len(edges)>=max_nodes*2:break
            if (edge.get('relation')!='observed_wakeup_source' or edge.get('depth',max_depth+1)>max_depth or
                    edge.get('wakee_tid') not in nodes or edge.get('waker_tid') not in nodes):continue
            if not edge.get('source_lines') or edge.get('end_ns',0)<=edge.get('start_ns',0):continue
            edges.append(edge)
        if not edges or main not in nodes:continue
        following=defaultdict(list)
        for edge in edges:following[edge['wakee_tid']].append(edge)
        signatures=set();paths=[];queue=[(main,[],frozenset({main}))]
        while queue and len(paths)<max_nodes:
            tid,path,seen=queue.pop(0)
            if len(path)>=max_depth or not following[tid]:
                if not path:continue
                states={state:sum(int(n.get('states_ns',{}).get(state) or 0) for n in nodes[tid]) for state in STATES}
                dominant=max(STATES,key=lambda state:states[state]) if any(states.values()) else 'unknown'
                # Intermediate pure-sleep wrappers disappear only from the
                # retrieval key; all original nodes/edges stay in the receipt.
                steps=[]
                for edge in path:
                    step_tid=edge['waker_tid'];step_nodes=nodes[step_tid]
                    pure_sleep=all(int(n.get('states_ns',{}).get('sleep') or 0)>0 and
                        not any(int(n.get('states_ns',{}).get(state) or 0) for state in STATES if state!='sleep')
                        for n in step_nodes)
                    if step_tid==tid or not pure_sleep:steps.append((edge['relation'],edge.get('wait_state') or 'unknown'))
                signature=('main_wait',tuple(steps),'waker_'+dominant)
                signatures.add(signature);paths.append(dict(thread_ids=[main]+[e['waker_tid'] for e in path],
                    signature=signature,state_durations_ns=states));continue
            for edge in following[tid]:
                waker=edge['waker_tid']
                if waker not in seen:queue.append((waker,path+[edge],seen|{waker}))
        if not signatures:continue
        complete=(not graph.get('truncated') and not graph.get('frontier') and
            len(graph.get('nodes') or [])<=max_nodes and
            len(edges)==len(graph.get('edges') or []) and
            all(e.get('depth',max_depth+1)<=max_depth for e in graph.get('edges') or []) and not queue)
        output.append(dict(version=VERSION,observation_id=finding.get('observation_id'),
            source_id=finding.get('source_id'),source_identity=finding.get('source_sha256'),
            scope=cohort_scope(finding),structure_key=stable_id('behavior',sorted(signatures)),
            paths=paths,nodes=[n for values in nodes.values() for n in values],edges=edges,
            coverage='complete_observed_graph' if complete else 'partial_observed_graph',
            relationship='observed_wakeup_source',judgment='retrieval_candidate',causal_claim=False))
    return output


def retrieve(findings,max_candidates=128):
    if isinstance(max_candidates,bool) or not isinstance(max_candidates,int) or max_candidates<0:
        raise ValueError('invalid behavior candidate budget')
    patterns=[];index=defaultdict(lambda:deque(maxlen=16));seen=defaultdict(set);candidates=[];omitted=0
    for finding in findings:
        for pattern in extract(finding):
            patterns.append(pattern)
            if pattern['coverage']!='complete_observed_graph':continue
            key=(pattern['scope'],pattern['structure_key'])
            observation=pattern['observation_id']
            if observation in seen[key]:continue
            omitted+=len(seen[key])-len(index[key])
            for previous in index[key]:
                if previous['observation_id']==pattern['observation_id']:continue
                if len(candidates)>=max_candidates:omitted+=1;continue
                candidates.append(dict(left=previous['observation_id'],right=pattern['observation_id'],
                    structure_key=pattern['structure_key'],judgment='requires_mechanism_revalidation',
                    confirmed_impact=None,problem_identity_relation='not_established'))
            index[key].append(pattern)
            seen[key].add(observation)
    return dict(version=VERSION,patterns=patterns,candidates=candidates,
        candidate_budget=max_candidates,omitted_candidates=omitted)
