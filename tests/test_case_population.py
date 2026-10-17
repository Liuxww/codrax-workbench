"""Population facts survive a disabled model without changing old delegation."""
from copy import deepcopy
import pytest


def checkpoint():
    return dict(schema='case-checkpoint/1',fingerprint='frozen',batch_id='batch',reusable=True,
        receipt=dict(investigation=dict(codrax_summary={'enabled':False}),facts=dict(
            sources=[dict(source_id='target',side='target',sha256='0'*64,status='observed'),
                     dict(source_id='baseline',side='baseline',sha256='1'*64,status='not_analyzed')],
            metrics=[dict(side='target',metric_kind='jank',count=7),
                     dict(side='target',metric_kind='jank_control',count=100),
                     dict(side='baseline',metric_kind='jank',count=10)])))










