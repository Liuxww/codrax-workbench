"""Read-only entry checks and summaries; analysis decisions stay in the engine."""
from collections import Counter
import json
from pathlib import Path


def effective_configuration(args, window=False, config=None):
    from .configuration import load_configuration, configuration_sources
    config = load_configuration(args.config) if config is None else config
    sources = configuration_sources(args.config)
    repository = sources['user_config']
    default = sources['default_config']
    detection = config.get('jank_detection') or {}
    return dict(default_config=str(default.resolve()), user_config=str(repository.resolve()) if repository.is_file() else None,
                override_config=str(Path(args.config).resolve()
                                    ) if args.config else None,
                mode=args.kind if window else getattr(
                    args, 'jank_mode', None) or detection.get('mode', 'external'),
                workers=args.workers if args.workers is not None else config.get(
                    'workers', 8),
                backend=args.backend or config.get('backend', 'numpy'),
                refresh_hz=getattr(args, 'refresh_hz', None) or detection.get(
                    'refresh_hz', 60),
                workspace=str(Path(args.workspace).resolve()))


def preflight(args, window=False, config=None):
    from .phase_progress import PhaseProgress
    with PhaseProgress('preflight',message='运行前检查',target_files=0,baseline_files=0,checked_files=0) as progress:
        return _preflight(args,window,config,progress)


def _preflight(args,window,config,progress):
    """No parsing or tool invocation: do not pay the full extraction cost twice."""
    from .configuration import load_configuration
    config = load_configuration(args.config) if config is None else config
    messages = []
    if window:
        from .window_inputs import read_windows
        rows = read_windows(args.excel, default_application=args.app_name,
                            trace_root=getattr(args, 'trace_root', None))
        paths = list(dict.fromkeys(row['trace'] for row in rows))
        for path in paths:
            if not path.startswith(('http://', 'https://')) and not Path(path).is_file():
                raise ValueError('窗口引用的 Trace 不存在：'+path)
        remote = sum(path.startswith(('http://', 'https://'))
                     for path in paths)
        if remote:
            messages.append('远程 Trace 的可下载性将在下载阶段检查')
        return dict(trace_files=len(paths), windows=len(rows), remote_files=remote, messages=messages)
    from .importer import _trace_candidate, _directory_candidates
    paths = []
    totals=dict(target=0,baseline=0);checked=0
    for side,value in [('target',value) for value in args.inputs]+[('baseline',value) for value in args.baseline]:
        progress.update(side=side,current=str(value))
        root = Path(value)
        if not root.exists():
            raise ValueError('输入路径不存在：'+str(root))
        found = ([root] if _trace_candidate(root,config.get('trace_conversion')) else []) if root.is_file() else _directory_candidates(root,config.get('trace_conversion'),
            lambda directory,count:progress.update(current=str(directory),**{side+'_files':totals[side]+count}))
        if not found:
            raise ValueError('输入中没有可识别的 Trace 文件：'+str(root))
        totals[side]+=len(found)
        progress.update(**{side+'_files':totals[side]})
        for path in found:
            progress.update(current=str(path),checked_files=checked)
            if path.stat().st_size==0:raise ValueError('输入中存在空 Trace 文件：'+str(root))
            checked+=1
        progress.update(checked_files=checked)
        paths.extend(found)
    if args.metrics and not Path(args.metrics).is_file():
        raise ValueError('外部指标文件不存在：'+args.metrics)
    provider = args.provider or args.provider_module
    if provider and provider.endswith('.py') and not Path(provider).is_file():
        raise ValueError('Provider 文件不存在：'+provider)
    workers = args.workers if args.workers is not None else config.get(
        'workers', 8)
    if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= 64:
        raise ValueError('workers 必须是 1 到 64 的整数')
    if (args.backend or config.get('backend', 'numpy')) not in ('python', 'numpy', 'cpp'):
        raise ValueError('backend 必须是 python、numpy 或 cpp')
    mode = args.jank_mode or (config.get(
        'jank_detection') or {}).get('mode', 'external')
    tools = args.tool_dir or Path(__file__).resolve().parents[3]/'local_tools'
    if mode == 'external' and not (args.provider or args.provider_module or args.metrics or (tools/'external_jank.py').is_file()):
        messages.append(
            'external 口径未接入帧标签来源；丢帧分析可能为空。请配置 Provider、外部指标或 external_jank 工具')
    for name, label in [('scope_catalog', '用例和操作序列'), ('io_file_map', 'IO 文件映射')]:
        if name == 'io_file_map' and (config.get('io_conversion') or {}).get('enabled'):
            continue
        if not (tools/(name+'.py')).is_file():
            messages.append(label+'工具未安装；对应接入信息可能缺失')
    return dict(trace_files=len(set(paths)), messages=messages)


def completion_summary(data, window=False):
    if window:
        rows = data.get('windows') or []
        if 'startups' in data:
            return dict(unit='startup_windows', analyzed=len(rows), startup_count=len(data['startups'] or []),
                        matched=sum(row.get('status') ==
                                    'matched' for row in rows),
                        unresolved=sum(row.get('status') !=
                                       'matched' for row in rows),
                        reasons=dict(Counter(row.get('status', 'unknown') for row in rows)))
        from ..analysis.model_candidates import is_llm_candidate
        def supported(row):
            # Observed frames/click context are not a causal explanation.
            findings=row.get('findings') or []
            roots=[h for f in findings if isinstance(f,dict) for h in
                   (f.get('hypotheses') or [f])]
            return any(h.get('status',h.get('evidence_status'))=='supported' and not is_llm_candidate(h)
                       for h in roots) or (row.get('diagnostic_reason')=='supported_cause' and not findings)
        explained = sum(supported(row) for row in rows)
        reasons = Counter(row.get('diagnostic_reason') or row.get(
            'status', 'unknown') for row in rows)
        return dict(unit='windows', analyzed=len(rows), explained=explained,
                    unresolved=len(rows)-explained, reasons=dict(reasons), startup_count=len(data.get('startups') or []))
    sources = data.get('sources') or []
    metrics = [m for m in data.get('metrics') or [] if m.get(
        'metric_kind') == 'jank' and m.get('side') == 'target']
    count = sum(m.get('count', 1) for m in metrics)
    findings = [f for f in data.get('findings') or [] if f.get(
        'metric_kind') == 'jank' and f.get('side') == 'target']
    from ..analysis.results import _display_hypothesis, _hypothesis_title
    explained = sum(f.get('count', 1) for f in findings if _display_hypothesis(f).get('status') == 'supported'
                    and _hypothesis_title(_display_hypothesis(f)) != '原因待确认')
    reasons = Counter(s.get('jank_detection', {}).get('reason') or s.get('error') or s.get('status')
                      for s in sources if s.get('status') != 'observed' or s.get('jank_detection', {}).get('reason'))
    return dict(unit='frames', input_files=len(sources), valid_files=sum(s.get('status') == 'observed' for s in sources),
                anomalies=count, explained=min(count, explained), unresolved=max(0, count-explained), reasons=dict(reasons),
                result_state='anomalies_detected' if count else 'no_anomalies_detected_with_current_mode',
                note=None if count else '当前口径未识别异常，不代表已证明没有性能问题；请检查数据及检测诊断')


def completion_message(summary):
    if summary['unit'] == 'frames':
        text = '分析完成：有效 Trace %d/%d，异常 %d，已解释 %d，待确认 %d。' % (
            summary['valid_files'], summary['input_files'], summary['anomalies'], summary['explained'], summary['unresolved'])
        if summary.get('note'):
            text += ' '+summary['note']
    elif summary['unit'] == 'startup_windows':
        text = '分析完成：启动窗口 %d，匹配 %d，未匹配 %d。' % (
            summary['analyzed'], summary['matched'], summary['unresolved'])
    else:
        text = '分析完成：窗口 %d，已解释 %d，待确认 %d。' % (
            summary['analyzed'], summary['explained'], summary['unresolved'])
    if summary.get('reasons'):
        text += ' 检测及接入诊断：'+json.dumps(summary['reasons'], ensure_ascii=False)
    return text


def latest_run(workspace, resumable=False):
    root = Path(workspace).resolve()
    candidates = []
    paths = [root]+list(root.iterdir()) if root.is_dir() else []
    for path in paths:
        if not path.is_dir():
            continue
        manifest = path/'import.json'
        window = path/'result.json'
        artifact = manifest if manifest.is_file(
        ) else window if window.is_file() and not resumable else None
        if artifact is None:
            continue
        try:
            data = json.loads(artifact.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                continue
            if artifact == manifest and data.get('schema') != 'perfsage-vnext-import/1':
                continue
            if artifact == window and not isinstance(data.get('windows'), list):
                continue
            created = float(data.get('created', artifact.stat().st_mtime))
            candidates.append((created, str(path), path))
        except (OSError, ValueError, TypeError):
            continue
    if not candidates:
        raise ValueError(
            '输出目录中没有'+('可恢复的完整 Trace 运行' if resumable else '有效运行')+'：'+str(root))
    return max(candidates)[2]


def window_command_result(summary, report, kind):
    result = dict(status=summary.get('status', 'completed'), report=str(report),
                  result=str(report.parent/'result.json'), summary=completion_summary(summary, window=True))
    if kind == 'startup':
        result.update(startup_count=len(summary.get('startups', [])),
                      unresolved_count=sum(item.get('status') == 'application_unresolved'
                                           for item in summary.get('windows', [])))
    elif kind == 'fence-gap':
        from collections import Counter
        result['diagnostic_reasons'] = dict(Counter(
            row.get('diagnostic_reason', 'unknown') for row in summary.get('windows', [])))
        result['unresolved_windows'] = [dict(
            row=row['window']['row'],
            start_ms=row['window']['start_ms'], end_ms=row['window']['end_ms'],
            conclusion=row.get('conclusion'),
            diagnostic_reason=row.get('diagnostic_reason'),
            diagnostic_detail=row.get('diagnostic_detail'),
            frame_decision=(row.get('frame_decision') or {}).get('kind'),
            unresolved_diagnostics=row.get('unresolved_diagnostics') or [])
            for row in summary.get('windows', [])
            if row.get('diagnostic_reason') in (
                'buffer_submitted_fence_cause_unlinked', 'frame_cause_not_supported',
                'scheduler_evidence_missing', 'long_frame_query_empty',
                'supported_mechanism_title_unmapped', 'render_frame_id_unavailable',
                'application_renderthread_unmatched', 'application_frame_not_found')]
        result['renderthread_unmatched_details'] = dict(Counter(
            row.get('diagnostic_detail', 'unknown') for row in summary.get('windows', [])
            if row.get('diagnostic_reason') == 'application_renderthread_unmatched'))
    return result
