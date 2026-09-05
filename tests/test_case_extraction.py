import json
import tempfile
import unittest
from pathlib import Path

from perfsage.case_extraction import CaseDocumentExtractor, build_combined_library
from perfsage.model import ModelClient
from perfsage.research_radar import build_research_cards, merge_candidate_library, render_brief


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


if __name__ == "__main__":
    unittest.main()
