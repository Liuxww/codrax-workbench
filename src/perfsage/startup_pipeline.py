"""Startup execution, one parse per trace, bounded workers and durable facts."""
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import json
import logging
from pathlib import Path

from .report_recovery import atomic_text
from .startup_trace import parse_ftrace, PARSER_VERSION
from .startup_analysis import validate_startup, describe_startup, analyze_startups
from .startup_report import render_startup_report
from .analysis_progress import AnalysisProgress
from .diagnostics import PipelineDiagnostics
from .startup_provider import fetch_startups, identity as startup_identity

LOG = logging.getLogger('perfsage.pipeline')


def _parse_cached(path, cache):
    source = Path(path).resolve()
    digest = hashlib.sha256(PARSER_VERSION.encode())
    with source.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            digest.update(chunk)
    dest = Path(cache)/(digest.hexdigest()+'.json')
    if dest.exists():
        try:
            facts = json.loads(dest.read_text(encoding='utf-8'))
            if (facts['parser_version'] == PARSER_VERSION and isinstance(facts.get('slices'),list)
                    and isinstance(facts.get('states'),list) and facts.get('start_us') is not None
                    and facts.get('end_us') is not None):
                return facts, True
        except (ValueError, KeyError, OSError):
            pass
    facts = parse_ftrace(source)
    atomic_text(dest, json.dumps(facts,ensure_ascii=False,allow_nan=False))
    return facts, False


def run_startup_analysis(provider, output, *, workers=4, synthetic=False):
    """provider.scan_startups() returns metadata only, no frame/DB methods.

    This is a new optional provider extension. Existing frame providers are
    unchanged. Production uses provider thread facts; text parsing is demo-only.
    """
    diagnostics = PipelineDiagnostics()
    with diagnostics.monitor():
        return _run(provider, output, workers, synthetic, diagnostics)


def _run(provider, output, workers, synthetic, diagnostics):
    if isinstance(workers,bool) or not isinstance(workers,int) or workers<1:
        raise ValueError('workers must be a positive integer')
    output = Path(output)
    output.mkdir(parents=True,exist_ok=True)
    diagnostics.event('startup_scan','running')
    records = provider.scan_startups()
    if hasattr(records,'to_dict'):
        records = records.to_dict(orient='records')
    if not isinstance(records,list):
        raise ValueError('scan_startups: expected list of startup records or DataFrame')
    errors, valid, identities = [], [], set()
    for index,raw in enumerate(records):
        try:
            row = validate_startup(raw)
            identity = (row['side'],row['trace_id'],row['startup_id'])
            if identity in identities:
                raise ValueError('duplicate side/trace_id/startup_id')
            identities.add(identity)
            valid.append(row)
        except (ValueError,TypeError) as exc:
            errors.append(dict(startup_id=str(raw.get('startup_id',index)) if isinstance(raw,dict) else str(index),error=str(exc)))
            LOG.error('stage=startup_scan index=%d error=%s',index,exc)
    provider_mode = not synthetic or callable(getattr(provider,'extract_thread_interval_facts_batch',None))
    provider_facts = {}
    if provider_mode:
        provider_facts,provider_errors=fetch_startups(provider,valid,output,workers)
        errors.extend(provider_errors)
        for error in provider_errors:
            LOG.error('stage=startup_trace status=failed details=%s',error)
    paths = [] if provider_mode else sorted({str(Path(r['trace_path']).resolve()) for r in valid})
    diagnostics.event('startup_trace','running')
    parse_progress = AnalysisProgress('startup_trace_progress',len(paths)) if not provider_mode else None
    facts_by_path, parsed, cache_hits = {},0,0
    def collect(path,facts,hit):
        nonlocal parsed,cache_hits
        facts_by_path[path]=facts
        parsed+=1
        cache_hits+=int(hit)
        parse_progress.advance()
    if workers==1 or len(paths)<2:
        for path in paths:
            try:
                collect(path,*_parse_cached(path,output/'trace_cache'))
            except Exception as exc:
                errors.append(dict(trace_path=path,error=str(exc)))
                LOG.exception('stage=startup_trace path=%s status=failed',path)
                parse_progress.advance(failed=True)
    else:
        with ProcessPoolExecutor(max_workers=min(workers,len(paths))) as pool:
            tasks={pool.submit(_parse_cached,path,str(output/'trace_cache')):path for path in paths}
            for task in as_completed(tasks):
                path=tasks[task]
                try:
                    collect(path,*task.result())
                except Exception as exc:
                    errors.append(dict(trace_path=path,error=str(exc)))
                    LOG.exception('stage=startup_trace path=%s status=failed',path)
                    parse_progress.advance(failed=True)
    described=[]
    diagnostics.event('startup_analysis','running')
    analysis_progress = AnalysisProgress('startup_analysis_progress',len(valid))
    for index,row in enumerate(valid,1):
        failed = False
        facts=provider_facts.get(startup_identity(row)) if provider_mode else facts_by_path.get(str(Path(row['trace_path']).resolve()))
        if facts is not None:
            try:
                item = describe_startup(row,facts)
                described.append(item)
                if not item['has_function_evidence']:
                    LOG.warning('stage=startup_analysis startup=%s reason=NO_FUNCTION_EVIDENCE pid=%s trace=%s; timing metrics retained, function differences unavailable',
                                row['startup_id'],row['process_id'],row['trace_id'])
            except ValueError as exc:
                errors.append(dict(startup_id=row['startup_id'],error=str(exc)))
                LOG.error('stage=startup_analysis startup=%s error=%s',row['startup_id'],exc)
                failed = True
        else:
            failed = True
        analysis_progress.advance(failed=failed)
    diagnostics.event('startup_aggregation','running')
    result=analyze_startups(described)
    result.update(errors=errors,synthetic=synthetic,status='PARTIAL' if errors else 'PASS',
                  parsed_trace_count=parsed,cache_hits=cache_hits)
    if not any(r['side']=='target' for r in described):
        result['status']='FAIL'
        result['errors'].append(dict(startup_id='target',error='No target startup could be analyzed'))
    atomic_text(output/'analysis.json',json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    atomic_text(output/'report.html',render_startup_report(result))
    diagnostics.event('startup_report','completed')
    return dict(status=result['status'],report_path=str((output/'report.html').resolve()),
                result_path=str((output/'analysis.json').resolve()),startup_count=len(described),
                finding_count=len(result['findings']),cache_hits=cache_hits,errors=errors)
