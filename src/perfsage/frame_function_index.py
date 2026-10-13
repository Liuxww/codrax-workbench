"""Batch-owned function accelerators; facts and matching policy stay unchanged."""
from collections import Counter, defaultdict
from .aosp_frame_identity import DRAW_FRAME


class FrameFunctionIndex:
    """Lazily index referenced rows, never persist or copy a whole Trace."""
    def __init__(self, functions):
        self.functions=functions
        self.threads={}
        self._draws=None
        self._thread_draws={}

    def thread_draws(self, tid):
        """Borrow exact drawFrame-ID candidates without reparsing every query."""
        rows=self.functions.get(str(tid),self.functions.get(tid,[]))
        entry=self._thread_draws.get(tid)
        if entry is None or entry[0] is not rows or entry[1]!=len(rows):
            from .aosp_frame_identity import frame_id
            groups=defaultdict(list)
            for row in rows:
                identity=frame_id(row.get('name'),render=True)
                if identity is not None:groups[identity].append(row)
            entry=(rows,len(rows),groups)
            self._thread_draws[tid]=entry
        return entry[2]

    def thread(self, tid):
        tid=int(tid)
        if tid not in self.threads:
            from .frame_behavior_context import anchor_name
            original=self.functions.get(str(tid),self.functions.get(tid,[]))
            rows=sorted(original,key=lambda row:row['start_ns'])
            templates=[anchor_name(row.get('name') or '') for row in rows]
            children=defaultdict(list)
            for row in original:children[row.get('parent_id')].append(row)
            self.threads[tid]=(rows,[row['start_ns'] for row in rows],templates,
                Counter(name for row,name in zip(rows,templates) if row.get('parent_id') is None),children)
        return self.threads[tid]

    def draws(self):
        if self._draws is None:
            self._draws=defaultdict(list)
            for tid,rows in self.functions.items():
                for row in rows:
                    match=DRAW_FRAME.search(str(row.get('name') or ''))
                    if match:self._draws[int(match.group(1))].append((int(tid),row))
        return self._draws
