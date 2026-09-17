"""Escalate only unresolved unknown/reference-contradiction cases, never every frame."""
from copy import deepcopy
import logging
import math
from .analysis_state import fingerprint

LOGGER=logging.getLogger('perfsage.pipeline')


class CodraxEligibilityPolicy:
    def __init__(self, oss_field, unknown_values=(), *, unknown_contains=None):
        fields=[oss_field] if isinstance(oss_field,str) else list(oss_field)
        if not fields or any(not isinstance(f,str) or not f for f in fields) or not (unknown_values or unknown_contains):
            raise ValueError('actual OSS field and explicit unknown values must be configured')
        self.fields,self.unknown_values=fields,tuple(unknown_values)
        self.unknown_contains=dict(unknown_contains or {})
        if any(not isinstance(field,str) or not field or not isinstance(tokens,(list,tuple))
               or not tokens or any(not isinstance(token,str) or not token for token in tokens)
               for field,tokens in self.unknown_contains.items()):
            raise ValueError('unknown_contains must map field names to nonempty lists of nonempty strings')
        self.cache_version=fingerprint([fields,unknown_values,self.unknown_contains])

    @classmethod
    def from_oss_contract(cls):
        return cls(['cause_3','cause_2'],unknown_contains={'cause_2':['未知']})

    def reference_conclusion(self,row):
        for field in self.fields:
            candidate=row.get(field)
            if candidate is None or (isinstance(candidate,float) and math.isnan(candidate)) or (isinstance(candidate,str) and not candidate.strip()):
                continue
            return candidate
        return None

    def reason(self,row,review):
        if review['status']!='phenomenon': return None
        if any(isinstance(row.get(field),str) and any(token in row[field] for token in tokens)
               for field,tokens in self.unknown_contains.items()):
            return 'oss_unknown'
        # Contradiction must be emitted by a deterministic checker and carry
        # both the disputed statement and measured counterevidence.
        conflicts=review.get('reference_contradictions',[])
        if any(isinstance(c,dict) and c.get('reference') and c.get('counterevidence')
               and c.get('verified') is True for c in conflicts):
            return 'verified_reference_contradiction'
        value=self.reference_conclusion(row)
        if value is not None and value in self.unknown_values: return 'oss_unknown'
        return None


class RoutingFrameHandler:
    def __init__(self,review,codrax,policy):
        self.review,self.codrax,self.policy=review,codrax,policy
        self.cache_version=fingerprint([getattr(review,'cache_version',None),
            getattr(codrax,'cache_version',None),policy.cache_version])

    def __call__(self,plan,row):
        result=self.review(deepcopy(plan),deepcopy(row))
        reason=self.policy.reason(row,result)
        LOGGER.info('stage=frame_routing frame_key=%s next=%s reason=%s',
                    plan['frame_key'],'codrax' if reason else 'retain_result',reason or 'not_eligible')
        if reason is None: return result
        raw_plan=dict(plan,route='codrax',escalation_reason=reason)
        result=self.codrax(raw_plan,row)
        return dict(result,executed_route='codrax',escalation_reason=reason)
