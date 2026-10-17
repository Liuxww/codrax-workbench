"""Input orchestration for read-only native fact diagnostics.

No parser, fact query, frame selection or causal rule is implemented here.
Each call owns one Store; even a directory probe releases it before acquiring
the next Trace. All temporary inputs/fact assets live in the chosen workspace.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from perfsage import native_trace, native_unit
from perfsage.report_recovery import atomic_json
from perfsage.stage_cache_vnext import _native_path
from . import ENGINE_VERSION
from .configuration import load_configuration
from .contracts import stable_id
from .importer import read_metric_bundle, scan
from .native_execution import _check, _prepare_assets, _request
from .trace_converter import validate_config as validate_conversion


def probe_inputs(inputs, output=None, config_path=None, metrics=None, *,
                 cancelled=lambda: False, work_directory=None):
    started=perf_counter()
    config=load_configuration(config_path)
    config['trace_conversion']=validate_conversion(config.get('trace_conversion'))
    from perfsage.trace_streamer import validate_config as validate_streamer
    config['trace_streamer']=validate_streamer(config.get('trace_streamer'))
    adapter=native_trace.validate_present_fence_adapter(config.setdefault('present_fence',{}).get('adapter'))
    config['present_fence_adapter']=adapter
    scan_started=perf_counter()
    _check(cancelled)
    scanned=scan(inputs,event_names=adapter.get('event_names',[]),
        max_bytes=int(config.get('budgets',{}).get('max_trace_bytes',256*1024*1024)),
        trace_conversion=config['trace_conversion'],workers=int(config.get('workers',8)))
    scan_elapsed=round((perf_counter()-scan_started)*1000,3)
    catalogue=[source.to_dict() for source in scanned]
    bundle={'records':[]};metric_error=None
    if metrics:
        try:bundle=read_metric_bundle(metrics)
        except Exception as exc:
            metric_error={'error_type':type(exc).__name__,'error':str(exc)}
    # Explicit output/work locations belong to the caller; otherwise use this
    # installation's project workspace, never the system temporary directory.
    home=(Path(work_directory) if work_directory is not None else
          Path(output).absolute().parent if output else Path(__file__).resolve().parents[3]/'outputs'/'native-probe')
    Path(_native_path(home)).mkdir(parents=True,exist_ok=True)
    rows=[];associations=[];parse_elapsed=0
    if catalogue:
        implementation=native_unit.implementation_identity()
        with TemporaryDirectory(prefix='source-probe-',dir=_native_path(home)) as directory:
            run=Path(directory)
            for index,source in enumerate(catalogue):
                _check(cancelled)
                source_started=perf_counter()
                unit=stable_id('probe',[source['source_id'],index])
                # Only the last unit needs the metric catalogue, by which time
                # all earlier read outcomes are known. Identity and ambiguity
                # decisions are made by the common C++ locator.
                records=bundle['records'] if index==len(catalogue)-1 and not metric_error else []
                manifest=dict(run_id=run.name,sources=[source],config=config,metrics=records,
                              local_scopes=[],probe_source_catalogue=[dict(row) for row in catalogue] if records else [])
                request=_request(manifest,unit,stable_id('probe-input',manifest),implementation)
                request['planning_mode']='source_probe'
                try:
                    try:
                        assets,_=_prepare_assets(run,unit,[source],config,cancelled)
                    except native_unit.NativeUnitCancelled:
                        raise
                    except (OSError,ValueError,RuntimeError) as exc:
                        _check(cancelled)
                        assets=[dict(source,status='failed',error=str(exc),error_type=type(exc).__name__,
                                     cache_directory=str(run/'native-facts'/source['source_id']))]
                    request['input_assets']=assets
                    outcome=native_unit.execute(request,cancelled=cancelled)
                    if (outcome.get('unit_identity'),outcome.get('attempt'),outcome.get('analysis_fingerprint'))!=(
                            request['unit_identity'],request['attempt'],request['analysis_fingerprint']):
                        raise native_unit.NativeUnitRejected('probe result identity mismatch')
                    document=outcome['analysis']['source_probe']
                    item=document['sources'][0]
                    item['elapsed_ms']=round((perf_counter()-source_started)*1000,3)
                    rows.append(item)
                    # Preserve only the frozen original descriptor plus native
                    # readability status for the next locator catalogue.
                    catalogue[index]=dict(source,status=item['status'],error=item.get('error'))
                    if records:associations=document['metric_associations']
                finally:
                    # Probe has no recovery/resume contract. It owns only this
                    # task subtree; deleting it never touches original inputs.
                    from .case_working_set import remove_owned
                    for name in ('case-inputs','native-facts','extracted-traces','converted-traces','official-traces'):
                        remove_owned(run,run/name)
                parse_elapsed+=round((perf_counter()-source_started)*1000,3)
    elif bundle['records'] and not metric_error:
        # Empty inventories still use the native locator to report missing
        # traces/unlocalized metrics, never a Python source-matching fallback.
        manifest=dict(run_id='empty-source-probe',sources=[],config=config,
                      metrics=bundle['records'],local_scopes=[])
        request=_request(manifest,'empty-probe',stable_id('probe-input',manifest),
                         native_unit.implementation_identity())
        request['planning_mode']='source_probe'
        outcome=native_unit.execute(request,cancelled=cancelled)
        associations=outcome['analysis']['source_probe']['metric_associations']
    _check(cancelled)
    matched=sum(row['status']=='matched' for row in associations)
    metric_probe=dict(records=len(bundle['records']),matched=matched,
                      unresolved=sum(row['status']!='matched' for row in associations),error=metric_error)
    result=dict(schema='perfsage-vnext-probe/1',engine=ENGINE_VERSION,sources=rows,
        metric_associations=associations,metric_probe=metric_probe,
        stage_metrics=[dict(stage='scan',status='succeeded',elapsed_ms=scan_elapsed,items=len(catalogue)),
            dict(stage='parse_probe',status='partial' if any(row['status']!='observed' for row in rows) else 'succeeded',
                 elapsed_ms=round(parse_elapsed,3),items=len(rows))],
        summary=dict(total=len(rows),supported=sum(row['status']=='observed' for row in rows),
            failed=sum(row['status']=='failed' for row in rows),unsupported=sum(row['status']=='unsupported' for row in rows),
            budget_exhausted=sum(row['status']=='budget_exhausted' for row in rows),
            quality_partial=sum(row.get('quality',{}).get('status')=='partial' for row in rows),
            metric_records=len(bundle['records']),matched_metrics=matched,unresolved_metrics=metric_probe['unresolved'],
            elapsed_ms=round((perf_counter()-started)*1000,3)))
    if output:atomic_json(output,result,ensure_ascii=False)
    return result
