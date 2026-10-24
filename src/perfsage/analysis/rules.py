"""Saved-result labels and presentation only; analysis decisions belong to C++."""

import re

INVESTIGATION_VERSION='deterministic-investigation/46-scheduler-observations-presentation-integrity'



_CALLER_OFFSET_RE=re.compile(r'\+(?:0x)?[0-9a-fA-F]+(?:/(?:0x)?[0-9a-fA-F]+)*$')



_THREAD_INSTANCE_RULES=(
    (re.compile(r'^binder:[^_:\s]+_[0-9a-f]+$',re.I),'binder'),
    (re.compile(r'^hwbinder:[^_:\s]+_[0-9a-f]+$',re.I),'HwBinder'),
    (re.compile(r'^OS_IPC_\d+_\d+$',re.I),'OS_IPC'),
    (re.compile(r'^OS_FFRT_\d+_\d+$',re.I),'OS_FFRT'),
    (re.compile(r'^(CompThread|PresentFence)_[0-9]+$'),None),
    (re.compile(r'^(DDGRTask)__[0-9]+$'),None),
    (re.compile(r'^(dh-irq-bind|udk-irq|tppmgr-idle|keva)-[0-9]+$'),None),
    (re.compile(r'^(#tp-(?:default|io|scheduled))-[0-9]+$'),None),
    (re.compile(r'^(#pty-(?:wqp|twqp))-[0-9]+-t$'),None),
    (re.compile(r'^(ledThreadPool)-[0-9]+$'),None),
    (re.compile(r'^(#pool)-[0-9]+-thread$'),None),
)



def normalize_caller_symbol(value):
    """Drop address offsets while retaining the stable caller symbol."""
    return _CALLER_OFFSET_RE.sub('',str(value or '').strip())



def normalize_thread_name(value):
    """Remove volatile worker-instance ids while preserving semantic numbers."""
    name=str(value or '').strip()
    for pattern,replacement in _THREAD_INSTANCE_RULES:
        match=pattern.fullmatch(name)
        if match:return replacement or match.group(1)
    return name
