"""Only reviewed source bytes may retain a frozen task's engine identity."""
import json
from pathlib import Path

import pytest

from perfsage.vnext import window_tasks as tasks


@pytest.mark.parametrize('relative', [
    'result_retention.py', 'vnext/case_working_set.py', 'vnext/window_tasks.py',
])
def test_cleanup_alias_accepts_reviewed_bytes_and_rejects_unknown_code(monkeypatch, relative):
    root=Path(tasks.__file__).resolve().parents[1]
    path=root/relative
    policy=json.loads(Path(tasks.__file__).with_name('resume_compatibility.json').read_text('utf8'))
    digest=tasks.digest
    actual=digest(path)
    reviewed=policy.get('canonical_sources',{}).get(relative,{}).get(actual,actual)
    group=next(group for group in policy['sources'][relative] if reviewed in group)
    assert len(group)>=2
    accepted=set(tasks._engine_revisions())
    monkeypatch.setattr(tasks,'digest',lambda candidate:group[0] if candidate==path else digest(candidate))
    assert set(tasks._engine_revisions())==accepted
    monkeypatch.setattr(tasks,'digest',lambda candidate:'unreviewed-cleanup-bytes' if candidate==path else digest(candidate))
    assert accepted.isdisjoint(tasks._engine_revisions())
