"""Evidence projection remains exact while avoiding candidate-times-source scans."""
import random
import pytest


def reference(finding,name):
    return [dict(thread_id=row.get('thread_id',finding['thread_id']),name=row['name'],
        start_ns=max(finding['start_ns'],row['start_ns']),end_ns=min(finding['end_ns'],row['end_ns']))
        for row in finding['result']['functions'] if row.get('name')==name
        and row['start_ns']<finding['end_ns'] and row['end_ns']>finding['start_ns']][:32]






