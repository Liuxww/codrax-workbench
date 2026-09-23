"""Measured call states, never inferred from a function name."""
LABELS = {'running':'Running执行', 'runnable':'Runnable等待CPU',
          'sleep':'Sleep等待', 'd':'D状态阻塞', 'io':'IO等待'}


def state_change_title(name, pairs):
    known=[p for p in (pairs or []) if p.get('target') and p.get('baseline')]
    parts=[]
    for state,label in LABELS.items():
        values=[p['target']['states_ms'][state]-p['baseline']['states_ms'][state]
                for p in known if state in p['target'].get('states_ms',{})
                and state in p['baseline'].get('states_ms',{})]
        if values and min(values)>1e-6:
            fmt=lambda v:('%.2f' % v).rstrip('0').rstrip('.')
            span=fmt(min(values)) if min(values)==max(values) else fmt(min(values))+'～'+fmt(max(values))
            parts.append(label+'增加 '+span+' ms'+('（已核查样本）' if len(values)<len(known) else ''))
    return name+' 调用区间'+ '，'.join(parts) if parts else None


def call_action(name, profiles):
    states={s for p in profiles if p for s,v in p.get('states_ms',{}).items() if v>0}
    if states-{'running'}:
        return ('核查%s调用区间的等待和阻塞来源：Sleep沿唤醒链定位上游线程，Runnable检查CPU调度，'
                'D/IO状态检查阻塞请求；不能把等待时间归因于该函数自身计算负载。' % name)
    if states=={'running'}:
        return '核查%s调用区间的Running执行及子调用，定位实际执行工作与输入规模；区间Running包含子调用，不等于函数自身独占CPU时间。' % name
    return '检查并补充%s调用区间的Running、Runnable、Sleep及D/IO状态和唤醒链；当前经过时间不能判断是执行变重还是被阻塞。' % name
