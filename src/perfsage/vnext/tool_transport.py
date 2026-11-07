"""Project the native tool protocol and apply native-authored field updates.

No eligibility, ranking, completion or causal decisions belong in this codec.
Unrelated result fields remain owned by the caller and never cross this boundary.
"""
from perfsage import native_unit

ANALYSIS_FIELDS=('sources','metrics','findings','metric_associations','present_fence_quality','comparison_contract')
FINDING_FIELDS=('observation_id','source_id','trace_id','thread_id','start_ns','end_ns',
                'metric_kind','metric_id','count','scope','primary_conclusion','result',
                'hypotheses','kernel_wait_context','codrax','codrax_eligibility','model_candidates')
UPDATES=('codrax_eligibility','codrax','hypotheses','model_candidates','agent_conclusions','kernel_wait_context')
SUMMARY_FIELDS=('codrax','llm','io_conversion','status','acceptance_status','execution_status')


def context(outcome,*,applying=False,preparing=False):
    analysis=outcome['analysis'];receipt=outcome['receipt']
    selected={key:analysis[key] for key in ANALYSIS_FIELDS if key in analysis}
    selected['metrics']=[{key:row[key] for key in ('side','metric_kind','metric_id','count') if key in row}
                         for row in analysis.get('metrics',[])]
    if preparing:
        # Native preparation needs identity membership, not evidence trees or
        # IO occurrences. Materialization receives those once after admission.
        selected={
            'metrics':selected['metrics'],
            'sources':[{'source_id':row.get('source_id')} for row in analysis.get('sources',[])],
            'findings':[{'observation_id':row.get('observation_id')} for row in analysis.get('findings',[])]}
    for name in ('metric_associations','present_fence_quality'):
        if name in selected:selected[name]=[{'status':row.get('status')} for row in selected[name]]
    if isinstance(selected.get('comparison_contract'),dict):
        contract=selected['comparison_contract']
        selected['comparison_contract']={key:contract[key] for key in ('method','by_metric_kind') if key in contract}
        if isinstance(contract.get('by_metric_kind'),dict):
            selected['comparison_contract']['by_metric_kind']={
                key:{'method':value.get('method')} for key,value in contract['by_metric_kind'].items()}
    if not preparing:
        selected['findings']=[{key:row[key] for key in FINDING_FIELDS if key in row}
                              for row in analysis.get('findings',[])]
    if applying:
        # Native apply revalidates the plan with preanalysis excluded from its
        # comparison. Only these result leaves can be updated by tools.
        for finding in selected['findings']:
            if isinstance(finding.get('result'),dict):
                finding['result']={key:finding['result'][key] for key in
                    ('model_candidates','kernel_wait_context') if key in finding['result']}
    else:
        # Admission and plan identity never depend on preanalysis. Attach it
        # only to the native-selected requests after admission, without sending
        # every finding's full evidence tree through the native boundary.
        for finding in selected['findings']:
            for key in ('result','hypotheses','codrax','codrax_eligibility','model_candidates'):
                finding.pop(key,None)
            if isinstance(finding.get('kernel_wait_context'),dict):
                finding['kernel_wait_context']={key:value for key,value in finding['kernel_wait_context'].items()
                                                if key=='io_requests'}
    return dict(schema=outcome['schema'],analysis=selected,
                receipt={**{key:receipt[key] for key in ('unit_identity','analysis_fingerprint',
                    'configuration','source_identities') if key in receipt},
                    'payload':{'candidate_facts':receipt.get('payload',{}).get('candidate_facts')}})


def restore_preanalysis(outcome,planned):
    from .codrax_context import SCHEMA,analysis_context
    if isinstance(outcome,native_unit.NativeOwnedOutcome):
        # Validate the admitted records without materializing the whole batch.
        for item in planned['plan']['codrax']:
            evidence=item['request'].get('preanalysis') or {}
            if (not isinstance(evidence,dict) or evidence.get('schema')!=SCHEMA or
                    not isinstance(evidence.get('finding'),dict) or
                    evidence['finding'].get('observation_id')!=item['id']):
                raise native_unit.NativeUnitRejected('native tool preanalysis requires complete frame findings; rebuild the paired native library')
        return planned
    findings={}
    for finding in outcome['analysis'].get('findings',[]):
        findings.setdefault(finding.get('observation_id'),finding)
    for item in planned['plan']['codrax']:
        if item['id'] not in findings:
            raise native_unit.NativeUnitRejected('native tool plan references an unknown finding')
        item['request']['preanalysis']=analysis_context(findings[item['id']])
    return planned


def application_plan(plan):
    return dict(plan,codrax=[dict(item,request={key:value for key,value in item['request'].items()
        if key!='preanalysis'}) for item in plan['codrax']])


def apply_updates(outcome,patch):
    if (patch.get('schema')!='native-tool-updates/1' or
            patch.get('unit_identity')!=outcome['receipt']['unit_identity'] or
            patch.get('analysis_fingerprint')!=outcome['receipt']['analysis_fingerprint'] or
            set(patch.get('analysis',{}))-set(SUMMARY_FIELDS)):
        raise native_unit.NativeUnitRejected('invalid native tool updates identity/fields')
    original=outcome['analysis'].get('findings',[]);changes=patch.get('findings')
    if not isinstance(changes,list) or len(changes)!=len(original):
        raise native_unit.NativeUnitRejected('native tool updates changed finding population')
    findings=[]
    for row,change in zip(original,changes):
        if (change.get('observation_id')!=row.get('observation_id') or
                set(change)-{'observation_id','fields','result'} or
                set(change.get('fields',{}))-set(UPDATES) or
                set(change.get('result',{}))-{'kernel_wait_context','model_candidates','hypotheses'}):
            raise native_unit.NativeUnitRejected('invalid native finding updates')
        updated=dict(row,**change.get('fields',{}))
        if change.get('result'):
            updated['result']=dict(row.get('result') or {},**change['result'])
        findings.append(updated)
    return dict(outcome,analysis=dict(outcome['analysis'],findings=findings,**patch['analysis']),
                receipt=dict(outcome['receipt'],external_tools=patch['external_tools']))
