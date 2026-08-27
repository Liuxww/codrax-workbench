"""Optional FastAPI transport. Install with: pip install -e .[api]"""

from __future__ import annotations

from .config import Settings
from .model import MockModelClient, OpenAICompatibleClient
from .schemas import IssueCard
from .workflow import OptimizationWorkflow

try:
    from fastapi import FastAPI, HTTPException
except ImportError as exc:  # pragma: no cover
    raise RuntimeError("Install the 'api' extra to use perfsage.api") from exc


app = FastAPI(title="PerfSage", version="0.1.0")


@app.get("/health")
def health():
    return {"status": "ok", "version": "0.1.0"}


@app.post("/v1/analyze")
def analyze(payload: dict, mock: bool = False):
    try:
        settings = Settings.from_env()
        model = MockModelClient() if mock else OpenAICompatibleClient(settings)
        result = OptimizationWorkflow(model=model, settings=settings).run(IssueCard.from_dict(payload))
        return result.to_dict()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

