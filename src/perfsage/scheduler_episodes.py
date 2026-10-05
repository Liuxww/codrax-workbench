"""Narrow scheduler episode candidates without changing classification policy."""
from bisect import bisect_left, bisect_right
from collections import defaultdict


class ClosedEpisodeIndex:
    def __init__(self, rows, state):
        exact=defaultdict(list)
        intervals=[]
        for position,row in enumerate(rows):
            if row[2]!=state:continue
            left,right=int(row[0]),int(row[1])
            exact[left,right].append(position)
            intervals.append((left,right,position))
        intervals.sort()
        maximum=[]
        for _,right,_ in intervals:
            maximum.append(max(maximum[-1],right) if maximum else right)
        self.exact=exact
        self.intervals=intervals
        self.starts=[row[0] for row in intervals]
        self.maximum=maximum

    def take_exact(self, available, start, end):
        candidates=[i for i in self.exact.get((int(start),int(end)),()) if i in available]
        if not candidates:return None
        # Valid scheduler histories have unique endpoints. For malformed
        # duplicates, preserve the original set traversal's tie choice.
        position=(candidates[0] if len(candidates)==1 else
                  next(i for i in available if i in candidates))
        available.remove(position)
        return position

    def candidates(self, available, stamp, tolerance):
        positions=set()
        left=bisect_right(self.maximum,stamp)
        right=bisect_right(self.starts,stamp)
        for start,end,position in self.intervals[left:right]:
            if end>stamp:positions.add(position)
        left=bisect_left(self.starts,stamp-tolerance)
        right=bisect_right(self.starts,stamp+tolerance)
        positions.update(position for _,_,position in self.intervals[left:right])
        return positions & available
