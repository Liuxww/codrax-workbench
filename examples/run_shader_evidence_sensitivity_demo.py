"""Compare real expert decisions for the same root cause with changed facts.

This fixture deliberately keeps ``perfsage_category=shader_compilation`` and
impact constant.  Only evidence/context change.  It is an acceptance example
for the rule that suggestions must follow actual mechanism evidence rather
than reuse one category-level sentence.
"""
from __future__ import annotations

import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
import sys

for item in (PROJECT_ROOT, PROJECT_ROOT / "src"):
    if str(item) not in sys.path:
        sys.path.insert(0, str(item))

from perfsage.expert_playbooks import evaluate_expert_playbook


CASES = [
    {
        "case_id": "vulkan_build_time_spirv",
        "description": "Vulkan运行时GLSL编译工具链命中",
        "evidence": ["shaderc_compile_into_spv 在首帧调用（影响时差8ms）"],
        "context": {
            "scenarios": ["首帧"],
            "resource_names": ["Vulkan GLSL shader source"],
            "call_stack_functions": ["shaderc_compile_into_spv", "vkCreateShaderModule"],
        },
    },
    {
        "case_id": "finite_scene_pipelines",
        "description": "场景存在有限管线集合，但未证明构建期GLSL工具链",
        "evidence": ["首帧有限 pipeline_set 编译（影响时差8ms）"],
        "context": {
            "scenarios": ["详情页进入"],
            "resource_names": ["finite_filter_pipeline_set"],
            "call_stack_functions": ["preparePipelines"],
        },
    },
    {
        "case_id": "identified_runtime_variant",
        "description": "已有真实Shader身份，但变体可能动态生成",
        "evidence": ["effects/blur.frag 在当前场景重复创建（影响时差8ms）"],
        "context": {
            "scenarios": ["滑动模糊效果"],
            "resource_names": ["effects/blur.frag"],
            "call_stack_functions": ["createRuntimeEffect"],
        },
    },
    {
        "case_id": "context_limited",
        "description": "只有编译归因和GPU信息，无法识别图形API或Shader身份",
        "evidence": ["Shader编译线程耗时增加（影响时差8ms）"],
        "context": {
            "scenarios": ["首次进入页面"],
            "gpu_models": ["demo-gpu"],
            "thread_names": ["CompilerThread"],
        },
    },
]


def main() -> None:
    results = []
    for case in CASES:
        decision = evaluate_expert_playbook(
            "shader_compilation",
            case["context"],
            case["evidence"],
            cause_name="Shader编译影响渲染",
            sources=["codrax_validated"],
        )
        results.append({
            "input": case,
            "selected_branch": decision["branch_id"],
            "evidence_match_score": decision["recommendation_match_score"],
            "score_factors": decision["recommendation_match_breakdown"],
            "alternative_branches": decision["alternative_branch_scores"],
            "mechanism": decision["mechanism"],
            "implementation_steps": decision["actions"],
        })

    output_dir = PROJECT_ROOT / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "shader_evidence_sensitivity.json"
    json_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Shader 同根因、不同证据的建议对比", ""]
    for item in results:
        lines.extend([
            "## %s" % item["input"]["description"],
            "",
            "- 选择分支：`%s`" % item["selected_branch"],
            "- 证据匹配：%s/100" % item["evidence_match_score"],
            "- 优化建议：%s" % item["implementation_steps"][0],
            "- 第二步：%s" % item["implementation_steps"][1],
            "",
        ])
    markdown_path = output_dir / "shader_evidence_sensitivity.md"
    markdown_path.write_text("\n".join(lines), encoding="utf-8")
    print(json_path)
    print(markdown_path)


if __name__ == "__main__":
    main()
