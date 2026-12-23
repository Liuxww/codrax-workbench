"""Business scope scheduling only; no Trace parsing or root decisions."""
from functools import cache
from .local_tools import _directory, _source_matches
from pathlib import Path
from .case_identity import from_source
from .importer import partition_parse_sources


def batch_metrics(records, sources, *, index=None):
    """Location aliases cannot bypass an explicitly supplied case/execution."""
    from .metric_locations import MetricLocationIndex
    if index is None:index=MetricLocationIndex(records)
    selected=set()
    for source in sources:
        identity=from_source(source)
        for record in index.records_for(source):
            scope=record.get('scope') or {}
            case=scope.get('test_case_name') or scope.get('test_case') or scope.get('test_scene_name')
            execution=(scope.get('test_case_execution_id') or scope.get('execution_id') or
                       scope.get('execution') or scope.get('test_scene_trial_id'))
            if identity and ((case is not None and str(case)!=identity['test_case_name']) or
                             (execution is not None and str(execution)!=identity['test_case_execution_id'])):
                continue
            selected.add(id(record))
    return index.selected_records(selected)


def source_batches(sources, scopes, trace_conversion=None):
    """Keep target/reference cases together; shared sources stay in one batch.

    A directory-only catalog cannot establish per-file ownership when several
    cases use it. Such cases form a connected batch instead of guessing from
    filenames, interpreting unaligned clocks, or reparsing the same source.
    """
    sources,_=partition_parse_sources([dict(row,status=row.get('status','observed'))
                                      for row in sources],trace_conversion)
    exact=[from_source(source) for source in sources]
    protected={(identity['test_case_name'],identity['test_case_execution_id'])
               for identity in exact if identity}
    by_directory={};by_source={};other=[]
    resolve=cache(_directory)
    for row in scopes:
        if not row.get('test_case_name') or row.get('_unresolved_source'):continue
        identity=(str(row['test_case_name']),str(row.get('test_case_execution_id') or row.get('execution_id') or ''))
        if row.get('source_id'):
            by_source.setdefault(row['source_id'],set()).add(identity)
        elif row.get('data_directory'):
            key=(row.get('side'),str(resolve(row['data_directory'])))
            by_directory.setdefault(key,set()).add(identity)
        else:other.append(row)
    memberships=[]
    for source,directory_identity in zip(sources,exact):
        if directory_identity:
            memberships.append({(directory_identity['test_case_name'],directory_identity['test_case_execution_id'])})
            continue
        if source.get('business_identity_required'):
            memberships.append(set())
            continue
        root=str(resolve(source.get('data_directory') or Path(source['path']).parent))
        names=set(by_directory.get((source.get('side'),root),()))
        names.update(by_source.get(source['source_id'],()))
        names.update((str(row['test_case_name']),str(row.get('test_case_execution_id') or row.get('execution_id') or ''))
                     for row in other if _source_matches(row,source))
        # A broad catalog row is not evidence that precise case directories
        # share a Trace. Keep ambiguous sources from bridging exact batches.
        if len(names)>1:names.difference_update(protected)
        memberships.append(names)
    groups=[]
    for source,names in zip(sources,memberships):
        if not names:continue
        touching=[group for group in groups if group['cases'] & names]
        merged=dict(cases=set(names),sources=[source])
        for group in touching:
            merged['cases'].update(group['cases']);merged['sources'].extend(group['sources'])
            groups.remove(group)
        groups.append(merged)
    order={row['source_id']:index for index,row in enumerate(sources)}
    groups.sort(key=lambda group:min(order[row['source_id']] for row in group['sources']))
    unknown=[row for row,names in zip(sources,memberships) if not names]
    if unknown:groups.append(dict(cases=set(),sources=unknown))
    return [dict(cases=sorted({name for name,execution in group['cases']}),
                 case_identities=[dict(test_case_name=name,test_case_execution_id=execution)
                                  for name,execution in sorted(group['cases'])],sources=sorted(group['sources'],
                 key=lambda row:order[row['source_id']]),
                 ownership='case' if len(group['cases'])==1 else
                           'shared_cases' if group['cases'] else 'unassigned') for group in groups]
