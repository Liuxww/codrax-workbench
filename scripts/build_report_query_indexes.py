"""Explicit offline upgrade of registered published reports; no Trace access."""
import argparse
import time

from perfsage.workbench.storage import Store
from perfsage.workbench.report_index import backfill


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',required=True)
    scope=parser.add_mutually_exclusive_group(required=True)
    scope.add_argument('--job-id',action='append')
    scope.add_argument('--all-published',action='store_true')
    args=parser.parse_args()
    store=Store(args.workspace).initialize()
    with store.db() as db:
        jobs=args.job_id or [row[0] for row in db.execute("SELECT job_id FROM artifacts WHERE name='report.html' AND state='published' ORDER BY job_id")]
    failed=False
    for job in jobs:
        started=time.monotonic()
        try:
            backfill(store,job)
            print('%s indexed %.3fs'%(job,time.monotonic()-started),flush=True)
        except Exception as error:
            failed=True
            print('%s failed step=report_index error=%s: %s'%(job,type(error).__name__,error),flush=True)
    return int(failed)


if __name__=='__main__':raise SystemExit(main())
