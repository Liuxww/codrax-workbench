"""Binary comparisons reach published cards through the real service worker."""
import io
import json
import re
from zipfile import ZIP_STORED, ZipFile

from test_sys_native_facts import capture, sw
from test_workbench_app import service
from test_workbench_execution import explicit_configuration

from perfsage.workbench import worker
from perfsage.workbench.inputs import prepare_dataset


def _binary_archive(tmp_path, side):
    content = io.BytesIO()
    with ZipFile(content, "w", compression=ZIP_STORED) as archive:
        for case in range(32):
            # Exercise multiple sources owned by one unit as well as 32 units.
            for trace in range(4 if case == 0 else 1):
                start = 1_000_000_000
                end = start + (80_000_000 if side == "target" else 20_000_000)
                rows = [
                    (200_000_000, "sched_switch", 1, sw(0, 1)),
                    (800_000_000, "sched_switch", 1, sw(1, 1)),
                    (810_000_000, "cpu_frequency", 1, dict(cpu_id=0, state=1_000_000)),
                    (start, "print", 1, dict(buf=f"B|1|Choreographer#doFrame {case * 8 + trace}")),
                    (start + 1_000_000, "print", 1, dict(buf="B|1|BatchWork")),
                    (end - 1_000_000, "print", 1, dict(buf="E")),
                    (end, "print", 1, dict(buf="E")),
                    (1_200_000_000, "sched_switch", 1, sw(1, 0, "S")),
                    (3_000_000_000, "cpu_frequency", 1, dict(cpu_id=0, state=1_000_000)),
                ]
                path = capture(tmp_path / "capture.sys", rows,
                               names={1: "com.example.app", 2: "RenderThread"},
                               processes={1: 1, 2: 1})
                archive.writestr(f"case{case:02d}_01/hitrace/trace{trace}.sys", path.read_bytes())
    return content.getvalue()


def test_binary_batch_upload_execution_and_published_comparison(service, tmp_path):
    app, client, headers, project, _ = service
    store = app.state.store
    base = "/api/workbench/v1/projects/" + project["id"]
    datasets = {}
    for side in ("target", "baseline"):
        response = client.post(base + "/uploads", params=dict(name=side + ".zip", side=side),
                               content=_binary_archive(tmp_path, side), headers=headers)
        assert response.status_code == 202, response.text
        identity = response.json()["id"]
        manifest = prepare_dataset(store, identity)
        assert manifest["complete"] and len(manifest["entries"]) == 35
        datasets[identity] = side
    configuration = explicit_configuration()
    configuration.update(workers=32, frame_fact_window_ms=500, frame_platform="aosp")
    configuration["thresholds"]["frame_duration_ms"] = 33.3
    with store.db(write=True) as db:
        db.execute("INSERT INTO profiles(id,name,config) VALUES(?,?,?)",
                   ("binary-batch", "binary batch", json.dumps(configuration)))
    response = client.post(base + "/jobs", headers=headers, json=dict(
        dataset_ids=list(datasets), dataset_roles=datasets, profile_id="binary-batch",
        kind="trace", request_key="binary-batch", frame_platform="aosp",
        analysis_intensity="low", test_case_names=[f"case{case:02d}" for case in range(32)]))
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET attempt=1,status='running' WHERE id=?", (job_id,))
    worker.execute_job(store, job_id, 1)
    with store.db() as db:
        job = dict(db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        assert job["status"] == "completed", job
        artifact = db.execute("SELECT id FROM artifacts WHERE job_id=? AND name='report.html'",
                              (job_id,)).fetchone()
        assert artifact is not None
    for operation in ("online", "download"):
        response = client.get("/api/workbench/v1/artifacts/" + artifact[0] + "/" + operation)
        assert response.status_code == 200, response.text
        report = json.loads(re.search(r"const REPORT_DATA = (.*?);</script>", response.text, re.S)[1])
        assert report["overview"]["version_comparison"]["target_frame_count"] == 35
        cards = report["frame"]["items"]
        assert len(cards) == 35
        # The four indistinguishable traces in case00 intentionally cannot be
        # paired uniquely. Keep that ambiguity instead of inventing matches.
        unmatched = [card for card in cards if not card["baseline_match"]["matched"]]
        assert len(unmatched) == 4
        assert {card["test_scene_name"] for card in unmatched} == {"case00"}
        assert all(card["target"]["frame_duration_ms"] == 80 for card in cards)
