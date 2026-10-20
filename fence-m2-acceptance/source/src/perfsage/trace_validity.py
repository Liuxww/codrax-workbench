"""Whole-input validity; absence of frames in a selected window is not invalid."""
import re


class InvalidTraceError(ValueError):
    """Neither reader obtained usable events from the complete input."""


def require_native_events(raw):
    if raw.get('event_count',0) or any(raw.get(key) for key in
            ('functions','states','wakes','cpu_frequencies','present_signals')):
        return
    raise InvalidTraceError('Trace contains no usable events')


def notice(count):
    return '存在 %d 份无效 Trace，已跳过；这些数据未参与性能统计。'%count if count else ''


def annotate_report(html,count):
    if not count:return html
    banner='<aside role="status" style="margin:16px;padding:12px 16px;border-radius:12px;background:#fff8e8;color:#735500">'+notice(count)+'</aside>'
    return re.sub(r'(<body\b[^>]*>)',lambda match:match.group(1)+banner,html,count=1,flags=re.I)


def save_notice(directory,count):
    from pathlib import Path
    from .report_recovery import atomic_json
    atomic_json(Path(directory)/'input-notice.json',dict(invalid_traces=count,message=notice(count)),ensure_ascii=False)
