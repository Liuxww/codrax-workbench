"""Legacy metadata retains its rows and uses bounded writer lookup paths."""
from test_workbench_version_lifecycle import store,dataset,job,asset
from perfsage.workbench.storage import WRITE_INDEXES


def test_existing_service_installs_writer_indexes_without_changing_records(store):
    dataset(store);job(store,'completed');asset(store)
    with store.db(write=True) as db:
        db.execute("INSERT INTO evidence VALUES('e','j1','p1','a1',NULL,'{}','trace')")
        for statement in WRITE_INDEXES:
            db.execute('DROP INDEX '+statement.split()[5])
        before={table:[tuple(row) for row in db.execute('SELECT * FROM '+table+' ORDER BY id')]
                for table in ('datasets','jobs','assets','evidence')}
        version=db.execute('PRAGMA user_version').fetchone()[0]
    store.initialize();store.initialize()
    with store.db() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==version
        assert before=={table:[tuple(row) for row in db.execute('SELECT * FROM '+table+' ORDER BY id')]
                        for table in before}
        for sql in (
            "SELECT 1 FROM evidence WHERE job_id='j1' LIMIT 1",
            "SELECT 1 FROM evidence WHERE asset_id='a1'",
            "SELECT * FROM assets WHERE dataset_id='v1'",
            "SELECT 1 FROM assets WHERE storage_path='owned' AND available=1",
            "SELECT COUNT(*) FROM assets WHERE project_id='p1' AND available=1",
            "DELETE FROM sessions WHERE user_id='u1'",
            "SELECT MAX(id) FROM audit WHERE object_id='j1' AND action='job.resume'",
        ):
            plan=[row['detail'] for row in db.execute('EXPLAIN QUERY PLAN '+sql)]
            assert any('SEARCH' in detail and 'INDEX' in detail for detail in plan),plan
