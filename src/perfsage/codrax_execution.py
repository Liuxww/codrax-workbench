"""Separate external analysis from mandatory post-validation; cache the expensive call."""
from copy import deepcopy
import logging
from .analysis_state import fingerprint
from .frame_plan_execution import validate_result

LOGGER=logging.getLogger('perfsage.pipeline')


class CodraxFrameHandler:
    def __init__(self, state, analyze, post_validate, *, analysis_version='1', validation_version='1'):
        if not callable(analyze) or not callable(post_validate):
            raise ValueError('separate analyze and post_validate callables are required')
        self.state,self.analyze,self.post_validate=state,analyze,post_validate
        self.analysis_version,self.validation_version=analysis_version,validation_version
        self.cache_version=fingerprint([analysis_version,validation_version])

    def __call__(self, plan, row):
        key=plan['frame_key']
        source=fingerprint(['codrax_raw_v1',self.analysis_version,plan,row])
        saved=self.state.get(source)
        if saved is None:
            LOGGER.info('stage=codrax_analysis frame_key=%s status=started',key)
            raw=self.analyze(deepcopy(plan),deepcopy(row))
            if raw is None:
                raise ValueError('Codrax returned no raw result for '+key)
            self.state.put(source,{'raw':raw})
            LOGGER.info('stage=codrax_analysis frame_key=%s status=saved',key)
        else:
            raw=saved['raw']
            LOGGER.info('stage=codrax_analysis frame_key=%s cache=hit',key)
        validated_key=fingerprint(['codrax_validated_v1',source,raw,self.validation_version])
        validated=self.state.get(validated_key)
        if validated is None:
            LOGGER.info('stage=codrax_post_validation frame_key=%s status=started',key)
            validated=self.post_validate(deepcopy(raw),deepcopy(plan),deepcopy(row))
            if not isinstance(validated,dict) or validated.get('frame_key')!=key:
                raise ValueError('post-validation result must identify the requested frame_key: '+key)
            validate_result(validated)
            validated=dict(validated,source='codrax_post_validated')
            self.state.put(validated_key,validated)
            LOGGER.info('stage=codrax_post_validation frame_key=%s status=%s',key,validated['status'])
        return deepcopy(validated)
