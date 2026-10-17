"""Association aliases must not change the source provider's frame locator."""
from copy import deepcopy

import pandas as pd
import pytest

from test_provider_v2 import Provider


def alias_provider(conflict='time', batch=False):
    provider = Provider()
    provider.frames.loc[0, 'frame_id'] = 1234
    provider.jank.loc[0, 'frame_id'] = 1234
    provider.tree['frame_id'] = 1234
    if conflict == 'time':
        provider.jank.loc[0, 'frame_start_time_us'] = 1_200_000
    else:
        other = dict(provider.operations.iloc[0], operation_id='other',
                     operation_name='swipe', operation_start_time_us=1_000_000)
        provider.operations = pd.concat([provider.operations, pd.DataFrame([other])], ignore_index=True)
        provider.jank.loc[0, 'operation_id'] = 'other'
    if batch:
        def extract(**kwargs):
            provider.calls.append(('batch', kwargs))
            return [dict(deepcopy(provider.tree), frame_id=fid) for fid in kwargs['frame_ids']]
        provider.extract_frame_facts_batch = extract
    return provider


















