"""Select disposable owned fact directories from frozen continuation metadata."""
from pathlib import Path
import json


def cleanup_sources(order,manifest):
    """Return source IDs safe to discard, or None if proof is incomplete.

    Completed reports do not retain full event stores for follow-up questions.
    MCP reopens the original Trace; an explicit native continuation already
    validates/reprepares that frozen input when its temporary asset is absent.
    Active executions and pending continuation commits are guarded by the caller.
    No graph/rule decisions or observation-to-source inference belong here.
    """
    if not isinstance(order,dict) or order.get('schema')!='native-analysis-unit-order/1':return None
    refs=order.get('receipts');sources=manifest.get('sources') if isinstance(manifest,dict) else None
    if not isinstance(refs,list) or not refs or not isinstance(sources,list) or not sources:return None
    known={};paths=set()
    for source in sources:
        if not isinstance(source,dict):return None
        identity=source.get('source_id')
        if (not isinstance(identity,str) or not identity or identity in ('.','..') or
                identity.rstrip(' .')!=identity or any(char in identity for char in '/\\:\0') or
                Path(identity).name!=identity or Path(identity).is_reserved() or Path(identity) in paths):return None
        known[identity]=source
        paths.add(Path(identity))
    covered=set()
    for ref in refs:
        if not isinstance(ref,dict):return None
        if ref.get('schema')=='completed-frame-result-reference/1':
            from re import fullmatch
            if not all(isinstance(ref.get(key),str) and fullmatch('[0-9a-f]{64}',ref[key])
                       for key in ('request_identity','header_sha256')):return None
            eligible=[]
        elif ref.get('schema')=='native-analysis-unit-reference/1':eligible=ref.get('continuation_observation_ids')
        else:return None
        identities=ref.get('source_identities')
        if (not isinstance(eligible,list) or any(not isinstance(value,str) or not value for value in eligible) or
                len(set(eligible))!=len(eligible) or not isinstance(identities,list) or not identities):return None
        for identity in identities:
            if not isinstance(identity,dict):return None
            source_id=identity.get('source_id')
            if not isinstance(source_id,str):return None
            source=known.get(source_id)
            if source is None:return None
            frozen={key:source.get(key) for key in identity}
            try:
                if json.dumps(frozen,sort_keys=True,allow_nan=False)!=json.dumps(identity,sort_keys=True,allow_nan=False):return None
            except (TypeError,ValueError):return None
            covered.add(identity['source_id'])
    # Uncovered/unknown sources may still belong to an old or partial layout.
    return covered
