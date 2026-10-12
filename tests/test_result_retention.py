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


def test_completed_cleanup_releases_enrichment_artifacts_but_not_external_tools(tmp_path):
    run=tmp_path/'run';published(run)
    for name in ('io-conversion','local-tools','codrax-metrics'):
        folder=run/name;folder.mkdir();(folder/'request.json').write_text('{}')
    for name in ('io-conversion-cache.sqlite','io-conversion-cache.sqlite-wal'):
        (run/name).write_bytes(b'cache')
    tool=tmp_path/'local-tools';tool.mkdir();(tool/'scope_catalog.py').write_text('external')
    receipt=clean_completed_run(run,'completed')
    assert receipt['status']=='completed'
    assert all(not (run/name).exists() for name in ('io-conversion','local-tools','codrax-metrics',
               'io-conversion-cache.sqlite','io-conversion-cache.sqlite-wal'))
    assert (tool/'scope_catalog.py').read_text()=='external'


def test_branded_report_is_sufficient_for_completed_cleanup(tmp_path):
    run=tmp_path/'run';published(run)
    (run/'report.html').rename(run/'codrax-report.html')
    cache=run/'trace_cache';cache.mkdir();(cache/'data.db').write_bytes(b'123')
    assert clean_completed_run(run,'completed')['removed_bytes']==3
    assert (run/'codrax-report.html').is_file() and not cache.exists()


@pytest.mark.parametrize('receipt',['{', '[]', '{"removed_bytes":"invalid"}', '{"removed":false}'])
def test_invalid_cleanup_receipt_does_not_fail_published_analysis(tmp_path,receipt):
    run=tmp_path/'run';published(run)
    (run/'result-retention.json').write_text(receipt)
    cache=run/'trace_cache';cache.mkdir();(cache/'data.db').write_bytes(b'123')
    result=clean_completed_run(run,'completed')
    assert result['status']=='completed' and result['removed_bytes']==3
    assert json.loads((run/'result-retention.json').read_text())==result
