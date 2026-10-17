"""Actual C++ Bionic owner-chain entry, not marker recognition alone."""
from copy import deepcopy
import pytest
from perfsage.analysis.public_lifecycle import Source,context
from perfsage.evolution.applicability import CapabilityBinding
from perfsage.interval_ops import native_library
from test_lock_wait_chain import raw_lock, MS

MARKER='Contending for pthread mutex owned by tid: 20'


def bound_raw():
    raw=raw_lock();raw['functions']['10'][0]['name']=MARKER
    raw['_evolution_binding']=CapabilityBinding('fixture-bionic','bionic_pi_owner_wait_chain_v1',
        native_library()._codrax_artifact_digest,True,'fixture_exact_component_and_capture',1)
    return raw


def source(raw):return Source(raw,capability_binding=raw['_evolution_binding'])


@pytest.mark.parametrize('invalid',['generic','zero','overflow','trailing','wrong_waker','no_wake','no_lifetime',
                                   'owner_reused','running','wrong_process','incomplete','art','ffrt_gid'])
def test_counterexample_never_invents_pthread_owner_dependency(invalid):
    raw=bound_raw();row=raw['functions']['10'][0]
    if invalid=='generic':row['name']='Contending for pthread mutex'
    elif invalid=='zero':row['name']=MARKER[:-2]+'0'
    elif invalid=='overflow':row['name']=MARKER[:-2]+'18446744073709551615'
    elif invalid=='trailing':row['name']=MARKER+' extra'
    elif invalid=='wrong_waker':raw['wakes']['10'][0]['waker_tid']=30
    elif invalid=='no_wake':raw['wakes']={}
    elif invalid=='no_lifetime':raw['thread_lifecycles'].pop('20')
    elif invalid=='owner_reused':raw['thread_lifecycles']['20']=[dict(start_ns=0,end_ns=MS,incarnation=1),dict(start_ns=MS,end_ns=None,incarnation=2)]
    elif invalid=='running':raw['states']['10'][0][2]='running'
    elif invalid=='wrong_process':raw['thread_process_ids']['20']=200
    elif invalid=='incomplete':row['complete']=False
    elif invalid=='art':row['name']='Lock contention on A lock (owner tid: 20)'
    else:row['name']='FFBKmtx|20'
    assert not source(raw).query(10,0,20*MS)['records']


def test_version_gate_default_and_art_package_cannot_enable_bionic():
    raw=bound_raw()
    assert not Source(raw).query(10,0,20*MS)['records']
    art=CapabilityBinding('art','art_lock_owner_wait_chain_v1',native_library()._codrax_artifact_digest,True,'fixture',1)
    assert not Source(raw,capability_binding=art).query(10,0,20*MS)['records']
    invalid=CapabilityBinding('bionic','bionic_pi_owner_wait_chain_v1',native_library()._codrax_artifact_digest,False,'unmapped_version',1)
    assert not Source(raw,capability_binding=invalid).query(10,0,20*MS)['records']


def test_pthread_scope_and_budget_remain_bounded():
    raw=bound_raw();before=deepcopy(raw['states']);s=source(raw)
    record=s.query(10,3*MS,7*MS)['records'][0]
    assert (record['start_ns'],record['end_ns'])==(3*MS,7*MS)
    assert not s.query(10,20*MS,21*MS)['records']
    assert not s.query(10,0,20*MS,limit=0)['records']
    assert raw['states']==before
