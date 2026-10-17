import random
import pytest
from perfsage.analysis.decision_kernel import supports




@pytest.fixture(autouse=True)
def native_pair():
    if not supports('perfsage_decide_pairs'):pytest.skip('pair decision unavailable')
    from perfsage.interval_ops import native_library
    from perfsage.analysis.decision_kernel import _bound
    if _bound(native_library(),'perfsage_pair_decision_abi',())()!=2:pytest.skip('raw candidate ABI unavailable')












