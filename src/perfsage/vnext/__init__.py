"""PerfSage vNext: isolated, deterministic batch performance analysis."""

ENGINE_VERSION = "vnext-r5/1"
REPORT_VERSION = "vnext-report/1"
from ..output_branding import report_path


def run(inputs, workspace="outputs/vnext", **options):
    """Stable Python convenience entry: import, analyze and render one run."""
    from .engine import create_run, analyze_run
    run_dir=create_run(inputs,workspace,**options)
    result=analyze_run(run_dir)
    return {"run_dir":str(run_dir),"status":result["status"],"report":str(report_path(run_dir))}


def resume(run_dir, **options):
    from .engine import analyze_run
    return analyze_run(run_dir,resume=True,**options)


def cancel(run_dir, reason="user_requested"):
    """Request cooperative cancellation; ``resume`` clears the request."""
    from .engine import request_cancel
    return request_cancel(run_dir,reason)


def continue_analysis(run_dir, **options):
    """Add investigation budget to saved partial graph queries."""
    from .engine import continue_investigation
    return continue_investigation(run_dir,**options)


def revise(run_dir, constraints, **options):
    """Create a new constraint revision without mutating the prior run."""
    from .engine import revise_run, analyze_run
    revised=revise_run(run_dir,constraints,**options)
    result=analyze_run(revised)
    return {"run_dir":str(revised),"status":result["status"],"report":str(report_path(revised))}


def verify(workspace="outputs/vnext-verification", workers=2):
    """Verify that the installed deployment can complete the full smoke flow."""
    from .verification import verify as _verify
    return _verify(workspace,workers)
