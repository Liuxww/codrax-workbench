"""Shared AOSP main/render frame identity, independent of thread comm names."""
import re

DO_FRAME = re.compile(r'^\s*(?:H:)?(?:Choreographer[#.]doFrame|doFrame)\s+(\d+)\b',re.I)
DRAW_FRAME = re.compile(r'(?:^|[#.: ])(?:syncAndDrawFrame|drawFrames?)\s+(\d+)\b',re.I)


def frame_id(name, *, render=False):
    match=(DRAW_FRAME if render else DO_FRAME).search(str(name or ''))
    return int(match.group(1)) if match else None


def same_frame(main_name, render_name):
    identity=frame_id(main_name)
    return identity is not None and identity==frame_id(render_name,render=True)
