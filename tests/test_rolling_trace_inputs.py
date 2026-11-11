from pathlib import Path
import pytest

from perfsage.vnext.importer import scan
from perfsage.vnext.source_preparation import release_sources
from test_native_source_preparation import prepare_assets


@pytest.mark.parametrize('committed,release_safe', [(False,False),(False,True),(True,False),(True,True)])
def test_consumer_error_releases_only_committed_safe_inputs(tmp_path,committed,release_safe):
    path=tmp_path/'external.ftrace'
    path.write_text(' app-10 ( 10) [000] .... 1.000001: print: B|10|doFrame 1\n'
                    ' app-10 ( 10) [000] .... 1.010001: print: E|10\n')
    run=tmp_path/'run';run.mkdir()
    config=dict(budgets=dict(max_trace_bytes=1024))
    sources=[source.to_dict() for source in scan([str(path)],workers=1,max_bytes=1024)]
    assets,acquired=prepare_assets(run,'unit',sources,config,lambda:False)
    staged=Path(assets[0]['path'])
    assert staged!=path and staged.read_bytes()==path.read_bytes()
    working=dict(committed=committed,release_safe=release_safe,unit_id='unit',sources=acquired,
                 manifest={'cache_scope':'run'})
    with pytest.raises(RuntimeError):
        try:
            raise RuntimeError('consumer stopped')
        finally:
            release_sources(run,working,None)
    assert path.is_file()
    assert staged.exists() is not (committed and release_safe)
    assert working['released'] is True
