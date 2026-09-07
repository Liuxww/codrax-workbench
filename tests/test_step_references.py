from perfsage.step_references import bind_step_references


def test_named_technique_gets_reference_but_generic_step_does_not():
    solution = {'actions': [{'change': '生成Baseline Profile覆盖关键交互'},
                            {'change': '减少编译耗时'}]}
    bind_step_references(solution)
    assert len(solution['actions'][0]['reference_urls']) == 1
    assert solution['actions'][1]['reference_urls'] == []
    assert len(solution['reference_materials']) == 1
    bind_step_references(solution)
    assert len(solution['reference_materials']) == 1


def test_model_cannot_invent_citation():
    solution = {'actions': [{'change': '优化', 'reference_urls': ['https://invented']} ]}
    bind_step_references(solution)
    assert solution['actions'][0]['reference_urls'] == []
