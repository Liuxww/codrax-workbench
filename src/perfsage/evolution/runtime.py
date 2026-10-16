"""Trusted deployment composition; no model or repository access during analysis."""
import os
from functools import lru_cache
from .applicability import CapabilityBinding


@lru_cache(maxsize=8)
def _snapshot(path):
    from .review import read_json
    from .store import digest
    value=read_json(path);identity=value.pop('snapshot_id',None)
    if value.get('schema')!='codrax-capability-snapshot/1' or digest(value)!=identity:
        raise ValueError('invalid immutable capability snapshot')
    if value.get('package') and digest(value['package'])!=value.get('package_id'):
        raise ValueError('snapshot package identity mismatch')
    return dict(value,snapshot_id=identity)


def analysis_identity():
    path=os.environ.get('PERFSAGE_EVOLUTION_SNAPSHOT')
    if path:return {'snapshot_id':_snapshot(path)['snapshot_id']}
    if os.environ.get('PERFSAGE_EVOLUTION_CONFIG'):return {'scope':'frozen_snapshot_required'}
    return None


def query_identity(version):
    identity=analysis_identity()
    return [version,identity] if identity is not None else version


def for_source(raw):
    explicit=raw.get('_evolution_binding')
    if explicit is not None:
        if not isinstance(explicit,CapabilityBinding):raise ValueError('capability binding must come from trusted composition')
        return explicit
    frozen=os.environ.get('PERFSAGE_EVOLUTION_SNAPSHOT')
    if not frozen:
        if os.environ.get('PERFSAGE_EVOLUTION_CONFIG'):
            return CapabilityBinding('','','',False,'frozen_snapshot_required',0)
        return None # Explicit legacy mode, not a governed asset claim.
    from .applicability import matches
    try:
        view=_snapshot(frozen);package=view.get('package')
        if not package:return CapabilityBinding('','','',False,'no_approved_package',view['generation'])
        build_id=view['source_builds'].get(raw.get('_evolution_source_key'))
        build=view['component_builds'].get(build_id)
        verdict=matches(package['applicability'],build)
        return CapabilityBinding(view['package_id'],package['handler'],package['artifacts'][0]['sha256'],
            verdict['eligible'],verdict['reason'],view['generation'],package['core_snapshot'],view['snapshot_id'])
    except (ValueError,OSError,KeyError,TypeError):
        return CapabilityBinding('','','',False,'capability_catalog_unavailable',0)


def permits_lock(binding,library,handler='art_lock_owner_wait_chain_v1'):
    if binding is None:return handler=='art_lock_owner_wait_chain_v1'
    return (binding.eligible and binding.handler==handler and
        getattr(library,'_codrax_artifact_digest',None)==binding.artifact_digest and
        (not binding.core_snapshot or _running_core()==binding.core_snapshot))


@lru_cache(maxsize=1)
def _running_core():
    from .implementation import core_root,snapshot
    return snapshot(core_root())
