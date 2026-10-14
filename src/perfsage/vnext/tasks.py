"""Public task operations; existing window API remains backwards compatible."""
from .window_tasks import (submit_trace_task, submit_window_task, submit_startup_task,submit_source_plan,
    execute_window_task as execute_task, window_task_status as task_status,
    cancel_window_task as cancel_task, lookup_window_task as lookup_task)


def task_progress(workspace,run_id):
    """Bounded read of engine telemetry, never the analytical result payload."""
    import json
    from pathlib import Path
    root=Path(workspace).resolve()
    for run in (root/'e'/run_id,root/run_id):
        path=run/'events.jsonl'
        try:
            with path.open('rb') as stream:
                stream.seek(0,2);size=stream.tell();stream.seek(max(0,size-65536))
                lines=stream.read(65536).splitlines()
            for line in reversed(lines):
                try:row=json.loads(line)
                except (ValueError,UnicodeError):continue
                if isinstance(row,dict) and row.get('stage'):
                    return {key:row[key] for key in ('stage','finished','total','unit','timestamp',
                        'current_file','in_flight','queued','wait_elapsed_s') if key in row}
        except OSError:continue
    return {}
