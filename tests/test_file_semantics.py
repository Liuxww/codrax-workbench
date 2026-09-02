import unittest

from perfsage.file_semantics import FileSemanticCatalog


class FileSemanticCatalogTest(unittest.TestCase):
    def test_resolves_known_android_settings_file(self):
        result = FileSemanticCatalog.bundled().resolve(
            "/data/system/users/0/settings_system.xml"
        )
        self.assertEqual("knowledge_match", result["resolution"])
        self.assertEqual("system_settings_persistent_state", result["semantic_type"])

    def test_unknown_internal_file_requires_llm(self):
        result = FileSemanticCatalog.bundled().resolve(
            "/data/vendor/private/no_extension"
        )
        self.assertEqual("llm_required", result["resolution"])
        self.assertEqual("unknown", result["semantic_type"])


if __name__ == "__main__":
    unittest.main()
