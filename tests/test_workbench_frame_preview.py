"""Progressive revisions own their manifests and share sealed frame data only."""
import errno
import json
import os
from pathlib import Path

import pytest

from perfsage.vnext.result_store import ResultReader, write_result
from perfsage.vnext.result_writer import write_frame_preview
from perfsage.workbench import report_index
from perfsage.workbench.artifacts import publish_job
from perfsage.workbench.report_snapshots import prune_snapshots
from test_workbench_app import service
from test_workbench_artifacts import registered


def preview(service):
    store, result = registered(service)
    source = Path(result['artifacts']['analysis.json'])
    finding = dict(observation_id='obs-1', source_id='src', thread_id=1,
                   start_ns=1, end_ns=30, side='target', metric_kind='jank',
                   result=dict(evidence='unique-evidence' + 'x' * 65536))
    value = dict(findings=[finding], groups=[], ledgers={}, limitations=['first'])
    write_frame_preview(source, value)
    return store, result, source, value


def published(store):
    with store.db() as db:
        paths = {row['name']: Path(row['path']) for row in db.execute("SELECT * FROM artifacts WHERE job_id='job'")}
        receipt = json.loads(db.execute('SELECT identities FROM report_indexes').fetchone()[0])
    assert report_index.seal(paths) == receipt
    reader = ResultReader(paths['analysis.json'])
    payload = reader.frame_payload
    if payload:
        assert payload.name in receipt and payload.name not in paths
    return reader


def test_preview_keeps_old_revisions_and_verifies_shared_frames_once(service, monkeypatch):
    store, result, source, value = preview(service)
    original = ResultReader(source)
    payload = original.frame_payload
    checks = []
    verify = ResultReader.verify_frame_payload

    def counted(reader):
        checks.append(reader.frame_payload)
        return verify(reader)

    monkeypatch.setattr(ResultReader, 'verify_frame_payload', counted)
    assert publish_job(store, 'job', result, attempt=1, progressive=True)
    first = published(store)
    assert not first.path.samefile(source) and first.frame_payload.samefile(payload)
    value['limitations'] = ['second']
    write_frame_preview(source, value, previous=original)
    assert publish_job(store, 'job', result, attempt=1, progressive=True)
    second = published(store)
    assert second.path.parent != first.path.parent and second.frame_payload.samefile(payload)
    assert checks == [first.frame_payload]

    write_result(source, value)
    payload.unlink()
    with store.db(write=True) as db:
        db.execute("INSERT INTO attempts(id,job_id,number,status,started) VALUES('a','job',1,'running',1)")
    assert publish_job(store, 'job', result, attempt=1, progressive=True, outcome_status='completed')
    final = published(store)
    assert final.frame_payload is None
    assert not list(final.path.parent.glob('frame-data-*'))
    assert first.read()['limitations'] == ['first']
    assert second.read()['limitations'] == ['second']
    for reader in (first, second, final):
        assert list(reader.iter_findings()) == value['findings']
    with store.db() as db:
        prune_snapshots(store, db)
    assert not first.path.parent.exists() and not second.path.parent.exists()
    assert published(store).path == final.path


def test_cross_volume_preview_copy_is_verified_before_publication(service, monkeypatch):
    store, result, source, value = preview(service)
    payload = ResultReader(source).frame_payload

    def cross_device(src, dst):
        assert src == payload
        raise OSError(errno.EXDEV, 'cross-device link')

    monkeypatch.setattr(os, 'link', cross_device)
    assert publish_job(store, 'job', result, attempt=1, progressive=True)
    first = published(store)
    assert not first.frame_payload.samefile(payload)
    payload.write_bytes(payload.read_bytes().replace(b'unique-evidence', b'broken-evidence'))
    with pytest.raises(ValueError, match='checksum mismatch'):
        publish_job(store, 'job', result, attempt=1, progressive=True)
    assert published(store).path == first.path
    assert list(first.iter_findings()) == value['findings']
    assert list(first.path.parent.parent.iterdir()) == [first.path.parent]
    # A stopped run's last good revision survives without its engine source.
    payload.unlink()
    report_index.refresh_restored_seals(store)
    assert published(store).read()['findings'] == value['findings']
    first.frame_payload.write_bytes(first.frame_payload.read_bytes().replace(b'unique-evidence', b'broken-evidence'))
    with pytest.raises(ValueError, match='checksum mismatch'):
        report_index.refresh_restored_seals(store)
    with pytest.raises(ValueError, match='checksum mismatch'):
        report_index.backfill(store, 'job')


def test_query_revalidates_detached_frame_payload_after_restore(service):
    from perfsage.workbench.contracts import WorkbenchError
    store, result, _, _ = preview(service)
    assert publish_job(store, 'job', result, attempt=1, progressive=True)
    payload = published(store).frame_payload
    with store.db() as db:
        job = dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
        report = dict(db.execute("SELECT * FROM artifacts WHERE name='report.html'").fetchone())
    stamp = payload.stat()
    os.utime(payload, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))
    filters = dict(observation_id='obs-1')
    evidence = report_index.query_published(store, job, report, '证据', filters=filters)
    assert evidence['status'] == 'ready' and evidence['excerpts']
    assert published(store).frame_payload == payload
    payload.write_bytes(payload.read_bytes().replace(b'unique-evidence', b'broken-evidence'))
    os.utime(payload, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 4_000_000_000))
    with pytest.raises(WorkbenchError, match='artifact_changed'):
        report_index.query_published(store, job, report, '证据', filters=filters)


def test_publication_follows_copied_manifest_when_engine_advances(service, monkeypatch):
    from perfsage.workbench import artifacts
    store, result, source, value = preview(service)
    copy = artifacts._copy_digest

    def advance_after_copy(src, dst):
        published = copy(src, dst)
        if src == source:
            write_result(source, dict(value, limitations=['terminal']))
        return published

    monkeypatch.setattr(artifacts, '_copy_digest', advance_after_copy)
    assert publish_job(store, 'job', result, attempt=1, progressive=True)
    assert ResultReader(source).frame_payload is None
    reader = published(store)
    assert reader.frame_payload is not None
    assert reader.read()['limitations'] == ['first']
    assert list(reader.iter_findings()) == value['findings']


def test_interrupted_preview_survives_managed_backup_and_restore(service, tmp_path):
    from perfsage.workbench.operations import backup, restore
    from perfsage.workbench.storage import Store

    store, result, source, value = preview(service)
    assert publish_job(store, 'job', result, attempt=1, progressive=True)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='cancelled' WHERE id='job'")
    ResultReader(source).frame_payload.unlink()
    source.unlink()
    archive = tmp_path.with_name(tmp_path.name + '-backup.zip')
    restored = tmp_path.with_name(tmp_path.name + '-restored')
    backup(store, archive, full=True, omit_completed_work=True, omit_raw_traces=True)
    restore(archive, restored)
    reader = published(Store(restored))
    assert restored in reader.frame_payload.parents
    assert list(reader.iter_findings()) == value['findings']
