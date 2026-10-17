"""Actual native scope planning and shared Fence consumers, no Python decisions."""
import hashlib
import pytest
from test_native_parallel_1_sources_scopes import _source, _execute
from test_reverse_fence_chain import fixture
from perfsage.analysis.fence_chain import resolve
from perfsage.analysis.public_mechanisms import transaction_members


def trace(path, index=6, selection=None, envelope=False, extra=()):
    rows=[]
    def marker(a,b,tid,name,pid=None):
        pid=pid or tid
        comm='com.example.harmony' if pid==100 else 'render_service'
        if envelope:
            name='H:[a,b,c]#'+name+'|I62|custom=value'
        for stamp,body in ((a,f'B|{pid}|{name}'),(b,'E')):
            rows.append((stamp,f'{comm}-{tid} ({pid}) [000] .... {stamp:.9f}: print: {body}\n'))
    marker(1,1.1,100,'ReceiveVsync name:WM_main now:777 vsyncId:42')
    marker(1.02,1.03,100,f'MarshRSTransactionData cmdCount:4, transactionFlag:[100,{index}], timestamp:777')
    marker(1.04,1.05,100,'MarshRSTransactionData cmdCount:4, transactionFlag:[100,7], timestamp:777')
    marker(1.11,1.2,300,'RSMainThread::DoComposition')
    marker(1.12,1.13,300,'RSMainThread::ProcessCommandUni '+(selection or f' [100,{index}] cache (100,7)'))
    for a,b,tid,name in extra:
        marker(a,b,tid,name,100 if tid in (100,101) else 300)
    rows.append((.99,'com.example.harmony-100 (100) [000] .... 0.990000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120\n'))
    rows.append((1.101,'com.example.harmony-100 (100) [000] .... 1.101000000: sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120\n'))
    path.write_text(''.join(row for _,row in sorted(rows,key=lambda item:item[0])),encoding='utf8')
    return path


def analyze(tmp_path,path):
    source=_source('tx',path,platform='harmony',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    result=_execute(tmp_path,[source])['analysis']
    assert result['findings'], 'common native root engine must still investigate the app frame'
    return result['metrics'][0]['scope']


@pytest.mark.parametrize('index',[6,2**63+13,2**64-1])
@pytest.mark.parametrize('envelope',[False,True])
def test_full_unsigned_index_multiple_transactions_and_hitrace(tmp_path,index,envelope):
    scope=analyze(tmp_path,trace(tmp_path/'tx.ftrace',index=index,envelope=envelope))
    assert scope['transaction_flag']==[100,index]
    assert scope['rs_association']=='transaction_flag_exact'
    associations=scope['transaction_associations']
    assert [r['transaction_flag'] for r in associations]==[[100,index],[100,7]]
    assert [r['selection_status'] for r in associations]==['ordered_selection_observed','deferred_selection_observed']
    assert all(r['execution_claim'] is False and r['presentation_claim'] is False for r in associations)
    assert scope['rs_frame_start_ns']==1_110_000_000


@pytest.mark.parametrize('selection,status',[
    ('cache [100,6]','deferred_selection_observed'),
    ('cache (100,6)','deferred_selection_observed'),
    ('skip to[100,6]','index_skip_observed'),
    ('[100,6] [broken]','selection_unresolved'),
])
def test_deferred_skip_and_bad_batches_are_not_ordinary_selection(tmp_path,selection,status):
    scope=analyze(tmp_path,trace(tmp_path/'tx.ftrace',selection=selection))
    assert scope['rs_association']=='transaction_submitted_rs_unconfirmed'
    assert scope['transaction_associations'][0]['selection_status']==status
    assert 'rs_command_start_ns' not in scope


def test_transaction_generation_does_not_attach_later_reused_identity(tmp_path):
    # The next same-identity submission happens after the old frame and before
    # the RS command. It must not create a responsibility edge for the old frame.
    path=trace(tmp_path/'reused.ftrace',extra=[(1.105,1.106,100,
        'MarshRSTransactionData cmdCount:1, transactionFlag:[100,6], timestamp:888')])
    scope=analyze(tmp_path,path)
    assert scope['transaction_associations'][0]['selection_status']=='selection_unresolved'
    assert scope['rs_association']=='transaction_submitted_rs_unconfirmed'


def test_transaction_beginning_at_frame_end_is_not_a_member(tmp_path):
    path=trace(tmp_path/'endpoint.ftrace',extra=[(1.1,1.101,100,
        'MarshRSTransactionData cmdCount:1, transactionFlag:[100,8], timestamp:777')])
    scope=analyze(tmp_path,path)
    assert [r['transaction_flag'][1] for r in scope['transaction_associations']]==[6,7]


@pytest.mark.parametrize('suffix',['cache [10,6]','cache (10,6)','skip to[10,6]','[10,6] [bad]'])
def test_fence_and_compatibility_export_share_selection_semantics(suffix):
    raw=fixture('harmony')
    raw['functions']['30'][1]['name']='H:RSMainThread::ProcessCommandUni '+suffix
    assert not resolve(raw,220,231,'harmony')['chains']
    members=transaction_members([raw['functions']['30'][1]['name']])
    assert not members[0]['members']


@pytest.mark.parametrize('platform',['guest','harmony'])
def test_fence_hitrace_envelopes_preserve_existing_pipeline(platform):
    raw=fixture(platform)
    for group in raw['functions'].values():
        for call in group:
            name=call['name'][2:] if call['name'].startswith('H:') else call['name']
            call['name']='H:[a,b,c]#'+name+'|I62|custom=value'
    chains=resolve(raw,220,231,platform)['chains']
    assert len(chains)==1 and str(chains[0]['application']['frame_id'])=='45'


def test_full_unsigned_transaction_fence_and_oversized_unrelated_marker():
    raw=fixture('harmony')
    for tid in ('10','30'):
        raw['functions'][tid][1]['name']=raw['functions'][tid][1]['name'].replace('[10,6]',f'[10,{2**64-1}]')
    raw['functions']['31'].append(dict(id=999,name='H:Render vsyncId:999999999999999999999999999999',start_ns=201,end_ns=202))
    assert resolve(raw,220,231,'harmony')['chains'][0]['application']['frame_id']=='45'
