"""Raw synthetic events/frames, with separate event counters and elapsed jitter."""
import random


def build_inputs():
    rng = random.Random(17)
    result = {}
    for side in ('target', 'baseline'):
        frames, events = [], []
        for trial in ('trial-1', 'trial-2'):
            for op in (1, 2):
                common = dict(app_name='DemoApp', test_scene_name='OpenAndScroll',
                              test_scene_trial_id=trial, operation_ordinal=op)
                origin = op * 10000000 + (100000000 if side == 'baseline' else 0)
                sequence = [(0, 'click'), (300000, 'swipe'), (700000, 'click')]
                for timestamp, kind in sequence:
                    events.append(dict(common, thread_name='demo.app', status='input', type=kind,
                                       timestamp=origin + timestamp))
                    for index in range(5):
                        frames.append(dict(common, process_name='demo.app',
                            trace_path_id='%s-%s-%d' % (side, trial, op),
                            function_name='%s-%s-%d-%d-%d' % (side, trial, op, timestamp, index),
                            kernel_time=origin + timestamp + 10000 + index * 16667 + rng.randint(-1500, 1500),
                            function_cost=120 if side == 'target' and index == 3 else 12,
                            is_display=True))
                # Another thread's input must not shift application event ordinals.
                events.append(dict(common, thread_name='unrelated.worker', status='input', type='click',
                                   timestamp=origin + 2000))
        rng.shuffle(frames)
        rng.shuffle(events)
        result[side] = dict(frames=frames, events=events)
    return result
