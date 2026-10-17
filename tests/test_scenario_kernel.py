from copy import deepcopy
import random
import pytest
from perfsage.analysis import explanations, rules
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def native_required():
    if not supports('perfsage_analyze_scenarios'):pytest.skip('scenario kernel not installed')


def record(family,**kwargs):
    identity='task' if family=='task' else 'request'
    return dict(family=family,id=identity,evidence_refs=['trace:1'],
        relationship=dict(kind='await_result',waiting_thread_id=10,identity=identity,
            intervals=[dict(start_ns=0,end_ns=100_000_000)]),**kwargs)








