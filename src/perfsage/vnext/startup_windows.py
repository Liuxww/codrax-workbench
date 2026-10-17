"""Excel/input orchestration for the shared native startup planner."""
from .window_inputs import read_windows


def run_startup_workbook(workbook_path, workspace, *, download_workers=4,
                         trace_workers=2, config_path=None, app_name=None, trace_root=None):
    """Run the existing startup analyzer on Trace-confirmed Excel launches."""
    return run_startup_rows(read_windows(workbook_path,default_application=app_name,trace_root=trace_root),
        workspace,download_workers=download_workers,trace_workers=trace_workers,config_path=config_path)

def run_startup_rows(input_rows, workspace, *, download_workers=4,trace_workers=2,config_path=None,analysis_config=None,
                     completed_records=None,on_record=None,cancelled=lambda:False,publication_guard=None,on_progress=None):
    """Compatibility entry: input rows to one native unit, no Python discovery."""
    from contextlib import nullcontext
    from .configuration import load_configuration
    from .native_execution import run_rows
    from perfsage.output_branding import report_path
    config=dict(analysis_config) if analysis_config is not None else load_configuration(config_path)
    run_rows(input_rows,workspace,kind='startup',configuration=config,workers=trace_workers,
        cancelled=cancelled,publication_guard=publication_guard or nullcontext,
        completed_records=completed_records,on_record=on_record,on_progress=on_progress,
        download_workers=download_workers)
    return report_path(workspace)
