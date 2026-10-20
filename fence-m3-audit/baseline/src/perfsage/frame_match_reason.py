"""Short report explanations; detailed matching diagnostics remain unchanged."""


def match_reason(match):
    if match.get('reason_summary'):
        return match['reason_summary']
    reasons = [str(row) for row in match.get('reasons') or []]
    position = match.get('position_evidence') or {}
    anchor = match.get('event_anchor') or {}
    conflict = bool(match.get('position_conflict_baseline_frame_key'))
    event = anchor.get('semantic_identity') or anchor.get('name') or position.get('event')
    identity = anchor.get('event_identity') or []
    if anchor.get('semantic_confirmed') and identity:
        event = '%s（%s）' % (identity[0], anchor.get('semantic_identity') or '同一事件')
    if not conflict and position.get('basis') in ('first_main_frame', 'first_drawing_frame'):
        label = '首个绘制帧' if position['basis'] == 'first_drawing_frame' else '首帧'
        return '相同%s后的%s' % (event or '输入／resume事件', label)
    if not conflict and position.get('basis') == 'near_paired_event':
        return '基于共同%s事件附近的位置' % (event or '关键')
    shared = next((r.split('：', 1)[1] for r in reasons if r.startswith('双侧局部共有点位：')), '')
    if shared:
        summary = '基于共同%s点位' % '、'.join(shared.split('、')[:2])
    elif event:
        summary = '同一%s事件区间内的行为对应' % event
    elif any('生命周期阶段及顺序一致' in r for r in reasons):
        summary = '生命周期阶段及顺序一致，绘制行为对应'
    else:
        summary = '绘制行为与前后事件顺序对应'
    if conflict or any('不声称唯一' in r for r in reasons):
        summary += '（存在近似候选）'
    return summary
