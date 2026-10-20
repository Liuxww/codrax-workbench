from dataclasses import asdict
from io import BytesIO

import pytest

from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import encode
from perfsage.runtime.workflow import PublicationService


@pytest.mark.parametrize('problem',['missing','foreign','visibility'])
def test_result_manifest_cannot_publish_invalid_referenced_member(tmp_path,problem):
    store=LocalArtifactStore(tmp_path/'objects')
    child=store.put(BytesIO(b'analysis'),schema_version='codrax-engine-artifact/1',
        access_domain='foreign' if problem=='foreign' else 'project')
    value=dict(schema='codrax-engine-result-set/1',status='completed',run_id='run',members=[
        dict(name='analysis.json',visibility='report' if problem=='visibility' else 'internal',ref=asdict(child))])
    manifest=store.put(BytesIO(encode(value).encode()),schema_version='codrax-engine-result-set/1',access_domain='project')
    if problem=='missing':store._path(child).unlink()
    class Repository:
        def commit_unit_if_current(self,*args):raise AssertionError('invalid manifest reached commit authority')
    with pytest.raises((ValueError,PermissionError,FileNotFoundError)):
        PublicationService(Repository(),store).commit(None,1,(manifest,))
