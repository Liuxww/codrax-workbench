"""Trace-owned application discovery and application-level resource lenses."""
from collections import Counter,defaultdict

from .anomaly import normalize_name
from .investigation import normalize_caller_symbol,normalize_thread_name
from ..trace_thread_names import recover_thread_names


def recover_frame_thread_names(raw, path):
    """Recover only abbreviated frame emitters from recorded scheduler comms."""
    from .jank_detection import frame_markers
    names=raw.setdefault('thread_names',{})
    missing={tid for tid,_ in frame_markers(raw)
             if str(names.get(str(tid),names.get(tid,'')) or '').strip() in ('','<...>')}
    if not missing:return
    for tid,name in recover_thread_names(path,missing,names).items():
        if name!='线程 %s'%tid:names[str(tid)]=name


LENS_UNITS={'compute_supply':'jank frame with extracted supply',
            'high_load_threads':'equivalent big-core ms','frame_func_info':'exclusive running ms',
            'blocking_threads':'blocking contribution ms','io_file':'filemap event count',
            'caller':'affected jank frames'}


def infer(observations):
    """Use the located frame thread name when no business application was supplied."""
    for row in observations:
        scope=row.setdefault('scope',{})
        for key in ('application','app','app_name'):
            if str(scope.get(key) or '').strip()=='<...>':scope.pop(key)
        if any(scope.get(key) not in (None,'') for key in ('application','app','app_name')):continue
        name=str((row.get('result') or {}).get('thread_name') or '').strip()
        if not name or name=='<...>':continue
        scope['application']=name;scope['application_identity_source']='trace_main_thread_name'
    return observations


def _app(row):
    scope=row.get('scope') or {}
    return next((str(scope[key]) for key in ('application','app','app_name')
                 if scope.get(key) not in (None,'')),None)


def _unwrap(hypothesis):
    if hypothesis.get('mechanism')=='sleep_dependency':
        return (hypothesis.get('sleep_detail') or {}).get('root_cause') or hypothesis
    return hypothesis


def _leaf_functions(result):
    rows=result.get('functions') or [];parents={row.get('parent_id') for row in rows if row.get('parent_id') is not None}
    output=defaultdict(float)
    for row in rows:
        if row.get('id') in parents:continue
        name=normalize_name(row.get('name') or '');running=float((row.get('states_ns') or {}).get('running') or 0)/1e6
        if name and running>0:output[name]+=running
    return output


def _facts(finding):
    result=finding.get('result') or {};values=defaultdict(lambda:defaultdict(float));available=set()
    functions=_leaf_functions(result)
    if functions:
        available.add('frame_func_info')
        for name,value in functions.items():values['frame_func_info'][name]+=value
    resource=result.get('resource_context') or {}
    threads=resource.get('top_running_threads') or []
    if threads:
        available.add('high_load_threads')
        for row in threads:
            name=normalize_thread_name(row.get('thread_name')) or '线程%s' % row.get('thread_id')
            value=row.get('equivalent_running_ns',row.get('running_ns',0))
            values['high_load_threads'][name]+=float(value or 0)/1e6
    for original in finding.get('hypotheses') or []:
        hypothesis=_unwrap(original);mechanism=hypothesis.get('mechanism')
        supply=hypothesis.get('supply_counterfactual') or {}
        if supply.get('supply_ratio') is not None:
            available.add('compute_supply');values['compute_supply']['mean_supply']+=float(supply['supply_ratio'])
        if mechanism=='io_blocking':
            detail=hypothesis.get('io_detail') or {};name=detail.get('file')
            if name:
                available.add('io_file');values['io_file'][name]+=float(detail.get('count') or 0)
                for item in detail.get('other_files') or []:
                    values['io_file'][item.get('file') or '未知文件']+=float(item.get('count') or 0)
        if mechanism=='lock_contention':
            caller=normalize_caller_symbol((hypothesis.get('wait_detail') or {}).get('caller'))
            if caller:available.add('caller');values['caller'][caller]+=1
        sleep=original.get('sleep_detail') or {}
        blocker=normalize_thread_name(sleep.get('blocker_thread_name'))
        if blocker:
            available.add('blocking_threads');values['blocking_threads'][blocker]+=float(
                sleep.get('contribution_ns') or 0)/1e6
    return values,available


def build_resource_lenses(findings,has_baseline=False):
    grouped=defaultdict(lambda:{'target':[],'baseline':[]})
    for row in findings:
        app=_app(row)
        if app and row.get('metric_kind')=='jank':grouped[app][row.get('side','target')].append(row)
    output=[]
    for app,sides in sorted(grouped.items()):
        aggregated={};coverage={}
        for side in ('target','baseline'):
            sums=defaultdict(lambda:defaultdict(float));available=Counter()
            for finding in sides[side]:
                values,present=_facts(finding)
                for lens in present:available[lens]+=1
                for lens,items in values.items():
                    for name,value in items.items():sums[lens][name]+=value
            aggregated[side]=sums;coverage[side]=available
        lenses=sorted(set(aggregated['target'])|set(aggregated['baseline']))
        for lens in lenses:
            target=aggregated['target'].get(lens,{})
            baseline=aggregated['baseline'].get(lens,{})
            if lens=='compute_supply':
                if coverage['target'][lens]:target={'mean_supply':target.get('mean_supply',0)/coverage['target'][lens]}
                if coverage['baseline'][lens]:baseline={'mean_supply':baseline.get('mean_supply',0)/coverage['baseline'][lens]}
            rows=[]
            for name in sorted(set(target)|set(baseline),key=lambda key:(-float(target.get(key,0)),key)):
                tv=round(float(target.get(name,0)),4);bv=(round(float(baseline.get(name,0)),4)
                    if coverage['baseline'][lens] else None)
                rows.append(dict(item=name,target_value=tv,baseline_value=bv,
                                 delta=(round(tv-bv,4) if bv is not None else None)))
            output.append(dict(schema_version='difference_lens_result/0.1',lens=lens,scope='application',
                scope_key=[app],statistical_unit=LENS_UNITS[lens],
                target_coverage={'available_count':coverage['target'][lens],'total_count':len(sides['target'])},
                baseline_coverage={'available_count':coverage['baseline'][lens],'total_count':len(sides['baseline'])},
                availability=('both' if coverage['target'][lens] and coverage['baseline'][lens] else
                              'target_only' if coverage['target'][lens] else 'baseline_only'),
                changes=[row for row in rows if row['delta'] not in (None,0)],affected_jank_count=len(sides['target']),
                counterexamples=[],conclusion='',recommendation_route='',comparison_rows=rows,
                comparison_total_count=len(rows)))
    return output
