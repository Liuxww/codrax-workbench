"""Present one verified callback's measured locks in the Workbench chat."""


def _milliseconds(duration_ns):
    return f'{duration_ns / 1_000_000:.6f}'.rstrip('0').rstrip('.') + ' ms'


def _span(wait):
    window = f"[{wait['start_ns']}, {wait['end_ns']}) ns"
    if wait.get('begin_line') is not None and wait.get('end_line') is not None:
        window += f"（裁片第 {wait['begin_line']} 至 {wait['end_line']} 行）"
    return window


def _reported_tid(wait):
    value = wait.get('owner_tid_raw')
    return None if value in (None, '', 0, '0', '-1', '18446744073709551615') else value


def render_frame_lock_answer(frame, measurement):
    """Use only paired lock markers scoped by the collector to this callback."""
    title = f"**帧 {frame['vsync_id']} 的锁等待核验**"
    callback = measurement.get('callback')
    if callback:
        window = f"[{callback['start_ns']}, {callback['end_ns']}) ns"
        scope = f"`{callback['name']}` 在线程 {callback['thread_id']} 上的实际窗口为 {window}。"
    else:
        window = f"[{frame['start_ns']}, {frame['end_ns']}) ns"
        scope = f"报告记录的线程为 {frame['thread_id']}，帧窗口为 {window}。"
    waits = measurement.get('waits', []) if measurement['status'] == 'ready' else []
    if not waits:
        reason = measurement.get('reason')
        detail = {
            'callback_identity_unavailable': '现有报告缺少可核对的帧号或平台回调身份。',
            'closed_anchor_not_found': '在选中线程和窗口内未找到该帧具有起止点的回调。',
            'ambiguous_closed_anchor': '采集中有多个符合帧号和窗口的回调，归属无法唯一确定。',
            'trace_capture_integrity_incomplete': '原始采集记录有缺失，无法可靠地核对回调。',
            'source_integrity_unavailable': '缺少原始采集完整性的依据。',
        }.get(reason, reason) or '该回调未记录可配对的锁竞争事件，采集覆盖不足以排除等待。'
        return '\n\n'.join((title, scope, f'1. **是否等锁 · 证据不足。** {detail}',
                            '2. **谁持锁 · 证据不足。** 缺少能把等待与持锁方绑定的锁记录。',
                            '3. **是否拖慢本帧 · 证据不足。** 缺少可归因于锁等待的回调阻塞区间。'))

    # A named holder and the largest measured sleep can belong to different locks.
    example = max(waits, key=lambda wait: (bool(wait.get('owner_name') or wait.get('owner_host_tid')),
                                           bool(_reported_tid(wait)), wait.get('blocked_ns') or 0))
    lines = [title, scope,
             f"1. **是否等锁 · 证据支持。** 回调内记录了 {len(waits)} 段有起止点的锁竞争。"
             f"其中 `{example['marker']}` 位于 {_span(example)}，"
             f"锁标记跨度为 {_milliseconds(example['end_ns'] - example['start_ns'])}。"]

    owner = example.get('owner_name')
    reported = _reported_tid(example)
    host = example.get('owner_host_tid')
    if owner or reported or host:
        parts = []
        if owner:
            parts.append(f'`{owner}`')
        if reported:
            parts.append(f'锁记录自报线程号 {reported}（产生该标记的命名空间）')
        if host:
            parts.append(f'已映射的宿主 TID {host}')
        description = '，'.join(parts)
        if example.get('holder_site'):
            description += f"，持锁调用点为 `{example['holder_site']}`"
        if example.get('wait_site'):
            description += f"，等待调用点为 `{example['wait_site']}`"
        lines.append(f'2. **谁持锁 · 证据支持。** 上述锁记录标明 {description}。' +
                     ('' if host else '对应宿主 TID 的映射证据不足。'))
    else:
        lines.append('2. **谁持锁 · 证据不足。** 该锁记录没有给出可核验的持锁方身份。')

    measured = [wait for wait in waits if (wait.get('blocked_ns') or 0) > 0]
    if measured:
        longest = max(measured, key=lambda wait: wait['blocked_ns'])
        intervals = longest.get('blocked_intervals') or []
        scheduler = ''
        if intervals:
            segment = max(intervals, key=lambda interval: interval['end_ns'] - interval['start_ns'])
            scheduler = (f"调度记录显示该线程在 [{segment['start_ns']}, {segment['end_ns']}) ns "
                         f"处于 {segment['state']} 状态。")
        lines.append('3. **是否拖慢本帧 · 证据支持。** '
                     f"同一回调线程执行 `{longest['marker']}` 时，在 {_span(longest)} 内实际阻塞了 "
                     f"{_milliseconds(longest['blocked_ns'])}。{scheduler}这是该段等待对本帧的局部影响。"
                     '仅凭此项，是否会错过显示截止时间仍证据不足。')
    elif all(wait.get('blocked_ns') == 0 for wait in waits):
        lines.append('3. **是否拖慢本帧 · 证据不足。** 已核对的锁标记与线程阻塞状态相交 0 ms，'
                     '当前记录无法量化其他形式的等待对回调的影响。')
    else:
        lines.append('3. **是否拖慢本帧 · 证据不足。** 锁标记位于回调内，已有调度记录还不能量化其造成的阻塞时长。')
    return '\n\n'.join(lines)
