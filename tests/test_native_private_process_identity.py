"""Exercise private process identity at the actual native boundary."""
import pytest

from perfsage import native_unit
from perfsage.vnext.frame_card_records import prepare
from test_native_cleanup_matching_sync import execute, match_for
from test_operation_frame_owner import producer, owner
from test_native_frame_matching_m02 import actual_m02_candidate, isolated_marker_history
from test_operation_timeline import scan


HOST = 'com.example.app'
PROCESS = HOST + ':renderer'
COMM = PROCESS[-15:]


@pytest.mark.parametrize('platform', ['android', 'guest', 'harmony'])
def test_private_process_witnesses_are_scoped(tmp_path, platform):
    def resolve(*names, comm=COMM):
        return scan(tmp_path, [(i*4+2, 30, 30, name) for i, name in enumerate(names)],
                    application=comm, platform=platform, owners={platform: 20})['resolved_application']

    prefix = 'H:[Window]startSceneFromIcon bundleName:' if platform == 'harmony' else 'launching: '
    assert resolve(prefix + HOST) == PROCESS
    assert resolve(prefix + HOST, prefix + 'org.example.app') == ''
    assert resolve(prefix + HOST, prefix + HOST) == PROCESS
    assert resolve('performResume:' + HOST + '.Home', 'bindApplication') == COMM
    assert resolve(prefix + HOST, comm=COMM[1:]) == COMM[1:]
    assert resolve(prefix + HOST, comm='a:1234567890123') == 'a:1234567890123'
    assert resolve(prefix + HOST, comm=HOST) == HOST
    if platform != 'harmony':
        assert resolve('startProcess:' + PROCESS) == PROCESS
        assert resolve('startProcess:' + HOST + ':other') == COMM
        assert resolve('startProcess:' + PROCESS, 'startProcess:org.example.app:renderer') == ''
        assert resolve('startProcess:' + PROCESS, comm=HOST) == HOST
        assert resolve('H:[Window]startSceneFromIcon bundleName:' + HOST) == COMM
    else:
        assert resolve('startProcess:' + PROCESS) == COMM


@pytest.mark.parametrize('platform', ['android', 'guest', 'harmony'])
def test_broadcast_process_uses_caller_pid_and_layer(tmp_path, platform):
    from perfsage.vnext.operation_timeline import read_timeline

    def resolve(subject=100, host=HOST, emitter=30, layer=platform, origin=0):
        path = tmp_path / 'caller.ftrace'
        marker = f'Broadcast dispatched from {host} ({subject}:{PROCESS}/u0a123) test'
        path.write_text(''.join(
            f' system_server-{emitter} ( {emitter}) [000] .... 1.00000{stamp}: '
            f'tracing_mark_write: {code}|{emitter}|{marker}|123\n'
            for stamp, code in [(2, 'S'), (4, 'F')]), 'utf8')
        row = read_timeline(dict(path=str(path), format='text_ftrace', source_id='caller', platform=platform),
                            {}, application=COMM, marker_pids={layer: 100}, drawing_tid=100,
                            origin_ns=1_000_000_000 + origin, operation_end_ns=1_000_100_000,
                            observation_ns=(1_000_000_000, 1_000_100_000))
        return row['resolved_application']

    assert resolve() == (COMM if platform == 'harmony' else PROCESS)
    assert resolve(subject=101) == COMM
    assert resolve(host='other.example.app') == COMM
    assert resolve(emitter=100) == COMM
    assert resolve(origin=5000) == COMM
    if platform == 'guest':
        assert resolve(layer='host') == COMM


def test_private_process_catalogue_is_not_a_parent_alias():
    def names(*apps):
        return native_unit.execute(dict(schema='native-operation-applications/1',
            keys=[dict(group='case', app=name) for name in apps]))['names']
    assert names(COMM, PROCESS, HOST) == [PROCESS, PROCESS, HOST]
    assert names(COMM, PROCESS, 'org.example.app:renderer')[0] == ''
    assert names(COMM, HOST, HOST + ':other')[0] == COMM
    assert names('123456789012345', HOST + ':123456789012345')[0] == '123456789012345'


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('baseline', [PROCESS, HOST, HOST + ':other', PROCESS + '1'])
def test_private_process_replay_and_matching_share_the_same_owner(tmp_path, platform, baseline):
    family = 'harmony' if platform == 'harmony' else 'aosp'
    out = execute(tmp_path, producer(COMM, platform=family), producer(baseline, 300, family),
                  application_name=HOST, selected_platform=platform, frame_cards=True)
    assert owner(out)['application'] == PROCESS
    _, match, reference = match_for(out, 101)
    analysis = prepare(out, dict(run_id='matching-sync'))['analysis']
    lanes = analysis['operation_alignment']
    if baseline == PROCESS:
        assert match['correspondence_use'] == 'matched'
        assert reference['thread_id'] == 300
        lane, = lanes
        for side, tid in [('target', 100), ('baseline', 300)]:
            assert lane[side]['application'] == PROCESS
            assert lane[side]['thread_id'] == tid
            assert lane[side]['frames'] == 4
    else:
        assert not reference
        assert all('target' not in lane or 'baseline' not in lane for lane in lanes)
    rows = analysis['user_operation_replays']
    target = next(r for r in rows if r['side'] == 'target')
    assert target['application_identity']['name'] == PROCESS
    assert target['application_identity']['observed'] == COMM
    assert target['thread_id'] == 100
    assert target['app_name'] == HOST
    assert next(r for r in rows if r['side'] == 'baseline')['application_identity']['name'] == baseline


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_declared_parent_cannot_override_a_collision(tmp_path, platform):
    family = 'harmony' if platform == 'harmony' else 'aosp'
    marker = ('H:[Window]startSceneFromIcon bundleName:org.example.app' if family == 'harmony'
              else 'startProcess:org.example.app:renderer')
    out = execute(tmp_path, producer(COMM, platform=family), producer(PROCESS, 300, family),
                  application_name=HOST, selected_platform=platform, frame_cards=True,
                  target_calls=[(100, marker, .95, .96)])
    assert owner(out)['status'] == 'ambiguous_suffix'
    assert not match_for(out, 101)[2]
    rows = prepare(out, dict(run_id='matching-sync'))['analysis']['user_operation_replays']
    identity = next(r['application_identity'] for r in rows if r['side'] == 'target')
    assert not identity['name']
    assert identity['basis'] == 'conflict'


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_framework_only_private_process_does_not_split_the_matching_group(tmp_path, platform):
    family = 'harmony' if platform == 'harmony' else 'aosp'
    marker = ('H:[Window]startSceneFromIcon bundleName:' + HOST if family == 'harmony'
              else 'startProcess:' + PROCESS)
    out = execute(tmp_path, producer(COMM, platform=family), producer(PROCESS, 300, family),
                  application_name='', selected_platform=platform, frame_cards=True,
                  target_calls=[(100, marker, .95, .96)])
    assert owner(out)['application'] == PROCESS
    assert match_for(out, 101)[1]['correspondence_use'] == 'matched'
    rows = out['analysis']['user_operation_replays']
    identity = next(r['application_identity'] for r in rows if r['side'] == 'target')
    assert identity == dict(name=PROCESS, observed=COMM, basis='framework_suffix')
