"""Whole-scope C++ execution is a substitute for the shared domain pipeline."""
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace

import pytest
from perfsage.analysis import core, rules
from perfsage.analysis.decision_kernel import supports
from perfsage.analysis.decision_models import StateDecision, StateEvidence


def require_core():
    if not supports('perfsage_analyze_function_scope'):
        pytest.skip('whole-scope core not installed')



def test_packet_is_read_only_and_concurrent_results_are_independent():
    require_core()
    rows = [dict(id=1,parent_id=None,name='函数',start_ns=0,end_ns=30_000_000,
                 states_ns={'running':25_000_000},complete=True)]
    packet = core.prepare_function_scope(rows,[],{},30_000_000,{})
    assert all(not column.flags.writeable for column in (packet.calls,packet.scheduler,packet.ranks,packet.deltas))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(core.execute_function_scope,[packet]*32))
    assert all(result.leaves == results[0].leaves for result in results)
    assert results[0].leaves[0]['running_ns'] == 25_000_000
    assert rows[0]['states_ns']['running'] == 25_000_000
    with pytest.raises(ValueError, match='packet column'):
        core.execute_function_scope(replace(packet,calls=packet.calls[:,:-1].copy()))


def test_empty_scope_and_unsupported_facts():
    require_core()
    assert core.analyze_function_scope([],[],{},1,{}).leaves == []
    assert core.analyze_function_scope([dict(id=1,name='missing',complete=True)],[],{},1,{}) is None
    row = dict(id=1,name='large',start_ns=0,end_ns=10**18,complete=True,states_ns={'running':10**18})
    assert core.analyze_function_scope([row],[],{},10**18,{}) is None
