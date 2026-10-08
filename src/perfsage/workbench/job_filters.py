"""Validated job query filters and fixed Beijing relative-day boundaries."""
from datetime import datetime, timedelta, timezone
import time
from .contracts import WorkbenchError

PERIODS = ('', 'today', 'today_morning', 'yesterday', 'yesterday_morning')
KINDS = ('', 'analysis')
BASES = ('created', 'started')


def relative_filters(message):
    period = ''
    if '今天' in message:period = 'today_morning' if any(x in message for x in ('早上', '上午')) else 'today'
    elif '昨天' in message:period = 'yesterday_morning' if any(x in message for x in ('早上', '上午')) else 'yesterday'
    return dict(period=period, kind='analysis' if '分析任务' in message else '',
                time_basis='started' if period and any(x in message for x in ('运行', '执行')) else 'created')


def query_filter(value, now=None):
    period, kind, basis = value.get('period', ''), value.get('kind', ''), value.get('time_basis', 'created')
    if period not in PERIODS or kind not in KINDS or basis not in BASES:
        raise WorkbenchError('invalid_job_filter')
    where, args = '', []
    if kind:where += ' AND j.kind=?';args.append(kind)
    if period:
        day = datetime.fromtimestamp(time.time() if now is None else now, timezone(timedelta(hours=8))).replace(hour=0, minute=0, second=0, microsecond=0)
        if period.startswith('yesterday'):day -= timedelta(days=1)
        end = day + timedelta(hours=12 if period.endswith('_morning') else 24)
        if basis == 'started':
            where += ' AND EXISTS (SELECT 1 FROM attempts t WHERE t.job_id=j.id AND t.started>=? AND t.started<?)'
        else:where += ' AND j.created>=? AND j.created<?'
        args.extend((day.timestamp(), end.timestamp()))
    return where, args
