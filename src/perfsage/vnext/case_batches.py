"""Business scope scheduling only; no Trace parsing or root decisions."""
from .local_tools import _source_matches
from pathlib import Path
from .case_identity import from_trace_path


def source_batches(sources, scopes):
    """Keep target/reference cases together; shared sources stay in one batch.

    A directory-only catalog cannot establish per-file ownership when several
    cases use it. Such cases form a connected batch instead of guessing from
    filenames, interpreting unaligned clocks, or reparsing the same source.
    """
    by_directory={};by_source={};other=[]
    for row in scopes:
        if not row.get('test_case_name') or row.get('_unresolved_source'):continue
        identity=(str(row['test_case_name']),str(row.get('test_case_execution_id') or row.get('execution_id') or ''))
        if row.get('source_id'):
            by_source.setdefault(row['source_id'],set()).add(identity)
        elif row.get('data_directory'):
            key=(row.get('side'),str(Path(row['data_directory']).resolve()))
            by_directory.setdefault(key,set()).add(identity)
        else:other.append(row)
    memberships=[]
    for source in sources:
        directory_identity=from_trace_path(source['path'])
        if directory_identity:
            memberships.append({(directory_identity['test_case_name'],directory_identity['test_case_execution_id'])})
            continue
        root=str(Path(source.get('data_directory') or Path(source['path']).parent).resolve())
        names=set(by_directory.get((source.get('side'),root),()))
        names.update(by_source.get(source['source_id'],()))
        names.update((str(row['test_case_name']),str(row.get('test_case_execution_id') or row.get('execution_id') or ''))
                     for row in other if _source_matches(row,source))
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
