"""Periodic, non-runtime public research metadata update for PerfSage."""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from perfsage.config import Settings
from perfsage.model import OpenAICompatibleClient
from perfsage.research_radar import build_research_cards, merge_candidate_library, render_brief


def _arxiv_records(url: str):
    with urllib.request.urlopen(url, timeout=45) as response:
        root = ET.fromstring(response.read())
    atom = "{http://www.w3.org/2005/Atom}"
    records = []
    for entry in root.findall(atom + "entry"):
        records.append({
            "title": entry.findtext(atom + "title", default=""),
            "abstract": entry.findtext(atom + "summary", default=""),
            "url": entry.findtext(atom + "id", default=""),
            "venue": "arXiv", "published_at": entry.findtext(atom + "published", default=""),
        })
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="Update review-only PerfSage research radar")
    parser.add_argument("--input", help="optional normalized paper metadata JSON (list or {papers: []})")
    parser.add_argument("--fetch", action="store_true", help="fetch configured public metadata feeds")
    parser.add_argument("--sources", default="config/research-radar-sources.json")
    parser.add_argument("--model-config", help="optional PerfSage JSON config; used only in this scheduled task")
    parser.add_argument("--output", default="data/research_radar/candidates.json")
    parser.add_argument("--brief", default="outputs/research-radar/latest.md")
    args = parser.parse_args()
    records = []
    if args.input:
        raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
        records.extend(raw.get("papers", raw) if isinstance(raw, dict) else raw)
    if args.fetch:
        sources = json.loads(Path(args.sources).read_text(encoding="utf-8"))
        for feed in sources.get("feeds", []):
            if feed.get("kind") == "arxiv_atom":
                records.extend(_arxiv_records(str(feed["url"])))
    if not records:
        parser.error("provide --input and/or --fetch")
    model = OpenAICompatibleClient(Settings.from_file(args.model_config)) if args.model_config else None
    output = ROOT / args.output
    existing = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {"cards": []}
    library = merge_candidate_library(existing, build_research_cards(records, model=model))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(library, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    brief = ROOT / args.brief
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text(render_brief(library), encoding="utf-8")
    print("research cards=%d output=%s brief=%s" % (len(library["cards"]), output, brief))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
