"""Transport saved learning samples; grouping, counts and hashes belong to C++."""
from collections import Counter
from .analysis.report_kernel import _call
from .native_unit import NativeUnitRejected

TRANSPORT = 'native-marker-learning-batches/1'


def prepared_batches(value):
    """Restore the native batch representation; never recount or rehash it."""
    if not isinstance(value, dict) or value.get('schema') != TRANSPORT or not isinstance(value.get('batches'), list):
        raise NativeUnitRejected('invalid native marker learning transport')
    return [(row['digest'], row['app'], row['role'], Counter(row['counts']))
            for row in value['batches']]


def _frame(frame, names):
    return [frame.get('trace_path_id'), frame.get('thread_id'),
            frame.get('_vnext_start_ns', frame['kernel_time']), list(names)]


def _prepare(batches):
    if not batches:
        return []
    return [(row['digest'], row['app'], row['role'], Counter(row['counts']))
            for row in _call('marker_statistics', batches=batches)['rows']]


def prepare(frames):
    batches = []
    for frame in frames:
        app = str(frame.get('app_name') or frame.get('process_name') or '')
        for role, field in (('main', '_behavior_profile'), ('render', '_render_behavior_profile')):
            if field in frame:
                batches.append([0, app, role, [_frame(frame, frame[field])]])
    return _prepare(batches)


def prepare_profiles(profiles):
    batches = []
    for batch, profile in enumerate(profiles):
        role = profile.get('role')
        if role not in ('main', 'render'):
            raise NativeUnitRejected('invalid native marker profile role')
        # Native profiles already group one app/role; preserve that batch boundary.
        # Empty app names retain the original per-frame process-name fallback.
        if profile['app']:
            batches.append([batch, str(profile['app']), role,
                            [_frame(frame, frame['names']) for frame in profile['frames']]])
        else:
            batches.extend([batch, str(frame.get('process_name') or ''), role,
                            [_frame(frame, frame['names'])]] for frame in profile['frames'])
    return _prepare(batches)
