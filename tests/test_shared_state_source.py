"""Shared numerical sources keep independent consumer and generation lifetimes."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import gc
import random
import pytest
from perfsage.interval_ops import StateDurationOperator,LIMIT
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def capability():
    if not supports('perfsage_state_source_update'):pytest.skip('shared state source unavailable')










