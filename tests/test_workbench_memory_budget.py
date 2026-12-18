from perfsage.workbench.memory_budget import available_memory
from perfsage.workbench.contracts import runtime_limits


def test_large_host_and_explicit_override(monkeypatch):
    monkeypatch.setattr('perfsage.workbench.memory_budget.available_memory',lambda:400*1024**3)
    assert runtime_limits()['max_tree_rss_bytes']==360*1024**3
    assert runtime_limits({'max_tree_rss_bytes':64*1024**3})['max_tree_rss_bytes']==64*1024**3


def test_parser_capacity_follows_only_worker_capacity():
    limits=runtime_limits({'workers':32,'max_tree_rss_bytes':58*1024**3})
    assert limits['max_parse_workers']==32
    assert limits['workers']==32
    assert runtime_limits({'workers':2})['max_parse_workers']==2
    assert runtime_limits({'workers':16,'max_parse_workers':4})['max_parse_workers']==16


def test_parallel_headroom_observes_parent_high_without_changing_hard_budget(tmp_path):
    membership=tmp_path/'membership'
    membership.write_text('0::/slice/service\n')
    child=tmp_path/'slice'/'service'
    child.mkdir(parents=True)
    (child/'memory.high').write_text('max')
    (child.parent/'memory.high').write_text('200')
    (child.parent/'memory.max').write_text('500')
    current=child.parent/'memory.current'
    current.write_text('120')
    args=dict(host_available=600,cgroup_root=tmp_path,membership=membership)
    assert available_memory(**args)==380
    assert available_memory(**args,parallel=True)==60
    current.write_text('188')
    assert available_memory(**args,parallel=True)==0
    current.write_text('100')
    assert available_memory(**args,parallel=True)==80


def test_nested_cgroup_v2_parent_headroom(tmp_path):
    membership=tmp_path/'membership';membership.write_text('0::/slice/service\n')
    root=tmp_path/'cgroup';child=root/'slice'/'service';child.mkdir(parents=True)
    (child/'memory.max').write_text('max');(child/'memory.current').write_text('10')
    (child.parent/'memory.max').write_text('100');(child.parent/'memory.current').write_text('40')
    assert available_memory(host_available=400,cgroup_root=root,membership=membership)==60


def test_default_budget_reserves_ten_percent_of_effective_headroom(tmp_path,monkeypatch):
    membership=tmp_path/'membership';membership.write_text('0::/service\n')
    root=tmp_path/'cgroup';child=root/'service';child.mkdir(parents=True)
    (child/'memory.max').write_text('100');(child/'memory.current').write_text('40')
    monkeypatch.setattr('perfsage.workbench.memory_budget.available_memory',
        lambda:available_memory(host_available=400,cgroup_root=root,membership=membership))
    assert runtime_limits()['max_tree_rss_bytes']==54
    (child/'memory.current').write_text('100')
    assert runtime_limits()['max_tree_rss_bytes']==1


def test_cgroup_v1_unlimited_and_host_headroom(tmp_path):
    membership=tmp_path/'membership';membership.write_text('5:memory:/service\n')
    root=tmp_path/'cgroup';child=root/'memory'/'service';child.mkdir(parents=True)
    (child/'memory.limit_in_bytes').write_text(str(2**63-4096))
    (child/'memory.usage_in_bytes').write_text('20')
    assert available_memory(host_available=100,cgroup_root=root,membership=membership)==100
    (child/'memory.limit_in_bytes').write_text('50')
    assert available_memory(host_available=100,cgroup_root=root,membership=membership)==30


def test_missing_cgroup_and_exhausted_headroom(tmp_path):
    assert available_memory(host_available=100,cgroup_root=tmp_path,membership=tmp_path/'missing')==100
    membership=tmp_path/'membership';membership.write_text('0::/\n')
    (tmp_path/'memory.max').write_text('10');(tmp_path/'memory.current').write_text('20')
    assert available_memory(host_available=100,cgroup_root=tmp_path,membership=membership)==1
