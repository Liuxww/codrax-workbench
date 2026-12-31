"""Object evidence must not create a second attribution or change family totals."""
import pytest
from test_native_frame_difference import pair
from test_native_load_groups import frame


def members(row, side=''):
    return row.get(side+'load_members', []) + row.get(side+'object_members', [])


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_object_evidence_is_side_local_and_keeps_exclusive_accounting(tmp_path, platform):
    prefix = 'H:' if platform == 'harmony' else ''
    names = [prefix+'Texture upload(22) 24x30', prefix+'Texture upload(23) 24x30',
             prefix+'Texture upload(22) 32x64']
    peer = [prefix+'Texture upload(22) 64x72']
    _, finding = pair(tmp_path, frame(platform, names, [9, 6, 2], .08),
                      frame(platform, peer, [3], .04))
    ledger = finding['frame_attribution']
    row, = [f for f in ledger['functions'] if f.get('load_family') == 'texture_upload']
    assert row['calls'] == 3 and row['load_us'] == 17000 and 'load_parts' not in row
    assert sum(ledger['totals_us'].values()) == ledger['duration_us']
    assert {m['name']: m['evidence_object'] for m in members(row)} == dict(
        zip(names, ['24 × 30', '24 × 30', '32 × 64']))
    delta, = [f for f in finding['frame_attribution_difference']['function_changes']
              if f.get('load_family') == 'texture_upload']
    assert [m['name'] for m in members(delta, 'target_')] == [m['name'] for m in members(row)]
    assert [m['evidence_object'] for m in members(delta, 'baseline_')] == ['64 × 72']
    assert delta['delta_us'] == 14000


@pytest.mark.parametrize('platform,names,objects', [
    ('guest', ['Decoding 60x60 bitmap', 'transact[android.view.IWindowSession:5]',
               'VerifyClass com.example.Home', 'JIT compiling void a.b() (kind=Baseline) from /data/app/classes.dex'],
     ['60 × 60', '接口 / 事务码 android.view.IWindowSession:5', '类 com.example.Home',
      '方法 void a.b() (kind=Baseline)']),
    ('aosp', ['doDecode(home.webp) 64x64', 'Lcom/app/Home;', 'animation#action:com.example.Driver@123',
              'dequeueBuffer - VRI[SplashActivity]#0'],
     ['home.webp · 64 × 64', '类 com.app.Home', '动画回调 com.example.Driver', 'Surface VRI[SplashActivity]#0']),
    ('harmony', ['H:StartDecoding imageInfo: [[1]-[resource:///2382366037.png]]|I39',
                 'H:[a92abd207abcdd1,0,0]#C##SYNC handle=175,code=1,desc=*.ICommonEvent|I30',
                 'H:RequestBuffer name: ScreenNode queueId: 7108170874882 queueSize: 4|M0538',
                 'H:TextLayoutAlgorithm::MeasureContent[id:5261][needReCreateParagraph:1][size:0]|I39'],
     ['2382366037.png', '请求 *.ICommonEvent:1', '队列 ScreenNode queueId: 7108170874882', '文本节点 5261']),
    ('harmony', ['H:FFRTex_task|48|I13','H:Builder:BuildLazyItem [2]|I39',
                 'H:Waiting for Acquire Fence 740|I38', 'H:load page: pages/Home|I39'],
     ['任务 ex_task · GID 48','列表项 [2]','Acquire Fence 740', '页面 Home']),
])
def test_project_only_recorded_objects(tmp_path, platform, names, objects):
    _, finding = pair(tmp_path, frame(platform, names, [8]*4, .08),
                      frame(platform, names, [1]*4, .04))
    evidence = {m['name']: m['evidence_object'] for f in finding['frame_attribution']['functions']
                for m in members(f) if 'evidence_object' in m}
    # The trace lexer removes the transport tag before storing call names.
    assert evidence == dict(zip([n.split('|I')[0].split('|M')[0] for n in names], objects))


@pytest.mark.parametrize('platform', ['guest','aosp','harmony'])
def test_no_inferred_service_resource_or_platform(tmp_path, platform):
    names = ['transact[1/1]', 'doDecode', 'inflate', 'notATransaction[android.view.IWindowSession:4]']
    if platform == 'harmony':
        names[0] = 'H:transact[android.view.IWindowSession:5]|I30'
    _, finding = pair(tmp_path, frame(platform, names, [8]*4, .08), frame(platform, names, [1]*4, .04))
    assert not [m for f in finding['frame_attribution']['functions'] for m in members(f) if m.get('evidence_object')]


@pytest.mark.parametrize('platform,marker,identity', [
    ('aosp', 'transact[android.view.IWindowSession:5]', '接口 / 事务码 android.view.IWindowSession:5'),
    ('guest', 'transact[android.os.IServiceManager:4]', '接口 / 事务码 android.os.IServiceManager:4'),
    ('harmony', 'H:Waiting for Acquire Fence 740|I38', 'Acquire Fence 740'),
])
def test_observed_enclosing_wait_is_only_context(tmp_path, platform, marker, identity):
    from test_native_load_groups import worker_frame
    target = worker_frame(platform, ['workerBody'], 3, .08)
    peer = worker_frame(platform, ['workerBody'], 1, .04)
    target['work'] = [(1.003, 1.020, marker)]
    peer['work'] = [(1.003, 1.020, 'otherCall')]
    _, f = pair(tmp_path, target, peer)
    book = f['frame_attribution']
    assert sum(book['totals_us'].values()) == book['duration_us']
    rows = [r for r in book['wait_rows']['sleep'] if r['part'] == 'blocker_load']
    assert rows and rows[0]['wait_objects'] == [
        dict(name=marker.split('|I')[0], evidence_object=identity, calls=1)]
    for row in f['frame_attribution_difference']['wait_rows']['sleep']:
        assert 'baseline_wait_objects' not in row


def test_named_holder_and_codec_preserve_point_arguments(tmp_path):
    names = ['RV OnBindView[com.example.FeedViewHolder]', 'LayoutInflater#inflate(card.xml)',
             'MediaCodec::configure(c2.android.avc.decoder) 1920x1080']
    _, finding = pair(tmp_path, frame('guest', names, [7]*3, .08), frame('guest', names, [1]*3, .04))
    evidence = {m['name']: m['evidence_object'] for f in finding['frame_attribution']['functions']
                for m in members(f) if 'evidence_object' in m}
    assert evidence == dict(zip(names, ['列表项 com.example.FeedViewHolder', '布局 card.xml',
                                       'c2.android.avc.decoder · 1920 × 1080']))


def test_worker_pool_retains_both_task_objects_and_single_group(tmp_path):
    from test_native_business_workers import workers
    from test_native_frame_difference import _native
    paths = tmp_path/'target.ftrace', tmp_path/'baseline.ftrace'
    for path, duration, load in zip(paths, (.08, .03), (3, 1)):
        workers(path, 'harmony', duration, [('Name-1', 4, load, 0, 100), ('Name-2', 4, load, 0, 100)])
        data = path.read_text(encoding='utf8').replace('Lcom/app/Request;', 'H:FFRTex_task|48', 1)
        path.write_text(data.replace('Lcom/app/Request;', 'H:FFRTex_task|49'), encoding='utf8')
    result = _native(tmp_path, *paths, config_overrides={'frame_platform':'harmony'})
    f = next(x for x in result['findings'] if x.get('side')=='target' and x['metric_kind']=='jank')
    pool, = f['frame_attribution']['wait_rows']['sleep']
    assert len(pool['members']) == 2
    group, = pool['functions']
    assert group['load_us'] == 6000
    assert {m['call_details'][0][1]:m['evidence_object'] for m in group['object_members']} == {
        200:'任务 ex_task · GID 48', 201:'任务 ex_task · GID 49'}
