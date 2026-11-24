"""Resolve native IO identities against run-scoped prepared input maps.

Plans and result validation stay native. No budget admission, executable
dispatch, per-unit map reads or premature changes to model preanalysis.
"""
from contextlib import nullcontext
from .native_tools import _native


def resolve(outcome,maps,cancelled,*,compute=nullcontext):
    with compute(1):
        plan=_native('io_plan',outcome,cancelled)
    records=[]
    for row in plan['io']['records']:
        if not row.get('data_directory') and row.get('trace_path'):
            from pathlib import Path
            row=dict(row,data_directory=str(Path(row['trace_path']).resolve().parent))
        records.append(row)
    replies=maps.resolve(dict(plan['io'],records=records))
    return plan,list(replies.values())
