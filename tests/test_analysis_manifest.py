import unittest

from perfsage.analysis_manifest import AnalysisManifest, StageEvent


class AnalysisManifestTest(unittest.TestCase):
    def test_links_events_without_putting_them_in_default_manifest(self):
        manifest = AnalysisManifest("a1", "single_version")
        manifest.add_event(StageEvent("a1", "t::f", "input_validated", "ok", 1.2, 1))
        self.assertNotIn("events", manifest.to_dict())
        self.assertEqual("input_validated", manifest.to_dict(include_events=True)["events"][0]["stage"])


if __name__ == "__main__":
    unittest.main()
