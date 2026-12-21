"""Display saved native application checks; never infer an analysis outcome."""


def application_checks(result):
    rows=[]
    for source in (result.get('frame_inventory') or {}).get('source_counts',[]):
        check=source.get('application_check')
        if not isinstance(check,dict):continue
        app=check.get('requested_application','指定应用')
        issue='启动过程' if check.get('analysis_kind')=='startup' else '达到当前检测条件的丢帧'
        status=check.get('status')
        # RS is an analysis domain, not an application missing from the UI population.
        if (app=='render_service' and check.get('analysis_kind')=='trace'
                and status=='insufficient_evidence' and check.get('selection')=='default_analysis'):
            continue
        if status=='observed' and check.get('analysis_kind')=='fence-gap':
            message=f'已检查 {app}：已定位指定应用的窗口分析范围，对应窗口分析该应用及关联流水线；未匹配的窗口保留默认结果。'
        elif status=='observed':message=f'已检查 {app}：观测到{issue}，本 Trace 仅分析该应用。'
        elif status in ('no_startup_observed','no_jank_observed','application_not_observed'):
            message=f'已检查 {app}：本 Trace 未观测到该应用的{issue}，以下保留默认分析结果。'
            if status=='application_not_observed':message+=' Trace 中未识别到该应用。'
        elif status=='startup_evidence_incomplete':
            message=f'已检查 {app}：观测到部分启动线索，但缺少完整启动过程证据，无法确认；以下保留默认分析结果。'
        elif status=='application_identity_ambiguous':
            message=f'已检查 {app}：多个进程的包名后 15 位相同，无法唯一确认应用；以下保留默认分析结果。'
        elif status=='no_application_frame_in_window':
            message=f'已检查 {app}：本窗口未找到该应用可分析的帧或关联流水线，以下保留默认分析结果。'
        elif status in ('insufficient_evidence','source_unavailable'):
            message=f'已检查 {app}：Trace 或检测证据不足，无法确认该应用是否存在{issue}；以下保留默认分析结果。'
        else:continue
        rows.append(dict(check,message=message))
    return rows
