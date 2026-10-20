"""Ordered budget bookkeeping; numerical reductions belong to the native kernel."""
from ..analysis.diagnostic_counters import reduce


class DelegationHistory:
    def __init__(self):self.population=0;self.admitted=0

    def snapshot(self):return dict(population=self.population,admitted=self.admitted)

    def record(self,delegation):
        admitted=delegation.get('admitted')
        if 'admitted' not in delegation:
            admitted=reduce([[delegation.get('submitted',0),delegation.get('cache_hits',0)]])[0]
        self.population,self.admitted=reduce([[self.population,delegation.get('total_target_jank',0)],
            [self.admitted,admitted]])
