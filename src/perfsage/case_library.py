from __future__ import annotations

import json
import re
from copy import deepcopy
from importlib import resources
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union


CASE_LIBRARY_SCHEMA_VERSION = 1
REQUIRED_CASE_FIELDS = {
    "case_id",
    "title",
    "source_type",
    "review_status",
    "root_cause_categories",
    "mechanism",
    "recommendation",
    "source_refs",
}


class CaseLibraryError(ValueError):
    pass


class CaseLibrary:
    def __init__(self, cases: Sequence[Mapping[str, Any]], library_id: str = ""):
        self.library_id = library_id or "perfsage-case-library"
        self.cases = [deepcopy(dict(case)) for case in cases]
        validate_cases(self.cases)

    @classmethod
    def bundled_public(cls) -> "CaseLibrary":
        with resources.open_text(
            "perfsage.knowledge", "public_cases.json", encoding="utf-8"
        ) as handle:
            raw = json.load(handle)
        return cls(raw.get("cases", []), str(raw.get("library_id") or ""))

    @classmethod
    def from_file(cls, path: Union[str, Path]) -> "CaseLibrary":
        selected = Path(path)
        try:
            raw = json.loads(selected.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CaseLibraryError("cannot load case library %s: %s" % (selected, exc)) from exc
        if isinstance(raw, list):
            return cls(raw, selected.stem)
        if not isinstance(raw, dict):
            raise CaseLibraryError("case library root must be an object or array")
        if int(raw.get("schema_version", 0)) != CASE_LIBRARY_SCHEMA_VERSION:
            raise CaseLibraryError("unsupported case library schema_version")
        return cls(raw.get("cases", []), str(raw.get("library_id") or selected.stem))

    @classmethod
    def merge(cls, libraries: Sequence["CaseLibrary"], library_id: str = "") -> "CaseLibrary":
        merged: List[Dict[str, Any]] = []
        by_id: Dict[str, int] = {}
        by_fingerprint: Dict[str, int] = {}
        for library in libraries:
            for case in library.cases:
                candidate = deepcopy(case)
                case_id = str(candidate["case_id"])
                fingerprint = case_fingerprint(candidate)
                existing_index = by_id.get(case_id)
                if existing_index is None:
                    existing_index = by_fingerprint.get(fingerprint)
                if existing_index is None:
                    by_id[case_id] = len(merged)
                    by_fingerprint[fingerprint] = len(merged)
                    merged.append(candidate)
                else:
                    merged[existing_index] = _merge_case(merged[existing_index], candidate)
                    by_id[case_id] = existing_index
        return cls(merged, library_id or "perfsage-combined-case-library")

    def search(
        self,
        query: Mapping[str, Any],
        top_k: int = 3,
        *,
        include_pending: bool = False,
    ) -> List[Dict[str, Any]]:
        if top_k <= 0:
            return []
        category_terms = _terms(query.get("root_cause_categories") or query.get("category"))
        mechanism_terms = _terms(query.get("mechanisms") or query.get("mechanism"))
        text_terms = _terms(
            [
                query.get("root_cause"),
                query.get("evidence"),
                query.get("component"),
                query.get("thread"),
                query.get("scenario"),
                query.get("keywords"),
            ]
        )
        ranked: List[Tuple[Tuple[int, int, int, int, int], Dict[str, Any]]] = []
        for order, case in enumerate(self.cases):
            if not include_pending and case.get("review_status") not in {"curated", "verified"}:
                continue
            categories = set(_terms(case.get("root_cause_categories")))
            mechanisms = set(_terms(case.get("mechanism")))
            haystack = _search_text(case)
            category_hits = sum(1 for term in category_terms if term in categories)
            mechanism_hits = sum(1 for term in mechanism_terms if term in mechanisms)
            keyword_hits = sum(1 for term in text_terms if term and term in haystack)
            if case.get("retrieval_requires_keywords") and not (
                mechanism_hits or keyword_hits
            ):
                continue
            if not (category_hits or mechanism_hits or keyword_hits):
                continue
            official_or_verified = 1 if case.get("review_status") in {"curated", "verified"} else 0
            ranked.append(
                ((category_hits, mechanism_hits, keyword_hits, official_or_verified, -order), case)
            )
        ranked.sort(key=lambda item: item[0], reverse=True)
        return [deepcopy(case) for _, case in ranked[:top_k]]

    def to_dict(self, generated_at: Optional[str] = None) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "schema_version": CASE_LIBRARY_SCHEMA_VERSION,
            "library_id": self.library_id,
            "cases": deepcopy(self.cases),
        }
        if generated_at:
            result["generated_at"] = generated_at
        return result


def validate_cases(cases: Sequence[Mapping[str, Any]]) -> None:
    ids = set()
    for index, case in enumerate(cases):
        if not isinstance(case, Mapping):
            raise CaseLibraryError("case %d must be an object" % index)
        missing = sorted(REQUIRED_CASE_FIELDS.difference(case))
        if missing:
            raise CaseLibraryError("case %d missing fields: %s" % (index, ", ".join(missing)))
        case_id = str(case.get("case_id") or "").strip()
        if not case_id:
            raise CaseLibraryError("case %d has empty case_id" % index)
        if case_id in ids:
            raise CaseLibraryError("duplicate case_id: %s" % case_id)
        ids.add(case_id)
        if not isinstance(case.get("recommendation"), Mapping):
            raise CaseLibraryError("case %s recommendation must be an object" % case_id)
        if not isinstance(case.get("source_refs"), list) or not case.get("source_refs"):
            raise CaseLibraryError("case %s requires source_refs" % case_id)


def case_fingerprint(case: Mapping[str, Any]) -> str:
    values = [
        case.get("mechanism"),
        case.get("title"),
        sorted(_terms(case.get("root_cause_categories"))),
    ]
    return _normalize(json.dumps(values, ensure_ascii=False, sort_keys=True))


def _merge_case(left: Mapping[str, Any], right: Mapping[str, Any]) -> Dict[str, Any]:
    result = deepcopy(dict(left))
    result["source_refs"] = _unique_dicts(
        list(left.get("source_refs", [])) + list(right.get("source_refs", []))
    )
    result["keywords"] = _unique_values(
        list(left.get("keywords", [])) + list(right.get("keywords", []))
    )
    result["domains"] = _unique_values(
        list(left.get("domains", [])) + list(right.get("domains", []))
    )
    if left.get("review_status") not in {"verified", "curated"} and right.get(
        "review_status"
    ) in {"verified", "curated"}:
        result["review_status"] = right["review_status"]
    return result


def _terms(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        result: List[str] = []
        for item in value:
            result.extend(_terms(item))
        return _unique_values(result)
    normalized = _normalize(str(value))
    if not normalized:
        return []
    tokens = [normalized]
    tokens.extend(token for token in re.split(r"[^a-z0-9_\u4e00-\u9fff]+", normalized) if token)
    return _unique_values(tokens)


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def _search_text(case: Mapping[str, Any]) -> str:
    return _normalize(json.dumps(case, ensure_ascii=False, sort_keys=True))


def _unique_values(values: Iterable[Any]) -> List[str]:
    seen = set()
    result = []
    for value in values:
        text = _normalize(str(value))
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _unique_dicts(values: Iterable[Any]) -> List[Dict[str, Any]]:
    seen = set()
    result = []
    for value in values:
        if not isinstance(value, Mapping):
            continue
        item = dict(value)
        marker = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if marker not in seen:
            seen.add(marker)
            result.append(item)
    return result
