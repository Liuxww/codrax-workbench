from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from typing import Any, Dict, List


class CategoryTaxonomyError(ValueError):
    pass


@lru_cache(maxsize=1)
def load_category_relations() -> List[Dict[str, Any]]:
    with resources.open_text(
        "perfsage.knowledge", "category_relations.json", encoding="utf-8"
    ) as handle:
        payload = json.load(handle)
    if payload.get("schema_version") != 1:
        raise CategoryTaxonomyError("unsupported category relation schema_version")
    relations = [dict(value) for value in payload.get("relations", [])]
    children = [value.get("child_category") for value in relations]
    if not children or len(children) != len(set(children)):
        raise CategoryTaxonomyError("child_category must be unique")
    for relation in relations:
        if relation.get("parent_category") == relation.get("child_category"):
            raise CategoryTaxonomyError("category cannot inherit itself")
    return relations


def relation_for(category: str) -> Dict[str, Any]:
    return next(
        (
            dict(value)
            for value in load_category_relations()
            if value.get("child_category") == category
        ),
        {},
    )


def category_lineage(category: str) -> List[str]:
    lineage = [category]
    seen = {category}
    while True:
        relation = relation_for(lineage[0])
        parent = relation.get("parent_category")
        if not parent:
            return lineage
        if parent in seen:
            raise CategoryTaxonomyError("category inheritance cycle")
        lineage.insert(0, parent)
        seen.add(parent)
