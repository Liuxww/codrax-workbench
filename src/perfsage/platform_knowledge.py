"""Curated, source-backed platform semantics for Trace evidence planning.

Marker names identify *observed stages*, never frame identity or root cause.
The small registry is intentionally auditable; it does not claim to ingest every
page in the upstream documentation directories.
"""
from __future__ import annotations

from dataclasses import dataclass


OH_RENDER_SOURCE = (
    "https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/"
    "performance/common-trace-using-instructions.md"
)
OH_HITRACE_SOURCE = (
    "https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/dfx/hitrace.md"
)


@dataclass(frozen=True)
class TraceMarkerMeaning:
    marker: str
    phase: str
    subsystem: str
    source: str


# Only distinctive official names are included. Generic Layout/Commit/RenderFrame
# require platform and thread context and therefore stay in the generic path.
OPENHARMONY_FRAME_MARKERS = (
    TraceMarkerMeaning("OnVsyncEvent", "frame_schedule", "arkui", OH_RENDER_SOURCE),
    TraceMarkerMeaning("FlushVsync", "frame_schedule", "arkui", OH_RENDER_SOURCE),
    TraceMarkerMeaning("UITaskScheduler::FlushTask", "ui_traversal", "arkui", OH_RENDER_SOURCE),
    TraceMarkerMeaning("FlushLayoutTask", "ui_traversal", "arkui", OH_RENDER_SOURCE),
    TraceMarkerMeaning("FlushRenderTask", "render", "arkui", OH_RENDER_SOURCE),
    TraceMarkerMeaning("FrameNode::RenderTask", "render", "arkui", OH_RENDER_SOURCE),
    TraceMarkerMeaning("RSMainThread::ProcessCommand", "composition", "render_service", OH_RENDER_SOURCE),
    TraceMarkerMeaning("RSMainThread::DoComposition", "composition", "render_service", OH_RENDER_SOURCE),
    TraceMarkerMeaning("RSMainThread::CalcOcclusion", "composition", "render_service", OH_RENDER_SOURCE),
)


def frame_marker_meaning(name: str) -> TraceMarkerMeaning | None:
    """Recognize a distinctive official marker, allowing documented suffix args."""
    value = str(name or "").strip()
    for meaning in OPENHARMONY_FRAME_MARKERS:
        marker = meaning.marker
        if value.startswith(marker) and (len(value) == len(marker) or value[len(marker)] in " ["):
            return meaning
    return None


# Evidence planning is separate from claiming a mechanism. Missing tags mean
# unavailable evidence, not proof that a mechanism did not occur.
OPENHARMONY_DFX_TAGS = {
    "arkui_render": ("ace", "graphic"),
    "scheduler": ("sched",),
    "cpu_supply": ("sched", "freq"),
    "kernel_binder": ("binder", "sched"),
    "disk_io": ("disk", "sched"),
}


def required_trace_tags(platform: str, evidence_family: str) -> dict:
    """Return source-backed collection requirements, without inventing facts."""
    if platform not in {"openharmony", "harmony"}:
        return {"status": "not_defined", "tags": (), "source": None}
    tags = OPENHARMONY_DFX_TAGS.get(evidence_family)
    if tags is None:
        return {"status": "not_defined", "tags": (), "source": OH_HITRACE_SOURCE}
    return {"status": "defined", "tags": tags, "source": OH_HITRACE_SOURCE}
