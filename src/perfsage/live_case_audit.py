"""Compare persisted output with actual input identities, not self-reported totals."""
import json
import logging
from pathlib import Path
from .analysis_state import fingerprint

LOGGER=logging.getLogger('perfsage.pipeline')


def audit_live_batch(result,inventories,expected_case_ids, *, analysis_stage='all'):
    expected=set(expected_case_ids)
    cases=result.get('cases',[])
    actual=[case.get('case_id') for case in cases]
    audits=[]
    for case in cases:
        key=case.get('case_id')
        if key not in inventories:
            audit={'status':'FAIL','issues':[{'code':'INPUT_LOAD_FAILED'}]}
        else:
            audit=audit_live_result(dict(result,cases=[case]),inventories[key], analysis_stage=analysis_stage)
        audits.append(dict(audit,case_id=key))
    issues=[]
    if set(actual)!=expected or len(actual)!=len(expected):
        issues.append({'code':'CASE_COVERAGE_MISMATCH','missing':sorted(expected-set(actual)),
                       'extra':sorted(set(actual)-expected,key=str)})
    return dict(status='FAIL' if issues or any(a['status']!='PASS' for a in audits) else 'PASS',
                expected_cases=len(expected),cases=audits,issues=issues)


def source_inventory(context):
    rows=context['target']['jank_frames']
    keys=[str(row['trace_path_id'])+'::'+str(row['function_name']) for row in rows]
    if len(keys)!=len(set(keys)):
        raise ValueError('target.jank_frames contains duplicate trace_path_id/function_name')
    return {'frame_keys':sorted(keys),'count':len(keys),'identity_digest':fingerprint(sorted(keys))}


def audit_live_result(result,inventory, *, analysis_stage='all'):
    if analysis_stage not in ('first', 'all'):
        raise ValueError('analysis_stage must be first or all')
    issues=[]
    def issue(code,**details):
        item=dict(code=code,**details);issues.append(item)
        LOGGER.error('stage=live_case_audit issue=%s',json.dumps(item,ensure_ascii=False))
    cases=result.get('cases',[])
    if len(cases)!=1: issue('EXPECTED_SINGLE_CASE',actual=len(cases))
    counts={}
    for case in cases:
        if case.get('status')!='completed': issue('CASE_NOT_COMPLETED',case_id=case.get('case_id'))
        payloads={}
        for stage in (('scan','analysis') if analysis_stage == 'first' else ('scan','analysis','frames','feedback')):
            path=case.get('stages',{}).get(stage)
            try:
                if not path: raise ValueError('missing stage path')
                payloads[stage]=json.loads(Path(path).read_text(encoding='utf-8'))
            except (OSError,ValueError) as exc:
                issue('STAGE_UNREADABLE',stage_name=stage,path=path,error=str(exc))
        expected=set(inventory['frame_keys'])
        if analysis_stage == 'first' and 'analysis' in payloads:
            analysis = payloads['analysis']
            keys = [r.get('frame_key') for r in analysis.get('frame_plan', [])]
            if len(keys) != len(set(keys)) or set(keys) != expected:
                issue('FRAME_PLAN_COVERAGE_MISMATCH', missing=sorted(expected-set(keys)),
                      extra=sorted(set(keys)-expected, key=str))
            if payloads.get('scan', {}).get('target_jank_count') != len(expected):
                issue('SCAN_COUNT_MISMATCH')
        for stage in ('frames','feedback'):
            if stage not in payloads: continue
            rows=payloads[stage].get('frames' if stage=='frames' else 'frame_results',[])
            keys=[r.get('frame_key') for r in rows]
            if len(keys)!=len(set(keys)): issue('DUPLICATE_OUTPUT_FRAMES',stage_name=stage)
            actual=set(keys)
            if actual!=expected:
                issue('FRAME_COVERAGE_MISMATCH',stage_name=stage,missing=sorted(expected-actual),extra=sorted(actual-expected,key=str))
            observed={state:sum(r.get('status')==state for r in rows)
                      for state in ('pending','phenomenon','explained','failed')}
            if sum(observed.values())!=len(rows): issue('UNKNOWN_FRAME_STATUS',stage_name=stage)
            if observed['pending'] or observed['failed']:
                issue('FRAMES_UNFINISHED',stage_name=stage,counts=observed,
                      frame_keys=[r.get('frame_key') for r in rows if r.get('status') in ('pending','failed')])
            coverage=payloads[stage].get('coverage',{})
            ledger_rows=coverage.get('frames',[])
            ledger_keys=[r.get('frame_key') for r in ledger_rows]
            if len(ledger_keys)!=len(set(ledger_keys)) or set(ledger_keys)!=expected:
                issue('LEDGER_IDENTITY_MISMATCH',stage_name=stage)
            elif {r.get('frame_key'):r.get('status') for r in ledger_rows}!={r.get('frame_key'):r.get('status') for r in rows}:
                issue('LEDGER_STATUS_MISMATCH',stage_name=stage)
            if coverage.get('total')!=len(expected) or coverage.get('counts')!=observed:
                issue('LEDGER_COUNT_MISMATCH',stage_name=stage,actual=observed,ledger=coverage)
            if stage=='frames': counts=observed
    report=result.get('report_path')
    if not report or not Path(report).is_file(): issue('REPORT_MISSING',path=report)
    output=dict(status='FAIL' if issues else 'PASS',analysis_stage=analysis_stage,input_jank_count=inventory['count'],
                input_identity_digest=inventory['identity_digest'],frame_status_counts=counts,issues=issues,
                boundary='Structural coverage only; not proof of real data provenance or causal accuracy')
    LOGGER.info('stage=live_case_audit status=%s input_janks=%d issues=%d',output['status'],inventory['count'],len(issues))
    return output
