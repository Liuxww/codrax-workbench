"""Exact, component-scoped applicability. Product version strings are not ordering."""
from dataclasses import dataclass
import re

SHA=re.compile(r'^[0-9a-f]{40}(?:[0-9a-f]{24})?$')


def validate_scope(scope):
    if not isinstance(scope,list) or not scope:raise ValueError('explicit component scope required')
    seen=set()
    for row in scope:
        if not isinstance(row,dict) or set(row)!={'component','repository','commits','capture'}:
            raise ValueError('invalid component scope')
        if not isinstance(row['component'],str) or not row['component'] or row['component'] in seen:
            raise ValueError('duplicate or invalid component')
        seen.add(row['component'])
        if not isinstance(row['repository'],str) or not row['repository']:raise ValueError('repository required')
        commits=row['commits']
        if not isinstance(commits,list) or not commits or any(not isinstance(v,str) or not SHA.fullmatch(v) for v in commits) or len(set(commits))!=len(commits):
            raise ValueError('explicit reviewed commits required; latest/ranges are forbidden')
        if not isinstance(row['capture'],dict) or any(not isinstance(k,str) or not isinstance(v,str) or not v for k,v in row['capture'].items()):
            raise ValueError('invalid capture requirements')
    return scope


def matches(scope,build):
    validate_scope(scope)
    if not isinstance(build,dict) or build.get('schema')!='codrax-component-build/1':
        return dict(eligible=False,reason='component_build_unknown')
    if build.get('example_only'):return dict(eligible=False,reason='example_manifest_not_proof')
    rows=build.get('components')
    if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):return dict(eligible=False,reason='component_build_invalid')
    ids=[r.get('component') for r in rows]
    if any(not isinstance(x,str) for x in ids) or len(set(ids))!=len(ids):return dict(eligible=False,reason='component_build_ambiguous')
    components={r['component']:r for r in rows}
    for required in scope:
        actual=components.get(required['component'])
        if actual is None:return dict(eligible=False,reason='component_unknown',component=required['component'])
        if actual.get('repository')!=required['repository'] or actual.get('commit') not in required['commits']:
            return dict(eligible=False,reason='component_revision_not_reviewed',component=required['component'])
        if not isinstance(actual.get('mapping_evidence'),str) or not actual['mapping_evidence'].strip():
            return dict(eligible=False,reason='component_mapping_unproven',component=required['component'])
        capture=actual.get('capture') or {}
        if not isinstance(capture,dict) or any(capture.get(k)!=v for k,v in required['capture'].items()):
            return dict(eligible=False,reason='capture_semantics_not_verified',component=required['component'])
    return dict(eligible=True,reason='exact_component_revision_and_capture')


@dataclass(frozen=True)
class CapabilityBinding:
    """Constructed by trusted deployment composition, never from user JSON flags."""
    package_id:str
    handler:str
    artifact_digest:str
    eligible:bool
    reason:str
    channel_generation:int
    core_snapshot:str=''
    snapshot_id:str=''
