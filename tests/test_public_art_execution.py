"""Source-backed ART stage observations through shared and complete native APIs."""
from copy import deepcopy
import hashlib

import pytest

from perfsage.analysis.public_mechanisms import explain, needs_states
from test_public_mechanisms import MS, finding, function
from test_native_session_evidence import BASE, run
from test_sys_native_facts import capture, sw

JIT = 'JIT compiling void com.demo.App.draw() (kind=optimized) from /data/app/base.apk'
IMAGE = 'AppImage:Updating'


@pytest.mark.parametrize('name,identity', [(JIT, 'jit_compile'), (IMAGE, 'art_app_image_update_cpu')])
def test_complete_stage_measures_running_union_only(name, identity):
    row = function(name)
    row['state_intervals_ns'] = dict(running=[[0, 8*MS], [4*MS, 10*MS]], sleep=[[10*MS, 20*MS]])
    original = finding([row, deepcopy(row)])
    before = deepcopy(original)
    result = explain(original)
    assert original == before
    assert len(result) == 1 and result[0]['root_cause_id'] == identity
    assert result[0]['impact_duration_ms'] == 10
    assert result[0]['code_provenance']['commit'] == 'ed6c006bd06ae060bd9698fd2cb25c4865512ec3'
    assert not result[0]['code_guidance']['device_source_location_verified']
    assert explain(finding(list(reversed(original['result']['functions'])))) == result


@pytest.mark.parametrize('name', [JIT, IMAGE])
@pytest.mark.parametrize('change', [dict(thread_id=20), dict(marker_complete=False),
    dict(complete=False), dict(async_marker=True), dict(state_intervals_ns={}),
    dict(state_intervals_ns={'sleep': [[0, 20*MS]]}),
    dict(state_intervals_ns={'running': [[20*MS, 21*MS]]})])
def test_unknown_foreign_thread_and_non_cpu_evidence_do_not_become_supported(name, change):
    row = function(name)
    row.update(change)
    assert explain(finding([row])) == []


@pytest.mark.parametrize('name', ['JitCompiler', 'CompileMethod', 'JIT compilation',
    'JIT compiling ', 'JIT compiling method', 'JIT compiling  (kind=osr) from /a',
    'JIT compiling method (kind=) from /a', 'JIT compiling method (kind=osr) from ',
    'not JIT compiling method (kind=osr) from /a', 'AppImage:UpdatingExtra',
    'AppImage:Updating (unrelated)', 'AppImage:Verify', 'Lcom/demo/App;'])
def test_ambiguous_or_malformed_stage_names_are_not_execution(name):
    assert not needs_states(name)
    assert explain(finding([function(name)])) == []


@pytest.mark.parametrize('name,identity', [(JIT, 'jit_compile'), (IMAGE, 'art_app_image_update_cpu')])
def test_sys_parser_to_native_evidence_and_existing_root(name, identity, tmp_path):
    rows = [(0, 'sched_switch', 1, sw(0, 1)),
            (1, 'print', 1, dict(buf='B|1|work')),
            (10, 'print', 1, dict(buf='B|1|'+name)),
            (30, 'print', 1, dict(buf='E')),
            (99, 'print', 1, dict(buf='E')),
            (100, 'sched_switch', 1, sw(1, 0))]
    path = capture(tmp_path/'art.sys', [(t*MS, kind, tid, fields) for t, kind, tid, fields in rows])
    result = run(path)
    row = next(row for row in result['evidence']['public_mechanisms'] if row['mechanism'] == identity)
    assert row['impact_ns'] == 20*MS and row['supplementary']
    assert row['markers'][0]['start_ns'] == BASE+10*MS
    assert result['primary_conclusion']


@pytest.mark.parametrize('name,identity', [(JIT, 'jit_compile'), (IMAGE, 'art_app_image_update_cpu')])
def test_production_unit_appends_stage_and_report_uses_saved_decision(tmp_path, name, identity):
    from pathlib import Path
    from perfsage import native_unit
    from perfsage.vnext.native_supplementary_projection import append_native_supplementary
    from test_native_unit_error_context import request
    data = request(tmp_path)
    path = Path(data['input_assets'][0]['path'])
    text = path.read_text(encoding='utf8')
    text = text.replace('com.demo.app-10 ( 10) [000] .... 1.101000000: print: E',
        'com.demo.app-10 ( 10) [000] .... 1.010000000: print: B|10|'+name+'\n'
        'com.demo.app-10 ( 10) [000] .... 1.030000000: print: E\n'
        'com.demo.app-10 ( 10) [000] .... 1.101000000: print: E')
    path.write_text(text, encoding='utf8')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    data['input_assets'][0]['sha256'] = digest
    data['manifest']['sources'][0]['sha256'] = digest
    findings = native_unit.execute(data)['analysis']['findings']
    assert findings
    frame = findings[0]
    assert not frame['hypotheses'][0].get('supplementary', False)
    stage = next(row for row in frame['hypotheses'] if row['mechanism'] == identity)
    assert stage['status'] == 'supported' and stage['impact_ns'] == 20*MS
    projected = append_native_supplementary([], frame)
    assert any(row['root_cause_id'] == identity for row in projected)
