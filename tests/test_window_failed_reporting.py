import json
import os
from pathlib import Path
import pytest
from perfsage.stage_cache_vnext import StageCache
from perfsage.vnext import window_report
from test_window_task_protocol import request
from perfsage.vnext.engine import _configuration






@pytest.mark.skipif(os.name!='nt',reason='Windows artifact path regression')
def test_full_key_artifact_over_max_path_roundtrips(tmp_path):
    # SQLite and its directory stay under MAX_PATH; full artifact plus .tmp
    # exceeds it, matching the actual portal failure layout.
    root=tmp_path
    while len(str(root.absolute()))<150:root=root/'nested-directory'
    root.mkdir(parents=True)
    cache=StageCache(root/('a'*64+'.sqlite'),inline_bytes=1)
    key=cache.identity('facts','1',{})
    assert len(str(cache._artifact_path(key)))>260
    cache._store(key,{'payload':'x'*2000})
    assert cache._lookup_key(key)[0]=={'payload':'x'*2000}


