import json
import os
from pathlib import Path
import pytest
from perfsage.workbench.run_storage import inspect_run


def test_accounts_for_large_payloads_without_opening_them_and_explains_retention(tmp_path,monkeypatch):
    facts=tmp_path/'native-facts';facts.mkdir();(facts/'facts.psfacts').write_bytes(b'f'*200)
    receipts=tmp_path/'native-unit-checkpoints';receipts.mkdir();(receipts/'unit.json').write_bytes(b'not json'*30)
    (tmp_path/'analysis.json').write_bytes(b'not decoded'*40)
    (tmp_path/'native-unit-order.json').write_text(json.dumps(dict(receipts=[dict(bytes=240,continuation_observation_ids=['obs'])])))
    (tmp_path/'result-retention.json').write_text(json.dumps(dict(status='completed',removed_bytes=400,errors=[])))
    original=Path.open
    def open(path,*args,**kwargs):
        assert path.name not in ('analysis.json','unit.json','facts.psfacts')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',open)
    result=inspect_run(tmp_path)
    assert result['native_units']==dict(metadata='read',units=1,declared_checkpoint_bytes=240,
        continuable_units=1,facts_protected_by_continuation=True)
    assert result['retention']['status']=='completed'
    assert next(row for row in result['categories'] if row['name']=='native-facts')['bytes']==200
    assert result['bytes']==sum(row['bytes'] for row in result['categories'])


def test_missing_metadata_is_explicit_and_hardlinks_are_not_counted_as_unique_twice(tmp_path):
    (tmp_path/'analysis.json').write_bytes(b'123')
    try:os.link(tmp_path/'analysis.json',tmp_path/'alias.json')
    except OSError:pytest.skip('hardlinks unavailable')
    result=inspect_run(tmp_path)
    assert result['bytes']==6 and result['unique_file_bytes']==3
    assert result['retention']['metadata']=='missing' and result['native_units']['metadata']=='missing'


def test_external_directory_links_are_not_followed(tmp_path):
    root=tmp_path/'run';root.mkdir();external=tmp_path/'external';external.mkdir()
    (external/'private').write_bytes(b'untouched')
    try:(root/'native-facts').symlink_to(external,target_is_directory=True)
    except OSError:pytest.skip('symlinks unavailable')
    result=inspect_run(root)
    assert result['bytes']==0 and result['categories'][0]['skipped_links']==1
    assert (external/'private').read_bytes()==b'untouched'
