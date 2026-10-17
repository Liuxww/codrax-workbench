

def frame(name, start, cost, running=2, runnable=1, display=True):
    return {
        "trace_path_id": "trace", "function_name": name, "kernel_time": start,
        "function_cost": cost, "is_display": display,
        "running_time": running, "runnable_time": runnable, "sleep_time": 0,
        "interrupt_sleep_time": 0, "io_cost": 0, "rt_running_time": 1,
        "rt_runnable_time": 0, "rt_sleep_time": 0, "rt_interrupt_sleep_time": 0,
    }












