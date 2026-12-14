"""Numeric variants and prefix families share exclusive CPU-work candidates."""
import hashlib
import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source


def test_numeric_instances_accumulate_after_subtracting_children(tmp_path):
    events=[]
    def event(stamp,body):
        events.append((stamp,'com.example.app-100 (100) [000] .... %.9f: %s\n'%(stamp,body)))
    event(.99,'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    event(.999,'print: B|100|Choreographer#doFrame 0')
    event(1.,'print: E')
    event(1.,'print: B|100|Choreographer#doFrame 1')
    names=[]
    for i,node in enumerate((164,188,214,240,-1)):
        stamp=1.002+i*.006
        name='H:CustomNode:BuildItem [AlbumGridItemNewStyle][self:%d][parent:-1][frameRound:0][reuseId:AlbumGridItemNewStyle][parentCustomNode:-1]'%node
        names.append(name)
        event(stamp,'print: B|100|'+name)
        event(stamp+.001,'print: B|100|ChildWork')
        event(stamp+.002,'print: E')
        event(stamp+.004,'print: E')
    event(1.04,'print: E')
    event(1.05,'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path=tmp_path/'numeric-groups.ftrace'
    path.write_text(''.join(line for _,line in sorted(events,key=lambda row:row[0])),encoding='utf-8')
    source=_source('numeric-groups',path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='aosp'
    config['thresholds']['frame_duration_ms']=33.3
    request=_request(dict(run_id='numeric-groups',config=config,sources=[source],metrics=[],
        local_scopes=[],comparison_context={}),'numeric-groups','numeric-groups',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    analysis=native_unit.execute(request)['analysis']
    finding=analysis['findings'][0]
    primary=finding['primary_conclusion'];detail=primary['function_detail']
    assert primary['status']=='supported'
    assert primary['mechanism']=='function_load'
    assert 'AlbumGridItemNewStyle' in primary['function']
    assert '[self:<number>]' in primary['function']
    assert detail['calls']==5
    assert detail['exclusive_running_ns']==15_000_000
    assert detail['inclusive_running_ns']==20_000_000
    assert set(detail['raw_function_names'])==set(names)
    # Facts still describe separate real nodes with their original marker names.
    raw=[row for row in finding['functions'] if row['name'] in names]
    assert len(raw)==5
    assert all(row['exclusive_running_ns']==3_000_000 for row in raw)
    assert all(row['calls']==1 for row in raw)


@pytest.mark.parametrize('prefix',[None,'Lcom/','lx/'])
def test_paired_numeric_instances_match_before_computing_work_increase(tmp_path,prefix):
    from test_native_frame_difference import pair
    def work(first_node,duration):
        return [(1.002+i*.006,1.002+i*.006+duration,
                 ((prefix+('target' if first_node==164 else 'baseline')+str(i)) if prefix else
                  'CustomNode:BuildItem [AlbumGridItemNewStyle][self:%d][parent:-1]'%(first_node+i)))
                for i in range(5)]
    _,finding=pair(tmp_path,dict(duration=.04,work=work(164,.004)),
                   dict(duration=.03,work=work(900,.002)))
    investigation=finding['comparison']['investigation']
    # The aggregate across different raw names remains measurable. It cannot
    # establish a bilateral, same-function attribution by itself.
    assert not investigation['causes']
    causes=investigation['local_observations']
    cause=next(row for row in causes if (row.get('function')==prefix[:-1].lower() if prefix else
                                      'AlbumGridItemNewStyle' in row.get('function','')))
    assert cause['impact_duration_ns']==10_000_000
    assert cause['baseline_contribution_ns']==10_000_000
    if prefix:assert cause['function']==prefix[:-1].lower()
    else:assert '[self:<number>]' in cause['function']


@pytest.mark.parametrize('names,group',[
    (('BuildItem [self:1]','BuildItem [self:2]'),'BuildItem [self:<number>]'),
    (('Lcom/abc','lCOM/bcd'),'lcom'),(('LX/abc','lx/bcd'),'lx')])
def test_nested_numeric_instances_do_not_double_count_parent_running(tmp_path,names,group):
    from test_native_frame_difference import trace
    path=tmp_path/'nested.ftrace'
    trace(path,duration=.08,work=[(1.005,1.050,names[0]),(1.010,1.030,names[1])])
    source=_source('nested',path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='aosp'
    request=_request(dict(run_id='nested',config=config,sources=[source],metrics=[],
        local_scopes=[],comparison_context={}),'nested','nested',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    finding=native_unit.execute(request)['analysis']['findings'][0]
    detail=finding['primary_conclusion']['function_detail']
    assert detail['name']==group
    assert detail['calls']==2
    assert detail['exclusive_running_ns']==45_000_000
    assert detail['inclusive_running_ns']==65_000_000
    assert set(detail['raw_function_names'])==set(names)
    if group in ('lcom','lx'):assert detail['grouping']=='case-insensitive-prefix/1'
    from perfsage.vnext.legacy_report_adapter import _hypothesis_title,_hypothesis_detail
    primary=finding['primary_conclusion']
    assert _hypothesis_title(primary)==group+'高负载'
    assert _hypothesis_detail(primary)==group+'：排他 Running 45.00 ms，等效大核 45.00 ms（其中 45.000 ms 缺频点未折算），调用 2 次，影响时长 45.00 ms'
    raw=[row for row in finding['functions'] if row['name'] in names]
    assert {row['name']:row['exclusive_running_ns'] for row in raw}=={
        names[0]:25_000_000,names[1]:20_000_000}
