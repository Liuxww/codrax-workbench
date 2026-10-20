"""Invocation-owned external display projections, bound to one result generation."""
from .external_rows import JsonRows


class PreparedReportFrames:
    def __init__(self,directory):
        self.rows=JsonRows(directory=directory)
        self.positions={};self.identity=None

    def add(self,position,frames):
        if self.identity is not None:raise ValueError('prepared report frames are sealed')
        if position in self.positions:raise ValueError('duplicate prepared frame position')
        self.positions[position]=len(self.rows)
        self.rows.append_row(frames)

    def bind(self,identity):
        if self.identity is not None:raise ValueError('prepared report frames are already bound')
        self.identity=tuple(identity)

    def get(self,position,identity):
        if self.identity!=tuple(identity):raise ValueError('prepared report frame generation changed')
        offset=self.positions.get(position)
        return None if offset is None else self.rows[offset]

    def close(self):self.rows.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
