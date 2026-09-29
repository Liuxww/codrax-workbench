import unittest

from perfsage.platform_knowledge import frame_marker_meaning, required_trace_tags
from perfsage.trace_pipeline_vnext import (frame_phase, frame_timeline,
                                           is_frame_like_span, select_function_catalog)


class PlatformKnowledgeTest(unittest.TestCase):
    def test_official_harmony_stages_are_extracted_with_provenance(self):
        name = "UITaskScheduler::FlushTask"
        meaning = frame_marker_meaning(name)
        self.assertEqual("ui_traversal", meaning.phase)
        self.assertTrue(is_frame_like_span(name))
        self.assertEqual("ui_traversal", frame_phase(name))
        timeline = frame_timeline([
            dict(name=name, start_ns=1000, end_ns=2000, marker_complete=True)
        ], 42)
        self.assertEqual(1, len(timeline["items"]))
        self.assertEqual("official_marker_semantics", timeline["items"][0]["role_authority"]["source"])
        self.assertIn("openharmony/docs", timeline["items"][0]["role_authority"]["reference"])

    def test_generic_names_do_not_claim_harmony_identity(self):
        self.assertIsNone(frame_marker_meaning("Layout"))
        self.assertIsNone(frame_marker_meaning("RSMainThread::DoCompositionExtra"))
        self.assertIsNone(frame_marker_meaning("FrameNode::RenderTaskFake"))

    def test_render_service_stage_does_not_become_application_stage(self):
        timeline = frame_timeline([dict(name="RSMainThread::DoComposition",
                                        start_ns=1000, end_ns=2000, marker_complete=True)], 88)
        self.assertEqual("render_service", timeline["items"][0]["role"])
        self.assertEqual([7], select_function_catalog([
            {"name": "RSMainThread::DoComposition", "name_offset": 7}
        ]))

    def test_dfx_collection_requirements_are_evidence_plans_not_conclusions(self):
        self.assertEqual(("binder", "sched"), required_trace_tags("harmony", "kernel_binder")["tags"])
        self.assertEqual("not_defined", required_trace_tags("android", "kernel_binder")["status"])


if __name__ == "__main__":
    unittest.main()
