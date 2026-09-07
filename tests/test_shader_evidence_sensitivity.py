import unittest

from perfsage.expert_playbooks import evaluate_expert_playbook


class ShaderEvidenceSensitivityTest(unittest.TestCase):
    def test_same_category_selects_different_actions_from_changed_evidence(self):
        cases = [
            ({"call_stack_functions": ["shaderc_compile_into_spv", "vkCreateShaderModule"]}, ["shaderc 编译"], "shader-build-time-spirv"),
            ({"resource_names": ["finite_filter_pipeline_set"]}, ["有限 pipeline_set"], "shader-finite-scene-prewarm"),
            ({"resource_names": ["effects/blur.frag"]}, ["blur.frag 重复创建"], "shader-identified-runtime-variant"),
            ({"gpu_models": ["demo-gpu"]}, ["编译线程耗时"], "shader-context-limited"),
        ]
        selected = []
        for context, evidence, expected in cases:
            decision = evaluate_expert_playbook("shader_compilation", context, evidence, sources=["codrax_validated"])
            self.assertEqual(expected, decision["branch_id"])
            self.assertGreater(decision["recommendation_match_score"], 0)
            selected.append(decision["branch_id"])
        self.assertEqual(4, len(set(selected)))


if __name__ == "__main__":
    unittest.main()
