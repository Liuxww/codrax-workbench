"""Per-frame review of established observations, without promoting them to causes."""
from collections import defaultdict
from copy import deepcopy
import math


class FrameObservationReview:
    def __init__(self, analysis):
        self.findings = defaultdict(list)
        for problem in analysis.get('problems', []):
            for measurement in problem.get('evidence', []):
                key = measurement.get('frame_key')
                if key:
                    self.findings[key].append({
                        'problem_id': problem['problem_id'], 'title': problem['title'],
                        'measurement': deepcopy(measurement)})

    def __call__(self, plan, row):
        evidence = deepcopy(self.findings.get(plan['frame_key'], []))
        if evidence:
            titles = list(dict.fromkeys(e['title'] for e in evidence))
            return dict(status='phenomenon', summary='；'.join(titles), evidence=evidence,
                        root_causes=[], source='verified_cross_frame_observations')
        # Basic data establish observations only. No TOP state becomes a causal claim.
        for field in ('function_cost','running_time','runnable_time','sleep_time',
                      'interrupt_sleep_time','io_cost','mean_supply'):
            value = row.get(field)
            if isinstance(value, (float,int)) and not isinstance(value,bool) and math.isfinite(value) and value>=0:
                evidence.append({'field':field,'value':value,'unit':'ratio' if field=='mean_supply' else 'ms'})
        if not evidence:
            raise ValueError('frame has no usable measurements; cannot claim review completed')
        return dict(status='phenomenon', summary='已记录丢帧及调度数据，现有证据尚不能确定具体原因。',
                    evidence=evidence, root_causes=[], source='frame_measurements')
