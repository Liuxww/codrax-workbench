"""Source-local dependencies and shallow/control cache substitution contracts."""
from types import SimpleNamespace

import pytest

from perfsage.vnext import engine


class BatchCache:
    """A non-inheriting cache with independent ordered records for both stages."""
    def __init__(self, shallow_hit=None, control_hit=None):
        self.hits = {'shallow_observations': shallow_hit, 'normal_frame_controls': control_hit}
        self.calls = []

    def lookup_many(self, stage, version, inputs, dependencies=()):
        self.calls.append(('lookup', stage, inputs))
        return [self.hits[stage]]

    def run_many(self, stage, version, jobs, dependencies=()):
        self.calls.append(('run', stage, [inputs for inputs, _ in jobs]))
        return [SimpleNamespace(value=self.hits[stage] if self.hits[stage] is not None else job())
                for _, job in jobs]
