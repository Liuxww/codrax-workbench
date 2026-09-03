from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from perfsage.config import Settings
from perfsage.model import OpenAICompatibleClient
from perfsage.solution_mining import SolutionMiningWorkflow


def log(message: str) -> None:
    print(time.strftime("%H:%M:%S") + " " + message, flush=True)


class Heartbeat:
    def __init__(self, case_id: str, interval_seconds: float):
        self.case_id = case_id
        self.interval_seconds = interval_seconds
        self.stop_event = threading.Event()
        self.thread = None

    def __enter__(self):
        if self.interval_seconds > 0:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=1)

    def _run(self):
        elapsed = 0.0
        while not self.stop_event.wait(self.interval_seconds):
            elapsed += self.interval_seconds
            log("[%s] waiting for model response (%.0fs)" % (self.case_id, elapsed))


def write_checkpoint(path: Path, dataset_id: str, model_name: str, results) -> None:
    output = {
        "schema_version": 1,
        "dataset_id": dataset_id,
        "model": model_name,
        "case_count": len(results),
        "results": results,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=ROOT / "evaluation" / "golden_v1.json")
    parser.add_argument("--config", type=Path, default=ROOT / "config" / "perfsage.local.json")
    parser.add_argument("--output", type=Path, default=ROOT / "outputs" / "public_evaluation_v1.json")
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--heartbeat-seconds", type=float, default=15.0)
    args = parser.parse_args()

    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    selected = set(args.case)
    cases = [item for item in dataset["cases"] if not selected or item["case_id"] in selected]
    missing = selected - {item["case_id"] for item in cases}
    if missing:
        raise ValueError("unknown case ids: " + ", ".join(sorted(missing)))
    settings = Settings.load(args.config)
    if not settings.external_model:
        raise ValueError("public evaluation requires model.external=true")
    log("loaded %d case(s); model=%s; endpoint=%s" % (len(cases), settings.model_name, settings.model_endpoint))
    model = OpenAICompatibleClient(settings)
    workflow = SolutionMiningWorkflow(model, settings)
    results = []
    for index, case in enumerate(cases, 1):
        payload = case["input"]
        started = time.perf_counter()
        log("[%d/%d] %s START %s" % (index, len(cases), case["case_id"], case["title"]))
        try:
            with Heartbeat(case["case_id"], args.heartbeat_seconds):
                portfolio = workflow.run(
                    payload["frames"],
                    jank_threshold_ms=float(payload["jank_threshold_ms"]),
                    report_context=payload["report_context"],
                )
            error = None
        except Exception as exc:
            portfolio = None
            error = "%s: %s" % (type(exc).__name__, exc)
        results.append(
            {
                "case_id": case["case_id"],
                "title": case["title"],
                "case_type": case["case_type"],
                "portfolio": portfolio,
                "error": error,
                "oracle": case["oracle"],
            }
        )
        elapsed = time.perf_counter() - started
        status = "ERROR" if error else portfolio.get("status")
        log("[%d/%d] %s DONE status=%s elapsed=%.1fs" % (index, len(cases), case["case_id"], status, elapsed))
        write_checkpoint(args.output, dataset["dataset_id"], settings.model_name, results)
        log("checkpoint saved: %s" % args.output)
    log("evaluation complete: %s" % args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
