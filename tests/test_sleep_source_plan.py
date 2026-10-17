import random
from copy import deepcopy
import pytest
from perfsage.analysis.decision_kernel import supports
from sleep_aggregation_reference import _aggregate_sleep_segments


@pytest.fixture(autouse=True)
def require_kernel():
    if not supports('perfsage_sleep_source_plan'):pytest.skip('native source planner unavailable')


def test_retired_python_controller_module_is_not_importable():
    import importlib.util
    assert importlib.util.find_spec('perfsage.analysis.sleep_requests') is None
























