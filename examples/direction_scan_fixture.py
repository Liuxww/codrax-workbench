"""Explicit synthetic state scenarios; no precomputed findings or routing."""
from copy import deepcopy


def with_state_scenario(context, scenario):
    if scenario not in {'unchanged', 'workload', 'mixed'}:
        raise ValueError('unknown synthetic scenario')
    result = deepcopy(context)
    if scenario == 'unchanged':
        return result
    for side in ('target', 'baseline'):
        for index, row in enumerate(result[side]['frames']):
            cost = row['function_cost']
            running, waiting, sleeping, io = .15, .02, .03, .01
            if side == 'target':
                if scenario == 'workload' or index % 3 == 0:
                    running = .65
                elif index % 3 == 1:
                    waiting, sleeping = .25, .3
                else:
                    io = .45
            row.update(running_time=cost*running, runnable_time=cost*waiting,
                       sleep_time=cost*sleeping, io_cost=cost*io, interrupt_sleep_time=0)
    return result
