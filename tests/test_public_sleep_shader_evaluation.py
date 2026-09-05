import json
import unittest
from pathlib import Path

from perfsage.config import Settings
from perfsage.model import MockModelClient
from perfsage.solution_mining import SolutionMiningWorkflow


ROOT = Path(__file__).resolve().parents[1]


class PublicSleepShaderEvaluationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dataset = json.loads((ROOT / "evaluation" / "golden_v1.json").read_text(encoding="utf-8"))
        cls.cases = {case["case_id"]: case for case in dataset["cases"]}
        cls.workflow = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        )

    def _solution_text(self, case_id):
        case = self.cases[case_id]
        payload = case["input"]
        portfolio = self.workflow.run(
            payload["frames"],
            jank_threshold_ms=payload["jank_threshold_ms"],
            report_context=payload["report_context"],
        )
        self.assertEqual(1, len(portfolio["solutions"]))
        return portfolio["solutions"][0], json.dumps(portfolio["solutions"][0], ensure_ascii=False)

    def test_dataset_contains_three_sleep_and_three_shader_cases(self):
        expected = set("PUB-EVAL-%03d" % number for number in range(15, 21))
        self.assertTrue(expected.issubset(self.cases))
        categories = [self.cases[case_id]["input"]["frames"][0]["perfsage_category_1"] for case_id in sorted(expected)]
        self.assertEqual(["sleep_blocking"] * 3 + ["shader_compilation"] * 3, categories)
        for case_id in expected:
            source = self.cases[case_id]["source"]
            self.assertEqual("Android Developers", source["publisher"])
            self.assertTrue(source["url"].startswith("https://developer.android.com/"))

    def test_sleep_future_wait_produces_versioned_async_delivery(self):
        _, text = self._solution_text("PUB-EVAL-015")
        self.assertIn("取消主线程", text)
        self.assertTrue("回调" in text or "消息" in text)
        self.assertIn("生命周期", text)
        self.assertNotIn("只减少StatePrepareWorker耗时", text)

    def test_sleep_without_primitive_is_conditional_and_does_not_invent_sleep_call(self):
        solution, text = self._solution_text("PUB-EVAL-016")
        self.assertEqual("conditional", solution["recommendation_status"])
        self.assertIn("Sleeping状态本身不能证明", text)
        self.assertIn("区分消息队列空闲、锁、Binder和结果等待", text)
        self.assertNotIn("直接删除nativePollOnce", text)

    def test_sleep_io_dominant_rejects_priority_boost(self):
        _, text = self._solution_text("PUB-EVAL-017")
        self.assertIn("提高线程优先级不能缩短设备IO", text)
        self.assertTrue("预取" in text or "快照" in text)
        self.assertTrue("有效值" in text or "降级值" in text)

    def test_shader_runtime_compile_selects_aot_spirv(self):
        _, text = self._solution_text("PUB-EVAL-018")
        self.assertIn("构建期AOT编译为SPIR-V", text)
        self.assertIn("动态Shader或校验失败时才回退", text)
        self.assertIn("Shader源码版本", text)

    def test_shader_finite_set_selects_bounded_prewarm(self):
        _, text = self._solution_text("PUB-EVAL-019")
        self.assertIn("有限Shader或管线集合", text)
        self.assertIn("禁止启动时编译应用全部Shader", text)
        self.assertIn("容量上限", text)

    def test_shader_without_identity_is_conditional_and_does_not_invent_source(self):
        solution, text = self._solution_text("PUB-EVAL-020")
        self.assertEqual("conditional", solution["recommendation_status"])
        self.assertIn("缺少Shader身份、图形API和源码入口", text)
        self.assertIn("不得指定虚构Shader文件", text)
        self.assertIn("不能在当前证据下指定唯一实现", text)


if __name__ == "__main__":
    unittest.main()
