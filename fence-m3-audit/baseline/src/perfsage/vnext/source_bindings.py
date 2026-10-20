"""Validated registration identity, separate from node-local acquisition paths."""
import re


def validate_bindings(bindings,paths):
    if not isinstance(bindings,dict) or set(bindings)!=set(paths):
        raise ValueError('source bindings must cover exactly the registered inputs')
    identities=set()
    for row in bindings.values():
        if not isinstance(row,dict) or set(row)!={'source_id','sha256','side'}:
            raise ValueError('invalid registered source binding')
        if (not isinstance(row['source_id'],str) or not re.fullmatch(r'source-[a-zA-Z0-9_-]{1,128}',row['source_id'])
                or not isinstance(row['sha256'],str) or not re.fullmatch(r'[0-9a-f]{64}',row['sha256'])
                or row['side'] not in ('target','baseline')):
            raise ValueError('invalid registered observation identity')
        if row['source_id'] in identities:raise ValueError('duplicate registered observation identity')
        identities.add(row['source_id'])
    return bindings


def apply_bindings(sources,bindings):
    validate_bindings(bindings,[source['path'] for source in sources])
    for source in sources:
        row=bindings[source['path']]
        if source.get('sha256')!=row['sha256'] or source.get('side')!=row['side']:
            raise ValueError('registered source content or role changed')
    # No partial identity update when any observation fails validation.
    for source in sources:source['source_id']=bindings[source['path']]['source_id']
