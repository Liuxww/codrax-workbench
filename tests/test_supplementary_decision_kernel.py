"""Native and explicit compatibility decisions preserve identical selections."""
import random

import pytest

from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def require_native():
    if not supports('perfsage_select_phase_work') or not supports('perfsage_select_sparse_blocker_work'):
        pytest.skip('new supplementary decision library not loaded')








