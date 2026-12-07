"""Incrementally collect public, abstract-only papers for the workbench radar.

External/offline maintenance only: no PDF download and no automatic promotion
into an expert playbook. A strict top-venue/exact-problem filter emits a small
runtime technology-reserve catalog separately from the broad review library.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from perfsage.config import Settings
from perfsage.model import OpenAICompatibleClient
from perfsage.research_radar import (
    build_research_cards,
    build_top_venue_runtime_catalog,
    merge_candidate_library,
    render_brief,
)

USER_AGENT = "codrax-workbench-research-radar/0.2 (public metadata collection)"


def _get_bytes(url: str, *, retries: int = 3) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/atom+xml"})
    failure = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except Exception as exc:  # One feed must not discard the other feeds.
            failure = exc
            if attempt + 1 < retries:
                time.sleep(2 ** attempt)
    raise RuntimeError("request failed after %d attempts: %s" % (retries, failure))


def _get_json(url: str) -> Mapping[str, Any]:
    return json.loads(_get_bytes(url).decode("utf-8"))


def _arxiv_records(url: str, source_id: str) -> List[Dict[str, Any]]:
    root = ET.fromstring(_get_bytes(url))
    atom = "{http://www.w3.org/2005/Atom}"
    return [{
        "title": entry.findtext(atom + "title", default=""),
        "abstract": entry.findtext(atom + "summary", default=""),
        "url": entry.findtext(atom + "id", default=""),
        "venue": "arXiv", "published_at": entry.findtext(atom + "published", default=""),
        "source_id": source_id,
    } for entry in root.findall(atom + "entry")]


def _openalex_abstract(value: Any) -> str:
    if not isinstance(value, Mapping):
        return ""
    positions = [(int(position), word) for word, values in value.items() if isinstance(values, list) for position in values]
    return " ".join(word for _position, word in sorted(positions))


def _openalex_records(feed: Mapping[str, Any], since: str, limit: int, venues: Sequence[str]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    source_id, per_query = str(feed.get("id") or "openalex"), min(int(feed.get("per_query") or limit), limit)
    allow_preprints, venue_tokens = bool(feed.get("allow_preprints", False)), tuple(value.lower() for value in venues)
    for query in feed.get("queries", []):
        params = {
            "search": str(query), "filter": "from_publication_date:%s" % since,
            "per-page": str(per_query), "sort": "publication_date:desc",
            "select": "id,doi,title,abstract_inverted_index,publication_date,primary_location,authorships,type",
        }
        for work in _get_json("https://api.openalex.org/works?" + urllib.parse.urlencode(params)).get("results", []):
            location, source = work.get("primary_location") or {}, (work.get("primary_location") or {}).get("source") or {}
            venue = str(source.get("display_name") or "")
            is_preprint = str(work.get("type") or "").lower() == "preprint" or venue.lower() == "arxiv"
            if venue_tokens and not any(token in venue.lower() or venue.lower() in token for token in venue_tokens):
                if not (allow_preprints and is_preprint):
                    continue
            abstract = _openalex_abstract(work.get("abstract_inverted_index"))
            if not abstract:
                continue
            records.append({
                "title": work.get("title") or "", "abstract": abstract,
                "url": work.get("doi") or work.get("id") or "", "doi_url": work.get("doi") or "",
                "venue": venue or "OpenAlex", "published_at": work.get("publication_date") or "",
                "source_id": source_id, "source_query": str(query),
                "authors": [str((item.get("author") or {}).get("display_name") or "") for item in work.get("authorships") or []],
            })
    return records


def _openalex_venue_id(venue: str) -> str:
    params = {"search": venue, "per-page": "1", "select": "id,display_name"}
    results = _get_json("https://api.openalex.org/sources?" + urllib.parse.urlencode(params)).get("results", [])
    if not results:
        raise RuntimeError("OpenAlex did not resolve venue: %s" % venue)
    return str(results[0].get("id") or "")


def _openalex_venue_records(feed: Mapping[str, Any], since: str, venues: Sequence[str]) -> List[Dict[str, Any]]:
    """Collect each configured venue directly, with bounded cursor pagination."""
    records: List[Dict[str, Any]] = []
    source_id, per_venue = str(feed.get("id") or "openalex-venues"), int(feed.get("per_venue") or 200)
    for venue in venues:
        print("[venue] resolving=%s cap=%d" % (venue, per_venue), flush=True)
        openalex_id = _openalex_venue_id(str(venue))
        remaining, cursor = per_venue, "*"
        while remaining > 0 and cursor:
            batch = min(200, remaining)
            params = {
                "filter": "primary_location.source.id:%s,from_publication_date:%s" % (openalex_id.rsplit("/", 1)[-1], since),
                "per-page": str(batch), "cursor": cursor, "sort": "publication_date:desc",
                "select": "id,doi,title,abstract_inverted_index,publication_date,primary_location,authorships,type",
            }
            payload = _get_json("https://api.openalex.org/works?" + urllib.parse.urlencode(params))
            results = payload.get("results", [])
            if not results:
                break
            for work in results:
                location, source = work.get("primary_location") or {}, (work.get("primary_location") or {}).get("source") or {}
                abstract = _openalex_abstract(work.get("abstract_inverted_index"))
                if not abstract:
                    continue
                records.append({
                    "title": work.get("title") or "", "abstract": abstract,
                    "url": work.get("doi") or work.get("id") or "", "doi_url": work.get("doi") or "",
                    "venue": str(source.get("display_name") or venue), "published_at": work.get("publication_date") or "",
                    "source_id": source_id, "source_query": str(venue),
                    "authors": [str((item.get("author") or {}).get("display_name") or "") for item in work.get("authorships") or []],
                })
            remaining -= len(results)
            cursor = str((payload.get("meta") or {}).get("next_cursor") or "")
            if len(results) < batch:
                break
        print("[venue] completed=%s collected_so_far=%d" % (venue, len(records)), flush=True)
    return records


def _record_key(record: Mapping[str, Any]) -> str:
    doi = str(record.get("doi_url") or "").lower().replace("https://doi.org/", "").strip()
    if doi:
        return "doi:" + doi
    return "title:" + "".join(char.lower() for char in str(record.get("title") or "") if char.isalnum())


def _deduplicate(records: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    unique: Dict[str, Dict[str, Any]] = {}
    for raw in records:
        record = dict(raw)
        if not str(record.get("title") or "").strip() or not str(record.get("abstract") or "").strip():
            continue
        key, old = _record_key(record), unique.get(_record_key(record))
        if old is None or (str(old.get("venue") or "").lower() == "arxiv" and str(record.get("venue") or "").lower() != "arxiv"):
            unique[key] = record
    return sorted(unique.values(), key=lambda item: str(item.get("published_at") or ""), reverse=True)


def _load_json(path: Path, default: Mapping[str, Any]) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else dict(default)


def _default_since(state: Mapping[str, Any]) -> str:
    previous = str(state.get("last_successful_at") or "")
    if previous:
        try:
            return (datetime.fromisoformat(previous.replace("Z", "+00:00")).date() - timedelta(days=14)).isoformat()
        except ValueError:
            pass
    return (date.today() - timedelta(days=365 * 3)).isoformat()


def main() -> int:
    parser = argparse.ArgumentParser(description="Incrementally update the review-only workbench research radar")
    parser.add_argument("--input", help="optional normalized metadata JSON (list or {papers: []})")
    parser.add_argument("--fetch", action="store_true", help="fetch configured public metadata feeds")
    parser.add_argument("--sources", default="config/research-radar-sources.json")
    parser.add_argument("--since", help="inclusive YYYY-MM-DD; first scan defaults to previous three years")
    parser.add_argument("--limit-per-query", type=int, default=100)
    parser.add_argument("--limit-per-venue", type=int, help="override configured OpenAlex per-venue cap")
    parser.add_argument("--state", default="data/research_radar/scan_state.json")
    parser.add_argument("--raw-snapshot", default="data/research_radar/raw/latest_scan.json")
    parser.add_argument("--model-config", help="optional config; only annotates abstracts in this offline task")
    parser.add_argument("--output", default="data/research_radar/candidates.json")
    parser.add_argument("--runtime-output", default="src/perfsage/knowledge/auto_research_inspirations.json")
    parser.add_argument("--brief", default="outputs/research-radar/latest.md")
    parser.add_argument("--dry-run", action="store_true", help="fetch only; do not write cards/state")
    args = parser.parse_args()

    state_path, output = ROOT / args.state, ROOT / args.output
    state, sources = _load_json(state_path, {"schema_version": 1}), _load_json(ROOT / args.sources, {"feeds": []})
    since, records, failures = args.since or _default_since(state), [], []
    if args.input:
        raw = json.loads((ROOT / args.input).read_text(encoding="utf-8"))
        records.extend(raw.get("papers", raw) if isinstance(raw, dict) else raw)
    if args.fetch:
        for feed in sources.get("feeds", []):
            try:
                source_name = str(feed.get("id") or "unknown")
                before = len(records)
                print("[source] started=%s" % source_name, flush=True)
                if feed.get("kind") == "arxiv_atom":
                    records.extend(_arxiv_records(str(feed["url"]), str(feed.get("id") or "arxiv")))
                elif feed.get("kind") == "openalex_search":
                    records.extend(_openalex_records(feed, since, args.limit_per_query, sources.get("venue_allowlist", [])))
                elif feed.get("kind") == "openalex_venues":
                    venue_feed = dict(feed)
                    if args.limit_per_venue is not None:
                        venue_feed["per_venue"] = args.limit_per_venue
                    records.extend(_openalex_venue_records(venue_feed, since, sources.get("venue_allowlist", [])))
                else:
                    failures.append({"source": str(feed.get("id") or "unknown"), "error": "unsupported feed kind"})
                print("[source] completed=%s added=%d" % (source_name, len(records) - before), flush=True)
            except Exception as exc:
                failures.append({"source": str(feed.get("id") or "unknown"), "error": str(exc)})
                print("[source] failed=%s error=%s" % (feed.get("id") or "unknown", exc), flush=True)
    if not records:
        parser.error("no usable records; inspect configured sources or use --input")
    records = _deduplicate(records)
    print("[deduplicate] usable_records=%d source_failures=%d" % (len(records), len(failures)), flush=True)
    if args.dry_run:
        print("dry-run records=%d failures=%d since=%s" % (len(records), len(failures), since))
        return 0

    snapshot = {"schema_version": 1, "collected_at": datetime.now(timezone.utc).isoformat(), "since": since, "record_count": len(records), "failures": failures, "records": records}
    snapshot_path = ROOT / args.raw_snapshot
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    model = OpenAICompatibleClient(Settings.from_file(args.model_config)) if args.model_config else None
    library = merge_candidate_library(_load_json(output, {"cards": []}), build_research_cards(records, model=model))
    library["scan_metadata"] = {"since": since, "record_count": len(records), "failure_count": len(failures), "raw_snapshot": str(Path(args.raw_snapshot).as_posix())}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(library, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    runtime_catalog = build_top_venue_runtime_catalog(library, sources.get("venue_allowlist", []))
    runtime_output = ROOT / args.runtime_output
    runtime_output.parent.mkdir(parents=True, exist_ok=True)
    runtime_output.write_text(json.dumps(runtime_catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    brief = ROOT / args.brief
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text(render_brief(library), encoding="utf-8")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({"schema_version": 1, "last_successful_at": datetime.now(timezone.utc).isoformat(), "last_record_count": len(records)}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("research cards=%d runtime_reserves=%d fetched=%d failures=%d output=%s runtime_output=%s snapshot=%s" % (len(library["cards"]), len(runtime_catalog["cards"]), len(records), len(failures), output, runtime_output, snapshot_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
