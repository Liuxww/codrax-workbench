"""Shared AOSP main/render frame identity, independent of thread comm names."""
import re

DO_FRAME = re.compile(r'^\s*(?:H:)?(?:Choreographer[#.]doFrame|doFrame)\s+(\d+)\b',re.I)
DRAW_FRAME = re.compile(r'(?:^|[#.: ])(?:syncAndDrawFrame|drawFrames?)\s+(\d+)\b',re.I)

PACKAGE_COMM = re.compile(r'^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+$')


def application_frame_thread_name(name):
    """Package-shaped kernel comm, including truncated package suffixes.

    Unknown comms must be recovered before rejecting a candidate. This is a
    candidate filter, not proof of process ownership. Worker threads remain
    available as blocking/rendering evidence, but not application frame roots.
    """
    name = str(name or '').strip()
    # Kernel comm is the package's trailing 15 characters. The cut can land
    # exactly on a dot (e.g. .ugc.aweme.lite); it is still a package suffix.
    package_name = name[1:] if name.startswith('.') else name
    return name in ('', '<...>') or (name.casefold() != 'android.anim'
                                    and PACKAGE_COMM.fullmatch(package_name) is not None)


def application_frame_thread(raw, tid):
    names = raw.get('thread_names') or {}
    return application_frame_thread_name(names.get(str(tid), names.get(int(tid))))


def frame_id(name, *, render=False):
    match=(DRAW_FRAME if render else DO_FRAME).search(str(name or ''))
    return int(match.group(1)) if match else None


def same_frame(main_name, render_name):
    identity=frame_id(main_name)
    return identity is not None and identity==frame_id(render_name,render=True)
