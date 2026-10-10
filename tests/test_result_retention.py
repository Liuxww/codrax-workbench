import json
from pathlib import Path
import pytest
from perfsage.result_retention import cache_home, clean_completed_run


def published(root):
    root.mkdir()
    (root/'report.html').write_text('report')
    (root/'result.json').write_text('{}')


def test_cleanup_only_removes_owned_work_and_preserves_results_and_other_tasks(tmp_path):
    run=tmp_path/'run';published(run)
    for name in ('trace-downloads','trace_cache','stage-cache','codrax'):
        directory=run/name;directory.mkdir();(directory/'data.db').write_bytes(b'123')
    (run/'fact-query-cache.sqlite.artifacts').mkdir()
    (run/'fact-query-cache.sqlite.artifacts'/'fact').write_bytes(b'12')
    (run/'startup-checkpoints.json').write_text('{}')
    external=tmp_path/'original.sys';external.write_bytes(b'original')
    shared=tmp_path/'stage-cache';shared.mkdir();(shared/'other.db').write_bytes(b'other')
    receipt=clean_completed_run(run,'completed')
    assert receipt['status']=='completed' and receipt['removed_bytes']==16
    assert external.read_bytes()==b'original' and (shared/'other.db').is_file()
    assert (run/'report.html').is_file() and (run/'result.json').is_file()
    assert not (run/'trace_cache').exists()
    assert clean_completed_run(run,'completed')['removed_bytes']==16


@pytest.mark.parametrize('status',['failed','cancelled','partial','running'])
def test_incomplete_tasks_preserve_recovery_data(tmp_path,status):
    run=tmp_path/'run';published(run)
    (run/'trace_cache').mkdir()
    assert clean_completed_run(run,status) is None
    assert (run/'trace_cache').exists()


def test_external_symlink_is_never_followed(tmp_path):
    run=tmp_path/'run';published(run)
    external=tmp_path/'external';external.mkdir();(external/'raw.sys').write_text('secret')
    try:(run/'trace_cache').symlink_to(external,target_is_directory=True)
    except OSError:pytest.skip('symlink privilege unavailable')
    assert clean_completed_run(run,'pass')['status']=='pending'
    assert (external/'raw.sys').is_file()


def test_new_cache_layout_is_run_owned_and_old_layout_is_preserved(tmp_path):
    run=tmp_path/'run'
    assert cache_home(run,{'cache_scope':'run'})==run
    assert cache_home(run,{})==tmp_path
    assert cache_home(run)==run
