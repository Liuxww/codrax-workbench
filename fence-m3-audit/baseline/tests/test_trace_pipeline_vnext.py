import json
import os
from pathlib import Path
import random
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import sleep
import pytest

from perfsage.stage_cache_vnext import StageCache
from perfsage.vnext.legacy_report_adapter import _hypothesis_title



QUERY_BACKENDS=['python','numpy']+(['cpp'] if os.environ.get('PERFSAGE_INTERVAL_LIBRARY') else [])
































































def test_stage_failure_not_cached_and_corruption_recomputed(tmp_path):
    cache=StageCache(tmp_path/'stages.db')
    def fail(): raise RuntimeError('interrupted')
    with pytest.raises(RuntimeError): cache.run('x','1',{},fail)
    good=cache.run('x','1',{},lambda:42)
    assert not good.cache_hit
    assert good.cache_reason=='computed_after_cache_entry_absent'
    assert cache.run('x','1',{},lambda:0).cache_reason=='verified_cache_hit'
    cache.state.put(good.key,dict(value=999,checksum='bad'))
    repaired_checksum=cache.run('x','1',{},lambda:42)
    assert repaired_checksum.value==42
    assert repaired_checksum.cache_reason=='computed_after_invalid_cached_artifact'
    with cache.state.db() as db:
        db.execute('UPDATE graph_cache SET payload=? WHERE cache_key=?',('broken JSON',good.key))
    assert not cache.run('x','1',{},lambda:42).cache_hit
    assert cache.run('x','1',{},lambda:0).value==42


def test_large_stage_payload_is_sharded_outside_sqlite_and_verified(tmp_path):
    cache=StageCache(tmp_path/'stages.db',inline_bytes=32)
    value={'rows':[{'name':'work','duration':index} for index in range(100)]}
    cold=cache.run('parse','1',{'source':'x'},lambda:value)
    artifact=cache.artifact_dir/(cold.key+'.json.gz')
    assert artifact.is_file() and not cold.cache_hit
    assert cache.run('parse','1',{'source':'x'},lambda:None).value==value
    artifact.write_bytes(b'corrupted')
    repaired=cache.run('parse','1',{'source':'x'},lambda:value)
    assert not repaired.cache_hit and repaired.value==value


def test_concurrent_stage_build_is_coalesced_by_cross_instance_lease(tmp_path):
    path=tmp_path/'stages.db';guard=Lock();calls=[0]
    def worker(_):
        cache=StageCache(path)
        def compute():
            with guard:calls[0]+=1
            sleep(.05);return {'facts':[1,2,3]}
        return cache.run('parse','1',{'source':'same'},compute)
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(worker,range(4)))
    assert calls==[1]
    assert all(row.value=={'facts':[1,2,3]} for row in results)
    assert sum(not row.cache_hit for row in results)==1


def test_stage_batch_coalesces_duplicate_keys_and_reuses_all_results(tmp_path):
    cache=StageCache(tmp_path/'stages.db');calls=[]
    jobs=[({'value':1},lambda:(calls.append(1) or {'result':1})),
          ({'value':2},lambda:(calls.append(2) or {'result':2})),
          ({'value':1},lambda:(calls.append(99) or {'result':99}))]
    cold=cache.run_many('investigate','1',jobs)
    assert calls==[1,2]
    assert [row.value for row in cold]==[{'result':1},{'result':2},{'result':1}]
    assert not any(row.cache_hit for row in cold)
    warm=cache.run_many('investigate','1',[(row[0],lambda:None) for row in jobs])
    assert all(row.cache_hit for row in warm)
    assert [row.value for row in warm]==[row.value for row in cold]
    looked_up=cache.lookup_many('investigate','1',[row[0] for row in jobs]+[{'value':3}])
    assert [row.value if row else None for row in looked_up]==[
        {'result':1},{'result':2},{'result':1},None]






