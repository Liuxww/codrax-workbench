"""Target-only measured contributions through the native pair and shared card projection."""
import pytest

from perfsage.vnext.ledger_overview import project_heads
from test_native_frame_difference import pair


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
# The target is 20 ms slower. A 1 ms increase qualifies, 999 us does not.
@pytest.mark.parametrize("baseline_us,expected", [(0, 6000), (1000, 5000), (1500, 4500), (5000, 1000), (5001, None)])
def test_function_compares_against_hidden_baseline_work(tmp_path, platform, baseline_us, expected):
    common = dict(platform=platform, frequency=[(.9, 2000), (1.12, 2000)])
    fixed = [(1.015 + i * .006, 1.020 + i * .006, "Fixed" + c) for i, c in enumerate("ABCDEFGHIJ")]
    prior = [(1.005, 1.005 + baseline_us / 1e6, "layout")] if baseline_us else []
    result, target = pair(tmp_path, dict(**common, duration=.100, work=fixed + [(1.005, 1.011, "layout")]),
                          dict(**common, duration=.080, work=fixed + prior))
    baseline = next(f for f in result["findings"] if f["side"] == "baseline")
    change, = [r for r in target["frame_attribution_difference"]["function_changes"] if r["name"] == "layout"]
    assert change["baseline_us"] == baseline_us
    assert change["delta_us"] == 6000 - baseline_us
    card = dict(target=target, baseline=baseline, baseline_match={"matched": True})
    project_heads([card])
    assert card["ledger_heads"]["single"]["impact_us"] == 6000
    from perfsage.vnext.version_summary import _frame
    from perfsage.vnext.operation_summary import paired_issue_facts
    delta=_frame(dict(side='target',frame_card=card))['frame_metrics']['frame_attribution_difference']
    facts=list(paired_issue_facts([dict(observation_id='now',status='normal',target=1,
                                      frame_attribution_difference=delta)]))
    assert [f['identity'][-1] for f in facts] == ([] if expected is None else ['layout'])
    head = card["ledger_heads"]["difference"]
    if expected is None:
        assert head is None
    else:
        assert head["impact_us"] == expected
        assert ("新增" in head["label"]) == (baseline_us == 0)


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
@pytest.mark.parametrize("lock", [True, False])
def test_added_wait_survives_unresolved_tail_without_claiming_owner(tmp_path, platform, lock):
    common = dict(platform=platform, frequency=[(.9, 2000), (1.12, 2000)])
    marker = "ffrt::wait" if platform == "harmony" else "RenderProxy#copyLayerInto readback"
    if lock:
        marker = "Lock contention on InternTable lock (owner tid: 201)"
    result, target = pair(tmp_path, dict(**common, duration=.080, work=[(1.004, 1.049, marker)],
        switches=[(1.005, 100, 0, "S", 120), (1.058, 0, 100, "R", 120)]), dict(**common, duration=.032))
    baseline = next(f for f in result["findings"] if f["side"] == "baseline")
    delta = target["frame_attribution_difference"]
    assert sum(r["delta_us"] for r in delta["ranking"]) == delta["duration_us"] == 48000
    if lock:
        change, = delta["lock_changes"]
        assert not target["frame_attribution"]["lock_groups"][0].get("leader")
    else:
        change, = [r for r in delta["ranking"] if r["part"].startswith("wait_")]
        assert delta["breakdown_us"]["sleep"]["common_parent"] == 9000
    assert change["baseline_us"] == 0 and change["delta_us"] == 44000
    card = dict(target=target, baseline=baseline, baseline_match={"matched": True})
    project_heads([card])
    single, diff = (card["ledger_heads"][k] for k in ("single", "difference"))
    assert diff and diff["label"].replace("新增", "", 1) == single["label"]
    assert "新增" in diff["label"] and diff["impact_us"] == 44000
    assert "持锁线程" not in diff["evidence"]


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
def test_missing_baseline_schedule_cannot_establish_zero_work(tmp_path, platform):
    common = dict(platform=platform, frequency=[(.9, 2000), (1.12, 2000)])
    result, target = pair(tmp_path, dict(**common, duration=.080, work=[(1.005, 1.055, "layout")]),
                          dict(**common, duration=.040, running_start=1.003, lost=True))
    baseline = next(f for f in result["findings"] if f["side"] == "baseline")
    assert baseline["frame_attribution"]["breakdown_us"]["unresolved"]["missing"] == 3000
    changes = target["frame_attribution_difference"]["function_changes"]
    assert all(r["name"] != "layout" for r in changes)
    card = dict(target=target, baseline=baseline, baseline_match={"matched": True})
    project_heads([card])
    assert card["ledger_heads"]["single"]["impact_us"] == 50000
    assert card["ledger_heads"]["difference"]["label"] == "高负载·耗时增加，原因待确认"
