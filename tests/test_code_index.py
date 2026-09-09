import tempfile
import unittest
from pathlib import Path

from perfsage.code_index import CodeIndex, usable_ripgrep
from perfsage.code_workspace import LocalCodeWorkspace


class CodeIndexTest(unittest.TestCase):
    @unittest.skipUnless(usable_ripgrep()[0], "a working ripgrep is required")
    def test_builds_incrementally_and_retrieves_symbol_definition(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            root = base / "android"
            source = root / "frameworks" / "base" / "core" / "java" / "RenderNode.java"
            source.parent.mkdir(parents=True)
            source.write_text(
                "package android.view;\n"
                "public class RenderNode {\n"
                "  public void prepareTree() { readState(); }\n"
                "}\n",
                encoding="utf-8",
            )
            test_source = root / "frameworks" / "base" / "core" / "tests" / "FakeRenderNode.java"
            test_source.parent.mkdir(parents=True)
            test_source.write_text(
                "class FakeRenderNode { void prepareTreeForTest() {} }\n",
                encoding="utf-8",
            )
            index_path = base / "index" / "code.sqlite"
            index = CodeIndex(index_path)

            progress = []
            first = index.build([root], progress=progress.append)
            second = index.build([root])

            self.assertEqual(1, first.indexed_files)
            self.assertEqual(1, first.discovered_files)
            self.assertGreaterEqual(first.symbol_count, 2)
            self.assertEqual(0, second.indexed_files)
            self.assertEqual(1, second.unchanged_files)
            locations = index.search(["android.view.RenderNode.prepareTree"])
            self.assertTrue(locations)
            self.assertEqual("prepareTree", locations[0].symbol)

            workspace = LocalCodeWorkspace(
                [root], index_path=index_path, snippet_context_lines=1
            )
            hits = workspace.search(["android.view.RenderNode.prepareTree"])
            self.assertEqual(1, len(hits))
            self.assertIn("prepareTree", hits[0].content)
            self.assertEqual(1, workspace._last_index_hit_count)
            self.assertFalse(index.search(["prepareTreeForTest"]))
            self.assertEqual((root.resolve(),), index.indexed_roots())
            self.assertTrue(any(line.startswith("rg check passed:") for line in progress))
            self.assertTrue(any("scanning source file list" in line for line in progress))
            self.assertTrue(any("completed root 1/1" in line for line in progress))

    @unittest.skipUnless(usable_ripgrep()[0], "a working ripgrep is required")
    def test_can_explicitly_include_non_production_sources(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            root = base / "android"
            source = root / "services" / "tests" / "SchedulerTest.java"
            source.parent.mkdir(parents=True)
            source.write_text(
                "class SchedulerTest {\n"
                "  void exerciseScheduler() {}\n"
                "}\n",
                encoding="utf-8",
            )
            index = CodeIndex(base / "all-code.sqlite")

            stats = index.build([root], include_non_production=True)

            self.assertEqual(1, stats.discovered_files)
            self.assertTrue(index.search(["exerciseScheduler"]))


if __name__ == "__main__":
    unittest.main()
