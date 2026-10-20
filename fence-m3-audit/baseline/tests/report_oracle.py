"""Small in-memory reference projection, never a production render entry."""
from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext.report import _render_projected


def render_chunks(result,transform=None):
    yield from _render_projected(adapt(result),result,transform)


def render(result):
    return ''.join(render_chunks(result))
