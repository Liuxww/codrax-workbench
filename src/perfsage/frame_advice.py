"""Bridge validated causes to the existing solution workflow, without new input fields."""
from copy import deepcopy
import logging
from .analysis_state import fingerprint
from .frame_plan_execution import validate_result

LOGGER = logging.getLogger('perfsage.pipeline')


class FrameAdviceHandler:
    def __init__(self, handler, workflow, *, version, threshold_ms=100, state=None, analysis_version='1'):
        if not version:
            raise ValueError('advice version is required for cache invalidation')
        self.handler, self.workflow, self.threshold_ms = handler, workflow, threshold_ms
        self.state=state
        self.analysis_version=analysis_version
        self.cache_version = fingerprint([getattr(handler,'cache_version',None),analysis_version,version,threshold_ms])

    def __call__(self, plan, row):
        # Persist the successful analysis separately from advice. A failed
        # generator or changed advice configuration must not repeat analysis.
        analysis_key=fingerprint(['frame_advice_analysis_v1',self.analysis_version,getattr(self.handler,'cache_version',None),plan,row])
        cached=self.state.get(analysis_key) if self.state is not None else None
        if cached is None:
            result=validate_result(deepcopy(self.handler(plan,row)))
            if self.state is not None: self.state.put(analysis_key,result)
        else:
            result=validate_result(deepcopy(cached))
            LOGGER.info('stage=frame_advice frame_key=%s analysis_cache=hit',plan['frame_key'])
        if result.get('status') != 'explained':
            return result
        key = plan['frame_key']
        try:
            # Build only from final validated causes. Never leave stale legacy
            # cause slots or a stale perfsage_context in the workflow input.
            fields = ('trace_path_id','function_name','function_cost','app_name','test_scene_name',
                      'atom_scene_operation','matched_trace_path_id','matched_function_name',
                      'matched_function_cost','matched_status','match_reason','trace_url','base_trace_url')
            source = {k:deepcopy(row[k]) for k in fields if k in row}
            if str(source.get('trace_path_id',''))+'::'+str(source.get('function_name','')) != key:
                raise ValueError('advice input identity does not match frame_key')
            causes = result.get('root_causes',[])
            if not 1 <= len(causes) <= 3:
                raise ValueError('advice requires one to three final causes')
            allowed = set()
            for rank,cause in enumerate(causes,1):
                if not isinstance(cause,dict) or cause.get('source') not in ('rule_confirmed','codrax_validated'):
                    raise ValueError('advice requires validated structured causes')
                for field in ('root_cause_id','perfsage_category','cause'):
                    if not cause.get(field): raise ValueError('advice cause missing '+field)
                identity = str(cause['root_cause_id'])
                if identity in allowed: raise ValueError('ambiguous duplicate root_cause_id')
                allowed.add(identity)
                for dest,origin in [('codrax_cause','cause'),('root_cause_id','root_cause_id'),
                                    ('perfsage_category','perfsage_category'),('evidence','evidence'),
                                    ('codrax_impact_ms','impact_ms'),('cause_source','source')]:
                    source[dest+'_'+str(rank)] = cause.get(origin)
                context = deepcopy(cause.get('context') or {})
                if 'io_file' in context and 'io_files' not in context:
                    context['io_files'] = context['io_file']
                source['cause_context_json_'+str(rank)] = context
            LOGGER.info('stage=frame_advice frame_key=%s status=started causes=%d',key,len(causes))
            portfolio = self.workflow.run([source],jank_threshold_ms=self.threshold_ms)
            suggestions = portfolio.get('solutions',[])
            for item in suggestions:
                refs = item.get('root_cause_refs',[])
                if len(refs)!=1 or refs[0].get('frame_key')!=key or str(refs[0].get('root_cause_id')) not in allowed:
                    raise ValueError('advice references an unvalidated cause or another frame')
            result['recommendations'] = deepcopy(suggestions)
            result['advice_status'] = 'generated' if suggestions else 'unavailable'
            LOGGER.info('stage=frame_advice frame_key=%s status=%s suggestions=%d',key,result['advice_status'],len(suggestions))
        except Exception as exc:
            # Advice failure cannot erase a successfully validated cause.
            LOGGER.exception('stage=frame_advice frame_key=%s status=failed',key)
            result['recommendations'] = []
            result['advice_status'] = 'failed'
            result['advice_error'] = dict(type=type(exc).__name__,message=str(exc))
        return result
