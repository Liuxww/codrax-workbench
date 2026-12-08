"""Dated workbench identifiers and compatibility with existing records."""
from datetime import datetime, timedelta, timezone
import re
from uuid import uuid4


DATED_ID = r'[0-9]{8}_[0-9]{6}_[a-f0-9]{12}'
DATED_JOB_ID = rf'job-{DATED_ID}'
JOB_NUMBER = rf'(?:{DATED_ID}|[a-f0-9]{{32}})'
JOB_ID = rf'job-{JOB_NUMBER}'
DATASET_ID = rf'(?:dataset-(?:{DATED_ID}|[a-f0-9]{{32}})|data-[a-f0-9]{{32}})'
WORKBENCH_TIME = timezone(timedelta(hours=8))


def job_handles(message):
    """Console job IDs, unprefixed numbers and eight-character suffixes."""
    return {handle if len(handle)==8 or handle.startswith('job-') else 'job-'+handle
            for handle in re.findall(rf'(?<![A-Za-z0-9_-])((?:job-)?{JOB_NUMBER}|[a-f0-9]{{8}})(?![A-Za-z0-9_])',message)}


def timestamp_label(created):
    return datetime.fromtimestamp(created, WORKBENCH_TIME).strftime('%Y%m%d_%H%M%S')


def dated_identity(prefix, created):
    return f'{prefix}-{timestamp_label(created)}_{uuid4().hex[-12:]}'
