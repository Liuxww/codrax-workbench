from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List


@dataclass
class StageEvent:
    analysis_id: str
    frame_key: str
    stage: str
    status: str
    duration_ms: float = 0.0
    item_count: int = 0
    error_code: str = ""
    degradation_reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AnalysisManifest:
    analysis_id: str
    analysis_mode: str
    input_schema_version: str = "2.1"
    perfsage_version: str = ""
    knowledge_version: str = ""
    template_version: str = ""
    config_fingerprint: str = ""
    code_index_id: str = ""
    started_at: str = ""
    completed_at: str = ""
    status: str = "partial"
    events: List[StageEvent] = field(default_factory=list, repr=False)

    def add_event(self, event: StageEvent) -> None:
        if event.analysis_id != self.analysis_id:
            raise ValueError("stage event analysis_id does not match manifest")
        self.events.append(event)

    def to_dict(self, include_events: bool = False) -> Dict[str, Any]:
        value = asdict(self)
        events = value.pop("events")
        if include_events:
            value["events"] = events
        return value
