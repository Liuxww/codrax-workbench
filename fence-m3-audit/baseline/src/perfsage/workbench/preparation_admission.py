"""Small resource identities for preparation; no filesystem discovery or tool calls."""
import os
from pathlib import Path


def resources(dataset_id, request, roots):
    keys={('dataset',dataset_id)}
    if not isinstance(request,dict):return frozenset(keys)
    sources=request.get('sources') or []
    if not isinstance(sources,list):return frozenset(keys)
    for source in sources:
        if not isinstance(source,dict) or not source.get('root_id'):continue
        root=roots.get(source['root_id'])
        if not root:continue  # Authorization and malformed inputs remain worker-owned.
        relative=source.get('relative_path','')
        if not isinstance(relative,str):continue
        path=Path(root)/relative
        # File selections share the directory used by the auxiliary adapters.
        from .input_inventory import input_kind
        if input_kind(path)=='trace':path=path.parent
        keys.add(('directory',os.path.normcase(os.path.abspath(path))))
    return frozenset(keys)
