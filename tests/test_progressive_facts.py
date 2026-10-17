import pytest

from perfsage.progressive_facts import canonicalize_dynamic_name


def test_dynamic_names_keep_raw_values_and_protect_semantic_numbers():
    result = canonicalize_dynamic_name("thread_12 prepare source with 300 GLES3")
    assert result["raw"] == "thread_12 prepare source with 300 GLES3"
    assert result["template"] == "thread_<instance> prepare source with <number> GLES3"
    assert [item["value"] for item in result["dynamic_tokens"]] == [12, 300]
