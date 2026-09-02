import shutil
import tempfile
import unittest
from pathlib import Path

from perfsage.code_workspace import LocalCodeWorkspace, extract_code_anchors


class CodeWorkspaceTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
