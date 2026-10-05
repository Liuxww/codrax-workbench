"""Bounded case execution shared by thread and process entry modes."""
import json
import logging
import os
from pathlib import Path
from time import monotonic

from .provider_v2 import ProviderSession
from .provider_v2_bridge import ProviderV2Bridge, engine_contexts
from .case_analysis_batch import CaseAnalysisBatch, CaseJob
from .analysis_state import fingerprint
from .live_case_audit import source_inventory, audit_live_batch
from .report_recovery import atomic_text
from .live_report import save_report_inputs
from .problem_history import ProblemHistory
from .diagnostics import configure_debug_logging
from .trace_fact_cache import TraceFactCache
from .provider_loading import register_provider_root, import_provider_module

def analyze_case(case_name, *, session, provider, output, mode, workers, stage, history, trace_gate=None, inventory_fn=source_inventory,
                 focus_policy=None):
    # Heavy frame tables and identities are isolated per case.  Only the
    # validated, immutable catalogs are reused, so one completed case can be
    # released while siblings continue running.
    case_session = session.fork_catalogs()
    started = monotonic()
    timings = {}
    try:
        loaded = case_session.load_case(case_name, mode=mode, skip_without_target_jank=True)
        timings['load_seconds'] = round(monotonic() - started, 2)
        if loaded.get('skip_reason') == 'target_no_jank':
            return (dict(test_case_name=case_name,analysis_stage=stage,status='SKIPPED',
                reason='目标无丢帧',completed_cases=0,failed_cases=0),[])
        # The bridge includes real, unmatched jank records in the observed
        # frame set while preserving their jank_only provenance.
        if not loaded['target']['frames'] and not loaded['target']['jank_frames']:
            logging.getLogger('perfsage.pipeline').warning(
                'stage=case_analysis status=skipped case=%s reason=target_no_frames',case_name)
            return (dict(test_case_name=case_name,analysis_stage=stage,status='SKIPPED',
                reason='目标无帧数据',completed_cases=0,failed_cases=0),[])
        bridge = ProviderV2Bridge(case_session, trace_workers=workers, query_gate=trace_gate)
        phase_started = monotonic()
        contexts = engine_contexts(loaded, session=case_session)
        inventories, jobs = {}, []
        for app, context in contexts.items():
            key = fingerprint([case_name,app])
            inventories[key] = inventory_fn(context)
            jobs.append(CaseJob(key, lambda context=context: context))
        timings['prepare_seconds'] = round(monotonic() - phase_started, 2)
        logging.getLogger('perfsage.pipeline').info(
            'stage=analysis_setup case=%s requested_stage=%s frame_review_enabled=%s',
            case_name, stage, stage == 'all')
        options = {'mode':mode, 'interaction_matching':True, 'problem_history':history, 'focus_policy':focus_policy}
        for method, option in (('load_function_statistics','function_statistics_provider'),
                               ('load_blocking_thread_statistics','blocking_statistics_provider')):
            if callable(getattr(provider,method,None)): options[option]=bridge
            else: logging.getLogger('perfsage.pipeline').warning('stage=provider_setup method=%s status=unsupported',method)
        runner = CaseAnalysisBatch(output/('state-'+fingerprint(case_name)[:16]+'.sqlite3'), output, case_name, bridge,
            workers=workers, trace_workers=workers, scan_workers=workers, review_frames=stage == 'all', analyzer_options=options)
        phase_started = monotonic()
        result = runner.run(jobs)
        timings['analysis_seconds'] = round(monotonic() - phase_started, 2)
        scopes=[]
        for case in result.get('cases',[]):
            path=case.get('stages',{}).get('analysis')
            if path:
                scopes.append(json.loads(Path(path).read_text(encoding='utf-8'))['scope'])
        audit = audit_live_batch(result,inventories,[j.case_id for j in jobs], analysis_stage=stage)
        atomic_text(Path(result['index_path']).parent/'acceptance.json', json.dumps(audit,ensure_ascii=False,indent=2))
        report_inputs = save_report_inputs(Path(result['index_path']).parent, loaded, result)
        timings['total_seconds'] = round(monotonic() - started, 2)
        return (dict(test_case_name=case_name,analysis_stage=stage,status=audit['status'],report_path=result['report_path'],
                     report_inputs=report_inputs,
                     timings=timings,
                     completed_cases=result['completed_cases'],failed_cases=result['failed_cases']),scopes)
    except Exception as exc:
        logging.getLogger('perfsage.pipeline').exception('stage=provider_case status=failed case=%s error_type=%s',case_name,type(exc).__name__)
        return (dict(test_case_name=case_name,status='FAIL',error_type=type(exc).__name__),[])
    finally:
        case_session.release_case(case_name)


_PROCESS_CASE = None


def initialize_case_process(provider_module, provider_root, options, trace_gate):
    """Construct the provider inside its owner process; never pickle DB handles."""
    global _PROCESS_CASE
    if provider_root:
        register_provider_root(provider_root)
    configure_debug_logging()
    provider = import_provider_module(provider_module).create_provider()
    settings = dict(options)
    trace_fact_cache_options = settings.pop('trace_fact_cache_options', None)
    session = ProviderSession(provider, trace_fact_cache=(TraceFactCache(**trace_fact_cache_options)
                              if trace_fact_cache_options else None))
    session.list_operations()  # Small catalog once per process, reused across its cases.
    history = ProblemHistory(settings.pop('history_database'), settings.pop('history_ids'))
    settings['output'] = Path(settings['output'])
    _PROCESS_CASE = dict(settings, session=session, provider=provider,
                         history=history, trace_gate=trace_gate)
    logging.getLogger('perfsage.pipeline').info(
        'stage=case_process status=ready pid=%s', os.getpid())


def analyze_case_in_process(case_name):
    if _PROCESS_CASE is None:
        raise RuntimeError('case worker process was not initialized')
    return analyze_case(case_name, **_PROCESS_CASE)
