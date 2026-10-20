"""Check the independent acceptance machinery, not product correctness."""
import importlib.util
import json
from pathlib import Path
from contextlib import contextmanager
import unittest
import uuid

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("g02_runner", HERE / "run_acceptance.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


@contextmanager
def scratch(prefix):
    # Keep negative-copy receipts in the owned output tree. Windows' user Temp
    # ACL is not usable by this sandbox; do not change product ACLs or baselines.
    base = (runner.ROOT / "outputs/sprint-20261018-a16-g02/machinery-scratch").resolve()
    path = (base / (prefix + uuid.uuid4().hex)).resolve()
    assert base in path.parents
    path.mkdir(parents=True)
    yield str(path)


class AcceptanceMachinery(unittest.TestCase):
    def test_frozen_corpus_and_existing_baselines(self):
        runner.verify_freeze()

    def test_five_tracks_have_inputs_independent_expectations_and_paths(self):
        suite = json.loads((HERE / "suite.json").read_text(encoding="utf-8"))
        runner.check_suite(suite)
        self.assertGreaterEqual(len(suite["cases"]), 50)
        ids = {c["id"] for c in suite["cases"]}
        for case in suite["cases"]:
            self.assertIn(case["negative_control"], ids)

    def test_expectation_mismatch_is_a_failure(self):
        with self.assertRaises(AssertionError):
            runner.check_expected({"delta": 0}, {"subset": {"delta": None}})

    def test_current_action_surface_is_in_matrix_not_claimed_executed(self):
        from perfsage.workbench.assistant import ACTIONS
        matrix = json.loads((HERE / "capabilities.json").read_text(encoding="utf-8"))
        rows = matrix["rows"]
        self.assertEqual({row["action"] for row in rows}, set(ACTIONS))
        self.assertTrue(all(row["current_product_acceptance"] == "not_run" for row in rows))

    def test_unimplemented_contract_cannot_pass(self):
        case = {"adapter": "pending_contract", "wait_for": ["U-ASSISTANT"]}
        with self.assertRaises(runner.WaitingForDelivery):
            runner.invoke_case(case, HERE)

    def test_native_without_explicit_candidate_is_not_run(self):
        with self.assertRaises(runner.WaitingForDelivery):
            runner.verify_candidate(None)

    def test_default_library_is_never_used(self):
        from perfsage.native_library import default_output_path
        with self.assertRaises(runner.FreezeViolation):
            runner.verify_candidate(default_output_path())

    def test_wrong_artifact_digest_rejected_before_loading(self):
        with scratch("artifact-negative-") as name:
            root = Path(name)
            dll = root / "not-a-real-library.dll"
            dll.write_bytes(b"G02 fake artifact; never execute")
            metadata = root / "build.json"
            metadata.write_text(json.dumps({"artifact_sha256": "0" * 64, "sources": {}}))
            with self.assertRaises(runner.FreezeViolation):
                runner.verify_candidate(dll, metadata)

    def test_incomplete_native_production_manifest_rejected(self):
        with scratch("artifact-manifest-") as name:
            root = Path(name)
            dll = root / "not-a-real-library.dll"
            dll.write_bytes(b"G02 fake artifact; never execute")
            metadata = root / "build.json"
            metadata.write_text(json.dumps({"artifact_sha256": runner.digest(dll), "sources": {}}))
            with self.assertRaises(runner.FreezeViolation):
                runner.verify_candidate(dll, metadata)

    def test_path_escape_is_not_a_fixture(self):
        with self.assertRaises(runner.FreezeViolation):
            runner.relative_file(HERE, "../outside.json")

    def test_changed_frozen_expectations_rejected(self):
        with scratch("freeze-negative-") as name:
            root = Path(name)
            payload = root / "expected.json"
            payload.write_bytes(b"frozen expectation")
            freeze = {"schema": "g02-independent-freeze/1", "files": {"expected.json": runner.digest(payload)}, "existing_baselines": {}}
            (root / "freeze.json").write_text(json.dumps(freeze))
            payload.write_bytes(b"changed after observing product")
            with self.assertRaises(runner.FreezeViolation):
                runner.verify_freeze(root)


if __name__ == "__main__":
    unittest.main(verbosity=2)
