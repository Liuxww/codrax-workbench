



def _line(tid, process, second, tag, marker):
    return ('worker-%d (%d) [000] .... %.6f: tracing_mark_write: %s|%d|%s\n' %
            (tid,process,second,tag,process,marker))








