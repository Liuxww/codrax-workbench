import shutil
import tempfile
import unittest
from pathlib import Path

from perfsage.code_workspace import LocalCodeWorkspace, extract_code_anchors, _interop_symbols


class CodeWorkspaceTest(unittest.TestCase):
    def test_extracts_bounded_jni_and_aidl_navigation_hints(self):
        hints = _interop_symbols("native void nativePrepare(); IRenderService service; onTransact(code);")
        self.assertIn("nativePrepare", hints)
        self.assertIn("IRenderService", hints)
        self.assertIn("onTransact", hints)
    def test_extracts_symbols_and_paths(self):
        anchors = extract_code_anchors(
            ["at android.view.RenderNode.prepareTree and frameworks/base/Foo.java"]
        )
        self.assertIn("android.view.RenderNode.prepareTree", anchors)
        self.assertIn("frameworks/base/Foo.java", anchors)

    @unittest.skipUnless(shutil.which("rg"), "ripgrep is required")
    def test_searches_only_bounded_source_snippets(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "frameworks" / "base" / "Foo.java"
            source.parent.mkdir(parents=True)
            source.write_text(
                "class Foo {\n  void prepareTree() {\n    readState();\n  }\n}\n",
                encoding="utf-8",
            )
            workspace = LocalCodeWorkspace([root], snippet_context_lines=2)
            hits = workspace.search(["android.view.RenderNode.prepareTree"])
            self.assertEqual(1, len(hits))
            self.assertEqual("frameworks/base/Foo.java", hits[0].relative_path)
            self.assertIn("prepareTree", hits[0].content)

    @unittest.skipUnless(shutil.which("rg"), "ripgrep is required")
    def test_expands_one_hop_and_extracts_performance_signals(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            entry = root / "Entry.java"
            store = root / "StateStore.java"
            entry.write_text(
                "class Entry { void doFrame() { loadState(); } }\n",
                encoding="utf-8",
            )
            store.write_text(
                "class StateStore { void loadState() { FileInputStream.open(); requestLayout(); dequeueBuffer(); glTexImage2D(); reportActualWorkDuration(); } }\n",
                encoding="utf-8",
            )
            workspace = LocalCodeWorkspace([root], snippet_context_lines=1)
            context = workspace.build_context(
                [
                    type("Candidate", (), {
                        "cause_name": "主线程IO阻塞",
                        "sample_evidence": ["android.view.Entry.doFrame发生阻塞"],
                        "context_summary": {},
                        "frame_key": "trace::1",
                        "root_cause_id": "ROOT-IO",
                    })()
                ]
            )
            sources = context["by_cause_ref"][0]["sources"]
            related = [item for item in sources if item["retrieval_reason"] == "one_hop_callee"]
            self.assertTrue(any(item["relative_path"] == "StateStore.java" for item in related))
            self.assertTrue(
                any(
                    signal["type"] == "blocking_io"
                    for item in sources
                    for signal in item["performance_signals"]
                )
            )
            signal_types = {
                signal["type"]
                for item in sources
                for signal in item["performance_signals"]
            }
            self.assertTrue({
                "view_measure_layout", "bufferqueue_boundary",
                "gpu_resource_upload", "performance_hint_session",
            }.issubset(signal_types))


if __name__ == "__main__":
    unittest.main()
