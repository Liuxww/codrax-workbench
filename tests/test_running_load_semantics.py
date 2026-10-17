"""High load measures CPU Running; elapsed calls may predominantly wait."""
import pytest
from perfsage.analysis import rules
from perfsage.analysis.decision_kernel import supports


def call(name, wall_ms, running_ms):
    return dict(id=name, parent_id=None, name=name, start_ns=0,
                end_ns=wall_ms*1_000_000, complete=True,
                scheduler_coverage_complete=True,
                states_ns={'running':running_ms*1_000_000})






