"""旧路径与新原生单次执行路径的结论级行为对照（迁移验证，不切换生产入口）。

对照契约见 `docs/architecture-v1/contracts.md`「原生分析单元的一次执行边界（2026-10-16，迁移中）」
与 `docs/architecture-v1/migration.md` 同名章节的切换门禁：全事实逐族一致、原始结论／追加顺序／
影响统计一致、预算／取消／恢复不回到 Python 中间求解。

- 旧路径 = 迁移期 oracle：`trace_pipeline_vnext.snapshot`／`query_snapshot` 的 Python 快照与查询，
  加上 `analysis.pipeline.analyze_observation` 的结论投影。
- 新路径 = `perfsage.native_analysis.execute` 的单次调用。

本文件只新增测试，不修改生产实现，不更新冻结基线。未达成项按契约显式报告未完成，
不用宽松断言使其通过。默认库若尚未切到会话内核，测试会给出可复现的重跑命令而不是静默跳过。
"""
import ctypes
import hashlib
import os
from pathlib import Path

import pytest

from test_sys_native_facts import capture, events

ROOT = Path(__file__).resolve().parents[1]
WINDOW = dict(source=0, tid=1, start_ns=1_000_000_000, end_ns=1_036_000_000)
# Declared by the C++ session: unported branches may not masquerade as complete.
MIGRATION_GATES = ('whole_case_comparison', 'dependency_delivery', 'supplementary_investigation')
SESSION_ABI = 2


def _session_abi(path):
    """The session ABI a library reports, or None when it does not export one."""
    try:
        if b'perfsage_execute_analysis' not in Path(path).read_bytes():
            return None
        library = ctypes.CDLL(str(Path(path).resolve()))
        return int(library.perfsage_analysis_session_abi())
    except (OSError, AttributeError, ValueError):
        return None


def session_library_path():
    """A built library reporting the current session ABI, independent of the default.

    Selected by reported ABI rather than by file name: several builds coexist and
    only the newest one matches the header the binding requires.
    """
    override = os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    if override and _session_abi(override) == SESSION_ABI:
        return Path(override)
    candidates = [path for path in (ROOT / 'build').glob('*.dll') if _session_abi(path) == SESSION_ABI]
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)


@pytest.fixture
def session(monkeypatch):
    """Run the single call against a session-capable library, or report 未完成."""
    path = session_library_path()
    if path is None:
        pytest.fail(
            '未完成：没有可用的单次执行内核。需要先由 C++ 交付方构建导出 '
            'perfsage_execute_analysis 的库，再按下列命令重跑：\n'
            '  PERFSAGE_NATIVE_LIBRARY=build/%s '
            'runtime/venv/Scripts/python.exe -m pytest tests/test_native_analysis_equivalence.py -q'
            % 'perfsage-integrated-session-final-20261016.dll')
    monkeypatch.setenv('PERFSAGE_NATIVE_LIBRARY', str(path))
    # The loaded library is memoised in a module global; drop it so the selected
    # session kernel is the one actually used.
    import perfsage.interval_ops as interval_ops
    monkeypatch.setattr(interval_ops, '_NATIVE_LIBRARY', None, raising=False)
    library = interval_ops.native_library()
    if not hasattr(library, 'perfsage_analysis_session_abi'):
        pytest.fail('未完成：所选库 %s 不导出单次执行 ABI' % path)
    abi = library.perfsage_analysis_session_abi()
    if abi != 2:
        pytest.fail('未完成：单次执行 ABI 版本为 %s，对照基线按 ABI 2 记录' % abi)
    return library


def execute(path, *, source_overrides=None, **overrides):
    from perfsage.native_analysis import execute as native_execute
    sources = [dict(path=path, identity='observation-1', **(source_overrides or {}))]
    sources += list(overrides.pop('extra_sources', []))
    windows = overrides.pop('windows', [dict(WINDOW)])
    return native_execute(sources, windows, unit_identity='case-execution-batch', **overrides)


def oracle_facts(path):
    from perfsage.trace_pipeline_vnext import snapshot as oracle_snapshot
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return oracle_snapshot(path, digest, dict(lexer_backend='python'))


def oracle_query(facts, window=WINDOW):
    from perfsage.trace_pipeline_vnext import query_snapshot
    query = dict(thread_id=window['tid'], start_time_us=window['start_ns'] // 1000,
                 end_time_us=window['end_ns'] // 1000, analysis_depth='deep')
    return query_snapshot(facts, [query], 'cpp')


def oracle_primary(facts, window=WINDOW):
    """Pre-migration conclusion projection for the same window."""
    from perfsage.analysis.pipeline import analyze_observation
    [result] = oracle_query(facts, window)
    observation = dict(observation_id='equivalence-window-0', result=result,
                       thread_id=window['tid'], start_ns=window['start_ns'],
                       end_ns=window['end_ns'], evidence_refs=[])
    hypotheses, _records, _optimization = analyze_observation(observation, dict(result=result))
    return result, (hypotheses[0] if hypotheses else None)


TIMING_KEYS = ('analysis_ms', 'parse_ms', 'elapsed_ms', 'duration_ms')


def without_timing(document):
    """Drop wall-clock instrumentation; conclusions must not depend on it."""
    def walk(value):
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items() if key not in TIMING_KEYS}
        if isinstance(value, list):
            return [walk(item) for item in value]
        return value
    return walk(document)


def differing_fields(left, right, prefix=''):
    if isinstance(left, dict) and isinstance(right, dict):
        out = []
        for key in sorted(set(left) | set(right)):
            out += differing_fields(left.get(key), right.get(key), prefix + key + '.')
        return out
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return [prefix + 'len']
        return [name for index, (a, b) in enumerate(zip(left, right))
                for name in differing_fields(a, b, prefix + str(index) + '.')]
    return [] if left == right else [prefix.rstrip('.')]


def result_for(document, index=0):
    if 'results' not in document:
        pytest.fail('未完成：单次调用结果未提供 results 列表，无法逐窗口对照')
    return document['results'][index]


def test_the_prototype_does_not_claim_production_readiness(session, tmp_path):
    """The migration prototype must not report itself as the production boundary.

    It is compiled into the default library, so the guard is the result's own
    claim, not the presence of the symbol.
    """
    path = capture(tmp_path / 'readiness.sys', events())
    document = execute(path)
    assert document.get('production_ready') is False, \
        '单次执行原型宣称已达生产就绪；切换生产入口必须另行验收，不能由构建产物决定'


def test_legacy_session_does_not_claim_the_complete_unit_population_branches(session, tmp_path):
    """The explicit-window oracle ABI must not impersonate the production unit."""
    path = capture(tmp_path / 'gates.sys', events())
    document = execute(path)
    coverage = result_for(document).get('migration_coverage')
    assert coverage, '未完成：单次调用结果缺少 migration_coverage，无法判断未实现能力'
    assert coverage['dependency_delivery'] is True
    assert coverage['whole_case_comparison'] is False
    assert coverage['supplementary_investigation'] is False
    assert document['production_ready'] is False


def test_production_unit_executes_the_explicit_two_source_comparison(session,tmp_path,monkeypatch):
    """The production gate exercises behavior on ABI 1, not ABI 2 flags."""
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.configuration import load_configuration
    from test_native_unit_sources_production import TRACE
    config=load_configuration();config['jank_detection']['mode']='external'
    for key in ('llm','codrax','trace_streamer','io_conversion'):config[key]['enabled']=False
    sources=[];metrics=[]
    for side,count in (('target',1),('baseline',0)):
        path=tmp_path/(side+'.ftrace');path.write_text(TRACE,encoding='utf8')
        sources.append(dict(source_id=side,path=str(path),format='text_ftrace',sha256=side,
                            side=side,status='observed'))
        metrics.append(dict(source_id=side,metric_id=side+'-metric',record_id=side+'-metric',
            metric_kind='jank',metric_definition_id='same-definition',definition_revision='1',
            side=side,count=count,scope={},sample_id='paired-sample',locations=[dict(trace_id=path.name,
                thread_id=10,unit='ns',start=1001000000,end=1121000000)]))
    pair=dict(target_metric_id='target-metric',baseline_metric_id='baseline-metric',
              target_sample_id='paired-sample',baseline_sample_id='paired-sample')
    manifest=dict(run_id='production-gate',config=config,sources=sources,metrics=metrics,
                  local_scopes=[],comparison_context=dict(matched_pairs=[pair]))
    request=_request(manifest,'production-unit','frozen',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/source['source_id'])) for source in sources]
    import perfsage.analysis.pipeline as python_rules
    def forbidden(*a,**k):raise AssertionError('production unit called Python analysis')
    monkeypatch.setattr(python_rules,'analyze_observation',forbidden)
    outcome=native_unit.execute(request)
    analysis=outcome['analysis']
    assert len(analysis['sources'])==2
    target=next(row for row in analysis['findings'] if row['side']=='target')
    assert len(target['comparison']['baseline_observation_ids'])==1
    assert target['comparison']['status']=='paired'
    assert target['primary_conclusion']==target['hypotheses'][0]
    assert target['unknown_ns']==0
    assert outcome['receipt']['payload']['candidate_facts']['schema']=='codrax-candidate-facts/1'


def test_facts_and_window_statistics_match_the_pre_migration_oracle(session, tmp_path):
    path = capture(tmp_path / 'facts.sys', events())
    facts = oracle_facts(path)
    [reference] = oracle_query(facts)
    actual = result_for(execute(path))
    assert {state: int(value) for state, value in actual['states_ns'].items()} == \
        {state: int(value) for state, value in reference['states_ns'].items()}
    assert int(actual['unknown_ns']) == int(reference['unknown_ns'])
    assert int(actual['start_ns']) == WINDOW['start_ns'] and int(actual['end_ns']) == WINDOW['end_ns']


def test_primary_conclusion_and_first_root_cause_match_the_oracle(session, tmp_path):
    path = capture(tmp_path / 'conclusion.sys', events())
    facts = oracle_facts(path)
    _result, primary = oracle_primary(facts)
    assert primary, '未完成：旧路径未给出结论对象，无法建立结论级对照'
    if primary.get('native_investigation_status') == 'unsupported_scope':
        pytest.fail(
            '未完成：旧路径在本输入上只给出 unsupported_scope／%s（%s），无法与新单次调用的结论对照。'
            '需要可为旧路径提供帧范围观察的输入，或由集成 Agent 确认该范围差异是有意的。'
            % (primary.get('status'), primary.get('reason')))
    actual = result_for(execute(path))['primary_conclusion']
    assert actual['state'] == primary['state']
    assert actual['mechanism'] == primary.get('mechanism')
    assert actual['status'] == primary.get('status')
    # Impact statistics must agree; the first root cause keeps its name and order.
    assert int(actual['candidate_impact_ns']) == int(primary.get('candidate_impact_ns') or 0)


def test_native_call_does_not_reenter_python_intermediate_analysis(session, tmp_path, monkeypatch):
    """A behavioural detector, not a call count.

    Every Python stage that used to sit between input and verdict — parsing,
    fact/index queries, frame finding, correlation, root-cause rules, pipeline
    projection — is replaced with a failure. The single call must still return
    conclusions, and they must be the same ones it returned unpatched.
    """
    path = capture(tmp_path / 'no-python.sys', events())
    baseline = execute(path)
    import perfsage.sys_trace as decoder
    import perfsage.native_trace as legacy
    import perfsage.trace_pipeline_vnext as pipeline
    import perfsage.analysis.rules as rules
    import perfsage.analysis.pipeline as analysis_pipeline
    import perfsage.analysis.frame_kernel as frame_kernel
    import perfsage.analysis.mechanisms as mechanisms
    import perfsage.analysis.explanations as explanations

    def forbidden(*args, **kwargs):
        pytest.fail('单次执行期间回到了 Python 中间分析入口')

    targets = [(decoder, ('snapshot', 'scan', 'TextTraceSession', '_metadata')),
               (legacy, ('TextTraceSession',)),
               (pipeline, ('snapshot', 'query_snapshot', '_native_source_batches')),
               (rules, ('analyze_observation', 'plan_evidence_query')),
               (analysis_pipeline, ('analyze_observation', 'investigate', 'investigate_many')),
               (frame_kernel, ('analyze',)),
               (mechanisms, ('frame_mechanism_hypotheses', 'build_frame_mechanism_context')),
               (explanations, ('investigate', 'investigate_many'))]
    for module, names in targets:
        for name in names:
            if hasattr(module, name):
                monkeypatch.setattr(module, name, forbidden, raising=True)
    again = execute(path)
    differences = differing_fields(without_timing(baseline), without_timing(again))
    assert not differences, (
        '修改 Python 中间分析入口后结论发生变化（%s），说明单次调用仍依赖 Python 参与推导过程'
        % '、'.join(differences[:8]))


def test_repeated_runs_are_deterministic(session, tmp_path):
    """Same input, policy and kernel must give the same conclusions.

    Wall-clock instrumentation is allowed to differ; anything else is not.
    """
    path = capture(tmp_path / 'determinism.sys', events())
    first, second = execute(path), execute(path)
    differences = differing_fields(without_timing(first), without_timing(second))
    assert not differences, '重复运行结论不一致（除计时字段外）：%s' % '、'.join(differences[:8])


def test_missing_evidence_stays_unknown(session, tmp_path):
    """A window with no scheduler evidence must not become normal or excluded."""
    rows = events() + [(37_000_000, 'print', 1, dict(buf='B|1|unclosed')),
                       (38_000_000, 'print', 1, dict(buf='E'))]
    path = capture(tmp_path / 'unknown.sys', rows)
    empty = dict(WINDOW, start_ns=900_000_000_000, end_ns=900_036_000_000)
    result = result_for(execute(path, windows=[empty]))
    states = {state: int(value) for state, value in result['states_ns'].items()}
    assert sum(states.values()) == 0
    assert int(result['unknown_ns']) > 0, '缺少证据必须保留未知，不能转为正常或已排除'
    assert result['primary_conclusion']['status'] in ('insufficient', 'unknown')


def test_budget_exhaustion_and_cancellation_keep_their_semantics(session, tmp_path):
    path = capture(tmp_path / 'budget.sys', events())
    with pytest.raises(ValueError, match='event budget'):
        execute(path, source_overrides=dict(max_events=1))
    with pytest.raises(ValueError, match='cancelled'):
        execute(path, cancelled=ctypes.c_uint32(1))


def test_invalid_input_leaves_no_partial_conclusion(session, tmp_path):
    """One invalid request yields no conclusions at all, not a partial set."""
    path = capture(tmp_path / 'invalid.sys', events())
    with pytest.raises(ValueError, match='window'):
        execute(path, windows=[dict(WINDOW), dict(WINDOW, start_ns=9, end_ns=8)])
    with pytest.raises(ValueError, match='window'):
        execute(path, windows=[dict(WINDOW), dict(WINDOW, source=99)])


def test_target_baseline_sources_and_multiple_execution_identities(session, tmp_path):
    """Both sides and several execution identities must be comparable in one unit."""
    target = capture(tmp_path / 'target.sys', events())
    baseline = capture(tmp_path / 'baseline.sys', events())
    sources = [dict(path=target, identity='target-1', execution_identity='case-a', side=0),
               dict(path=baseline, identity='baseline-1', execution_identity='case-a', side=1)]
    from perfsage.native_analysis import execute as native_execute
    document = native_execute(sources, [dict(WINDOW), dict(WINDOW, source=1)],
                              unit_identity='case-execution-batch')
    results = document.get('results') or []
    assert len(results) == 2, '目标与基线两个来源必须各自给出结论'
    assert all('primary_conclusion' in row for row in results)


def test_production_sys_unit_matches_oracle_states_and_first_root(session,tmp_path):
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.configuration import load_configuration
    source_path=capture(tmp_path/'production-parity.sys',events())
    raw=oracle_facts(source_path)
    reference,primary=oracle_primary(raw)
    config=load_configuration();config['jank_detection']['mode']='external'
    for key in ('llm','codrax','trace_streamer','io_conversion'):config[key]['enabled']=False
    source=dict(source_id='target',path=str(source_path),format='openharmony_sys',sha256=hashlib.sha256(source_path.read_bytes()).hexdigest(),side='target',status='observed')
    metric=dict(metric_id='metric',record_id='metric',source_id='target',metric_kind='jank',
        metric_definition_id='equivalence',definition_revision='1',side='target',count=1,
        scope={},sample_id='sample',locations=[dict(trace_id=source_path.name,thread_id=1,unit='ns',
            start=WINDOW['start_ns'],end=WINDOW['end_ns'])])
    manifest=dict(run_id='production-parity',config=config,sources=[source],metrics=[metric],local_scopes=[])
    request=_request(manifest,'production-parity','frozen',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    outcome=native_unit.execute(request)
    assert outcome['analysis']['status']=='succeeded'
    [actual]=outcome['analysis']['findings']
    assert actual['states_ns']==reference['states_ns']
    assert actual['unknown_ns']==reference['unknown_ns']
    assert actual['primary_conclusion']==actual['hypotheses'][0]
    for key in ('state','mechanism','status','candidate_impact_ns'):
        assert actual['primary_conclusion'].get(key)==primary.get(key),key
