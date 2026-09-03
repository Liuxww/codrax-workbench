import unittest

from perfsage.case_library import CaseLibrary


class CaseLibraryTest(unittest.TestCase):
    def test_bundled_public_library_is_valid_and_searchable(self):
        library = CaseLibrary.bundled_public()
        self.assertGreaterEqual(len(library.cases), 10)
        matches = library.search(
            {
                "category": "binder_blocking",
                "root_cause": "主线程同步Binder等待",
            }
        )
        self.assertTrue(matches)
        self.assertEqual("public-jank-sync-binder", matches[0]["case_id"])

    def test_pending_case_is_not_retrieved_until_explicitly_requested(self):
        pending = CaseLibrary(
            [
                {
                    "case_id": "internal-pending-1",
                    "title": "待审核Binder案例",
                    "source_type": "internal_document",
                    "review_status": "pending",
                    "root_cause_categories": ["binder_blocking"],
                    "mechanism": "cache_binder_result",
                    "recommendation": {"summary": "待审核", "actions": []},
                    "source_refs": [{"source_id": "doc-1"}],
                }
            ]
        )
        query = {"category": "binder_blocking"}
        self.assertEqual([], pending.search(query))
        self.assertEqual(
            "internal-pending-1",
            pending.search(query, include_pending=True)[0]["case_id"],
        )

    def test_specific_case_requires_keyword_not_only_broad_category(self):
        library = CaseLibrary.bundled_public()
        generic_gpu = library.search(
            {"category": "gpu_long_task", "root_cause": "GPU完成耗时长"}
        )
        self.assertNotIn(
            "public-vulkan-surface-prerotation",
            [item["case_id"] for item in generic_gpu],
        )
        orientation = library.search(
            {
                "category": "gpu_long_task",
                "root_cause": "SurfaceFlinger旋转合成抢占应用GPU工作",
            }
        )
        self.assertEqual(
            "public-vulkan-surface-prerotation", orientation[0]["case_id"]
        )


if __name__ == "__main__":
    unittest.main()
