from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from perfsage.vnext import operation_issue_scan as scan
from perfsage.vnext.operation_graph import _heading_issue


def _frame(side,sid):
    return dict(side=side,source_id=sid,execution='1',thread_id=100,vsync=42,platform='aosp',
        metric_kind='jank' if side=='target' else 'normal',start_ns=1000000000,end_ns=1100000000,
        measurements=[dict(root_cause_id='art_runtime_lock',thread_id=100,evidence='Table lock',
                           recorded_impact='8.000 ms')])


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('mode',['zero','hit','missing','loss'])
def test_independent_scan_all_windows(monkeypatch,platform,mode):
    saved={s:dict(_frame('target' if s=='t' else 'baseline',s),platform=platform) for s in 'tab'}
    def measure(inputs,app,windows,check):
        result={}
        for sid,queries in windows.items():
            if sid=='b' and mode=='missing':
                continue
            query,=queries
            lock,point=query['frames']
            assert bool(lock['lock_scan'])==(platform!='harmony')
            assert point['issue_scan'] and point['scan_functions']==['draw']
            present=sid=='t' or sid=='b' and mode=='hit'
            hits=[dict(group=['art_runtime_lock','Table lock'],start_ns=2,end_ns=8000002,
                       thread_id=101 if sid=='t' else 202,owner_source='contention_payload')] if present and lock['lock_scan'] else []
            metrics={name:1000000 if present else 0 for name in scan._METRICS.values()}
            samples=[dict(scheduler=dict(covered_ns=100000000),lock_scan_complete=True,lock_hits=hits),
                     dict(points=dict(draw=dict(scan_complete=True,**metrics)))]
            result[sid]={query['id']:dict(frames=samples)}
        return result,{sid:dict(trace_integrity=dict(status='loss_observed' if sid=='b' and mode=='loss' else 'ok'))
                       for sid in windows}
    monkeypatch.setattr(scan,'_measure_windows',measure)
    rows=scan.issue_tool(None,'app',saved,{},lambda k,f:f,lambda:None)(['draw'])['results']
    added={f['category'] for f in rows if f['verdict']=='new'}
    expected=set(scan._METRICS) | ({'锁阻塞'} if platform!='harmony' else set())
    assert added==(expected if mode=='zero' else set())
    if platform!='harmony':
        lock,=[f for f in rows if f['category']=='锁阻塞']
        assert lock['verdict']=={'zero':'new','hit':'present','loss':'unknown','missing':'unknown'}[mode]
    assert not scan.issue_tool(None,'app',saved,{'1':dict(application_mismatch=True)},lambda k,f:f,lambda:None)([])['results']


def test_new_heading():
    assert not _heading_issue('锁竞争（Table lock）相比基线新增，涉及 2 个丢帧','new',dict(count=2))
    for title in ['新增丢帧，涉及 2 个丢帧','仅目标侧，涉及 2 个丢帧','相比基线新增，涉及 4 个丢帧']:
        assert _heading_issue(title,'new',dict(count=2))


def test_reconcile_mixed_group_requires_all_sites_and_unnamed_wait():
    from perfsage.vnext.operation_graph import _reconcile_lock_sites

    scan_row=dict(scope='operation_issue_scan',category='锁阻塞',point='Table lock',metric='art_runtime_lock',
                  verdict='new',baseline_complete=True,observed_jank=[1,2],target_jank=[1],examples=[])
    samples=[dict(vsync=2,thread_id=7,sites=[dict(kind='art_runtime_lock',evidence='Table lock')]),
             dict(vsync=3,thread_id=7,sites=[],observation='other')]
    facts={'old':dict(saved_lock_samples=samples),'scan':scan_row,
           'site':dict(side='target',family='lock',vsync=2,thread_id=7,observation_id='obs',
                       detail=dict(lock_group=['art_runtime_lock','Table lock'],wait_ns=2000000,
                                   owner_source='contention_payload'))}
    assert not _reconcile_lock_sites(facts)
    facts['other']=dict(side='target',thread_id=7,vsync=3,saved_sleep_dependency=dict(blocker_tid=9),evidence='other')
    assert _reconcile_lock_sites(facts)=={'old'}
    assert scan_row['target_jank']==[1,2] and len(scan_row['examples'])==1
    facts['site']['detail']['lock_group'][1]='Different lock'
    assert not _reconcile_lock_sites(facts)


def test_native_scan(tmp_path):
    from test_native_small_lock_wait import wait_trace
    from test_native_parallel_1_sources_scopes import _config
    sources={}
    frames={}
    name='Lock contention on Table lock (owner tid: 200)'
    for side in ('target','baseline'):
        folder=tmp_path/side
        folder.mkdir()
        path=wait_trace(folder,'text_ftrace',8)
        marker=name if side=='target' else 'another call'
        path.write_text(path.read_text(encoding='utf8').replace('monitor contention with owner Worker (200)',marker),
                        encoding='utf8')
        sources[side]=dict(source_id=side,path=str(path),platform='aosp',format='text_ftrace')
        frames[side]=_frame(side,side)
    inputs=SimpleNamespace(configuration=dict(_config(),frame_platform='aosp'),borrow=lambda ids,check:nullcontext(sources))
    rows=scan.issue_tool(inputs,'com.example.app',frames,{},lambda k,f:f,lambda:None)([name])['results']
    row,=[f for f in rows if f['category']=='锁阻塞']
    assert row['point']=='Table lock' and row['verdict']=='new' and row['baseline_complete']
    assert row['examples'][0]['duration']=='8.000 ms'
    assert any(f['metric']=='sleep_ns' and f['verdict']=='new' for f in rows)
