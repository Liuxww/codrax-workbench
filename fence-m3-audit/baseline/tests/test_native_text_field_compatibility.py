"""Text event compatibility through the real complete-unit C++ ABI."""
import pytest

from test_native_unit_sources_production import TRACE, execute


def with_event(kind, body):
    lines = TRACE.splitlines(keepends=True)
    lines.insert(2, 'com.demo.app-10 ( 10) [000] .... 1.001500000: %s: %s\n' % (kind, body))
    return ''.join(lines)


@pytest.mark.parametrize('kind,body', [
    ('binder_set_priority', 'proc=10 thread=10 old=79 => new=120 desired=120'),
    ('binder_set_priority', 'proc=10 thread=10 old=79\t=>\tnew=120 desired=120'),
    ('binder_set_priority', 'proc = 10 thread =10 old=79 => new = 120 desired =120'),
    ('f2fs_write_begin', 'dev = (259,72), ino = 189510, pos = 0, len = 4096, flags = 0'),
    ('f2fs_write_end', 'dev\t=\t(259,72), ino = 189510, pos = 0, len = 4096, copied = 4096'),
    ('print_phase_delta', 'pmu_delta[8]: comm=demo pid=10 delta_exec=1904687 '
     'event_id=0x11 delta=634265 event_id=0x8 delta=134563 '
     'event_id=0x17 delta=8943 event_id=0x2a delta=0 total_inst=103322664339'),
    ('print_phase_delta', 'pmu_delta[8]: comm="demo => app" pid=10 '
     'event_id=0x11 delta=1 event_id=0x11 delta=2'),
])
def test_vendor_event_does_not_change_measured_frame(tmp_path, kind, body):
    plain = tmp_path / 'plain'; plain.mkdir()
    extra = tmp_path / 'extra'; extra.mkdir()
    expected = execute(plain)['analysis']
    actual = execute(extra, with_event(kind, body))['analysis']
    assert actual['status'] == 'succeeded'
    assert actual['sources'][0]['status'] == 'observed'
    assert actual['coverage']['failed'] == 0
    assert actual['coverage']['target_jank_frames'] == expected['coverage']['target_jank_frames']
    left, right = actual['findings'][0], expected['findings'][0]
    assert left['states_ns'] == right['states_ns']
    for field in ('mechanism', 'status', 'function', 'candidate_impact_ns'):
        assert left['primary_conclusion'].get(field) == right['primary_conclusion'].get(field)
    assert [(r['name'], r['running_ns']) for r in left['functions']] == [
        (r['name'], r['running_ns']) for r in right['functions']]
    assert actual['coverage']['explained_target_frames'] == expected['coverage']['explained_target_frames']


@pytest.mark.parametrize('kind,body,error', [
    ('sched_wakeup', 'pid=10 pid=20 prio=120 target_cpu=0', 'duplicate text trace field: pid'),
    ('unrecognized_event', 'event_id=1 event_id=2', 'duplicate text trace field: event_id'),
    ('print_phase_delta', 'pid=10 pid=20 event_id=1 delta=2', 'duplicate text trace field: pid'),
    ('print_phase_delta', 'pid = 10 pid = 20 event_id=1 delta=2', 'duplicate text trace field: pid'),
    ('print_phase_delta', 'event_id=1 delta="unterminated', 'unterminated quoted text trace field'),
    ('binder_set_priority', 'proc=10 old=79 =120 new=120', 'malformed text trace field name'),
    ('binder_set_priority', 'proc=10 old=79 =>new=120', 'malformed text trace field name'),
])
def test_compatibility_does_not_silence_damaged_scalar_fields(tmp_path, kind, body, error):
    result = execute(tmp_path, with_event(kind, body))['analysis']
    assert result['status'] == 'failed'
    assert result['sources'][0]['status'] == 'failed'
    assert error in result['sources'][0]['error']
    assert result['coverage']['failed'] == 1
    assert not result['findings']
