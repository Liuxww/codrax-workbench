import unittest

from perfsage.knowledge_registry import KnowledgeRegistry


class KnowledgeRegistryTest(unittest.TestCase):
    def test_bundled_android16_cards_match_known_and_unknown_categories(self):
        registry = KnowledgeRegistry.bundled_android16()
        self.assertEqual("io-file-critical-path", registry.match("io_blocking")[0]["id"])
        self.assertEqual("generic-evidence-driven", registry.match("internal_unknown")[0]["id"])
        self.assertEqual("android16", registry.match("io_blocking")[0]["platform"])

    def test_all_twelve_internal_categories_have_an_explicit_card(self):
        registry = KnowledgeRegistry.bundled_android16()
        categories = {
            "io_blocking", "lock_contention", "synchronous_binder", "priority_inversion",
            "gc_long_pause", "jit_compilation", "shader_compilation", "sleep_blocking",
            "cpu_scheduling_delay", "compute_supply_shortage", "phase_high_load", "gpu_long_task",
        }
        for category in categories:
            self.assertIn(category, registry.match(category)[0]["categories"])

    def test_android_cards_include_official_references(self):
        card = KnowledgeRegistry.bundled_android16().match("phase_high_load")[0]
        self.assertTrue(card["official_sources"])
        self.assertTrue(card["official_sources"][0]["url"].startswith("https://developer.android.com/"))

    def test_harmony_cards_are_separate_from_android_cards(self):
        registry = KnowledgeRegistry.bundled_harmony()
        card = registry.match("phase_high_load", platform="harmony")[0]
        self.assertEqual("harmony", card["platform"])
        self.assertTrue(card["official_sources"])
        self.assertIn("developer.huawei.com", card["official_sources"][0]["url"])

    def test_openharmony_dfx_sources_are_separate_from_commercial_harmony_cards(self):
        sources = KnowledgeRegistry.official_sources("openharmony")
        self.assertIn("trace_collection", sources)
        self.assertIn("openharmony/docs", sources["trace_collection"][0]["url"])
        self.assertNotIn("trace_collection", KnowledgeRegistry.official_sources("harmony"))


if __name__ == "__main__":
    unittest.main()
