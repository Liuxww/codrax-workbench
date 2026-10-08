"""Large cache writes preserve canonical identity with bounded serialization."""
import gzip
import hashlib
import json
import tracemalloc

import pytest

from perfsage.analysis_state import encode
from perfsage.stage_cache_vnext import StageCache


@pytest.mark.parametrize('inline_bytes',[0,64,1024*1024])
def test_streamed_cache_preserves_existing_bytes_and_warm_identity(tmp_path,inline_bytes):
    value={'unicode':'\u4e2d\u6587','rows':[[i,i+.5,True,None] for i in range(100)],'nested':{'b':2,'a':1}}
    canonical=encode(value).encode('utf-8')
    cache=StageCache(tmp_path/'stages.sqlite',inline_bytes=inline_bytes)
    first=cache.run('parse','unchanged-version',{},lambda:value)
    metadata=cache.state.get(first.key)
    assert metadata['checksum']==hashlib.sha256(canonical).hexdigest()
    if 'artifact' in metadata:
        assert gzip.decompress((cache.artifact_dir/metadata['artifact']).read_bytes())==canonical
        assert metadata['uncompressed_bytes']==len(canonical)
    def unexpected_compute():pytest.fail('verified old cache identity must remain usable')
    warm=cache.run('parse','unchanged-version',{},unexpected_compute)
    assert warm.cache_hit and warm.value==value


def test_large_cache_write_has_bounded_temporary_memory(tmp_path):
    # Allocate facts before sampling: measure serialization, not the input.
    value=['x'*2048]*21000
    cache=StageCache(tmp_path/'stages.sqlite')
    tracemalloc.start()
    try:
        metadata=cache._prepare_store('synthetic-large',value)
        _,peak=tracemalloc.get_traced_memory()
    finally:tracemalloc.stop()
    assert metadata['uncompressed_bytes']>40*1024*1024
    assert peak<8*1024*1024


def test_failed_serialization_does_not_replace_verified_artifact(tmp_path):
    cache=StageCache(tmp_path/'stages.sqlite',inline_bytes=0)
    metadata=cache._prepare_store('same-key',{'ok':'retained'})
    original=(cache.artifact_dir/metadata['artifact']).read_bytes()
    with pytest.raises(ValueError):cache._prepare_store('same-key',{'first':'buffer','last':float('nan')})
    assert (cache.artifact_dir/metadata['artifact']).read_bytes()==original
    assert not list(cache.artifact_dir.glob('*.tmp'))
