"""Presentation-only identities; never alter per-frame facts or decisions."""
import re


_NUMBER = re.compile(r'(?<![A-Za-z0-9_])(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?)(?![A-Za-z0-9_])')


def cause_cluster_key(title):
    """Ignore numeric instance values, retaining function and mechanism names.

    Keep embedded name digits (e.g. GLES2/GLES3) distinct. The caller retains
    the first original title for display and all original evidence in details.
    """
    return _NUMBER.sub('{n}', str(title or ''))
