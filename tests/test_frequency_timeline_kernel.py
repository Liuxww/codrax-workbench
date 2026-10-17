"""Source-owned persistent frequency facts keep existing collection semantics."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import json
import pickle
import random
from types import SimpleNamespace
import pytest
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def native_required():
    if not supports('perfsage_frequency_timeline_create'):pytest.skip('frequency timeline kernel unavailable')














