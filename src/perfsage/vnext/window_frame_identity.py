"""Recorded process identities for window frame ownership, without name guesses."""


def frame_processes(raw, frame):
    tid=str(frame['thread_id'])
    pid=frame.get('process_id') or (raw.get('thread_process_ids') or {}).get(tid)
    aliases=(raw.get('_thread_process_aliases') or {}).get(tid) or []
    return ({int(pid)} if pid else set()) | {int(value) for value in aliases if value}
