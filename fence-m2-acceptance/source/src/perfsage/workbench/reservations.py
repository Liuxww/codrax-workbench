"""One-shot execution reservations, independent of analysis/Trace time ranges."""
from datetime import datetime, timedelta, timezone
import re
import time

from .contracts import WorkbenchError

CHINA = timezone(timedelta(hours=8))


def execution_time(value, replay=False):
    if value is None:
        return None
    try:
        if not isinstance(value, str) or len(value) > 64:
            raise ValueError()
        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if date.tzinfo is None:
            raise ValueError()
        stamp = date.timestamp()
        if not replay and not time.time() < stamp <= time.time() + 366 * 86400:
            raise ValueError()
        return stamp
    except (ValueError, OverflowError):
        raise WorkbenchError('invalid_schedule', message='预约时间需包含时区，晚于现在且在一年以内。') from None


def requested_schedule(message, now=None):
    """Only explicit calendar dates/today/tomorrow with a clock are inferred."""
    if not any(word in message for word in ('预约', '定时', '明天', '后天')) and not re.search(r'(?:今天|\d{4}-\d{2}-\d{2})\s*(?:上午|下午|晚上|中午)?\s*\d{1,2}(?:[:：]|点)', message):
        return None
    match = re.search(r'(\d{4}-\d{2}-\d{2}|今天|明天|后天)\s*(上午|下午|晚上|中午)?\s*(\d{1,2})(?:[:：](\d{2})|点(?:(\d{1,2})分|半)?)', message)
    if not match:
        raise WorkbenchError('invalid_schedule', message='请明确预约日期和时间，例如“明天上午9点”或“2026-10-12 09:00”（北京时间）。')
    current = now or datetime.now(CHINA)
    day, period, hour, minute, minute_cn = match.groups()
    hour = int(hour)
    if period in ('下午', '晚上', '中午') and hour < 12:
        hour += 12
    if period == '上午' and hour == 12:
        hour = 0
    try:
        date = (current + timedelta(days={'今天': 0, '明天': 1, '后天': 2}[day])).date() if day in ('今天', '明天', '后天') else datetime.strptime(day, '%Y-%m-%d').date()
        result = datetime(date.year, date.month, date.day, hour, int(minute or minute_cn or (30 if '半' in match[0] else 0)), tzinfo=CHINA)
    except ValueError:
        raise WorkbenchError('invalid_schedule', message='预约日期或时间无效。') from None
    return result.isoformat()
