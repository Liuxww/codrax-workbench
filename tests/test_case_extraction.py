import json
import tempfile
import unittest
from pathlib import Path

from perfsage.case_extraction import CaseDocumentExtractor, build_combined_library
from perfsage.model import ModelClient
from perfsage.research_radar import (
    build_research_cards,
    build_top_venue_runtime_catalog,
    merge_candidate_library,
    render_brief,
    select_reviewed_inspirations,
)


class ExtractionStub(ModelClient):
    def generate_json(self, messages):
        payload = json.loads(messages[-1]["content"])
        chunk = payload["document_chunk"]
        return {
            "cases": [
                {
                    "title": "合并启动阶段重复初始化",
                    "domains": ["startup"],
                    "root_cause_categories": ["startup_initialization"],
                    "mechanism": "deduplicate_initialization",
                    "keywords": ["启动", "初始化"],
                    "applicability": {
                        "conditions": ["初始化重复"],
                        "required_evidence": ["启动调用栈"],
                    },
                    "recommendation": {
                        "summary": "合并重复初始化",
                        "actions": ["统一初始化入口"],
                    },
                    "contraindications": ["保持进程重启语义"],
                    "validation": ["比较启动耗时"],
                    "historical_benefit": {"status": "not_reported"},
                    "source_refs": [
                        {
                            "source_id": chunk["source_id"],
                            "section_hint": chunk["section_hint"],
                            "start_line": chunk["start_line"],
                            "end_line": chunk["end_line"],
                            "source_excerpt": "启动阶段存在重复初始化。",
                        }
                    ],
                }
            ]
        }


class CaseExtractionTest(unittest.TestCase):
    def test_extracts_pending_case_and_combines_public_library(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            document = Path(temp_dir) / "startup.md"
            document.write_text(
                "# 启动优化方案\n启动阶段存在重复初始化。\n合并后需要验证进程重启。\n",
                encoding="utf-8",
            )
            extracted = CaseDocumentExtractor(ExtractionStub()).extract([document])
            self.assertEqual(1, len(extracted.cases))
            self.assertEqual("pending", extracted.cases[0]["review_status"])
            self.assertEqual(
                str(document.resolve()),
                extracted.cases[0]["source_refs"][0]["source_path"],
            )

            combined = build_combined_library(extracted)
            self.assertGreater(len(combined.cases), len(extracted.cases))
            self.assertEqual(
                [],
                combined.search({"mechanism": "deduplicate_initialization"}),
            )
            cards = build_research_cards([{
                "title": "A Precise Critical-Path Scheduler",
                "abstract": "We present PathWise, a scheduler that ranks work by its measured contribution to end-to-end critical-path latency. PathWise delays non-critical work until the latency-sensitive chain completes.",
                "url": "https://example.org/pathwise", "venue": "ExampleSys", "published_at": "2026-01-01",
            }])
            self.assertEqual("candidate", cards[0]["review_status"])
            self.assertEqual("never_auto_promote", cards[0]["promotion_policy"])
            self.assertIn(cards[0]["primary_evidence"]["verbatim_quote"], cards[0]["paper"]["abstract"])
            library = merge_candidate_library({"cards": []}, cards)
            self.assertIn("PathWise", render_brief(library))

    def test_reviewed_research_is_bound_to_the_current_evidence_object(self):
        selected = select_reviewed_inspirations(
            "io_blocking", {"io_path": "/data/app/config.xml"}, "主线程IO阻塞",
        )
        self.assertEqual(1, len(selected))
        self.assertEqual("OSDI 2025", selected[0]["venue"])
        self.assertIn("/data/app/config.xml", selected[0]["application_to_current_problem"])
        self.assertEqual("engineering_inspiration", selected[0]["status"])
        self.assertIn("不代表已在Android", selected[0]["boundary"])

    def test_full_text_priority_inversion_card_requires_runnable_blocker(self):
        selected = select_reviewed_inspirations(
            "priority_inversion",
            {"blocking_thread": "worker", "dominant_state": "runnable"},
            "worker线程优先级翻转",
            minimum_match_score=85,
        )
        self.assertEqual("osdi96-cpu-inheritance", selected[0]["research_id"])
        self.assertIn("沿真实依赖层级", selected[0]["technique"])
        self.assertTrue(selected[0]["core_technical_points"])
        self.assertTrue(selected[0]["source_sections"])

        missing_state = select_reviewed_inspirations(
            "priority_inversion",
            {"blocking_thread": "worker"},
            "worker线程优先级翻转",
            minimum_match_score=85,
        )
        self.assertFalse(any(
            item["research_id"] == "osdi96-cpu-inheritance"
            for item in missing_state
        ))

    def test_wait_graph_card_requires_multiple_observed_blockers(self):
        one = select_reviewed_inspirations(
            "sleep_blocking",
            {"blocking_thread": "worker", "blocking_thread_count": 1},
            "主线程被worker阻塞",
            minimum_match_score=85,
        )
        two = select_reviewed_inspirations(
            "sleep_blocking",
            {"blocking_thread": "worker", "blocking_thread_count": 2},
            "主线程被worker阻塞",
            minimum_match_score=85,
        )
        self.assertFalse(any(
            item["research_id"] == "osdi18-wperf-wait-for-graph" for item in one
        ))
        self.assertTrue(any(
            item["research_id"] == "osdi18-wperf-wait-for-graph" for item in two
        ))

    def test_only_exact_problem_top_venue_candidate_enters_runtime_reserve(self):
        venue = "USENIX Symposium on Operating Systems Design and Implementation"
        records = [
            {
                "title": "Eliminating Runtime Shader Compilation Stalls",
                "abstract": "We present a shader compilation pipeline that removes frame latency caused by runtime compiler stalls.",
                "url": "https://example.org/osdi-shader",
                "venue": venue,
                "published_at": "2026-01-01",
                "source_id": "openalex-top-venues",
                "source_query": venue,
            },
            {
                "title": "Eliminating Runtime Shader Compilation Stalls (preprint)",
                "abstract": "We present a shader compilation pipeline that removes frame latency caused by runtime compiler stalls.",
                "url": "https://arxiv.org/abs/2601.00001",
                "venue": "arXiv",
                "published_at": "2026-01-01",
                "source_id": "arxiv-systems",
            },
        ]
        runtime = build_top_venue_runtime_catalog(
            {"cards": build_research_cards(records)}, [venue],
        )
        self.assertEqual(1, len(runtime["cards"]))
        self.assertEqual(["shader_compilation"], runtime["cards"][0]["categories"])
        self.assertEqual("top_venue_exact_match", runtime["cards"][0]["admission"])


if __name__ == "__main__":
    unittest.main()
