"""Saved-result labels and presentation only; analysis decisions belong to C++."""

from __future__ import annotations

import re

from typing import Any, Dict, List

_PROTECTED_NUMBERS = re.compile(
    r"(?i)(android\s*\d+|h26[45]|av1|gles\s*\d+|vulkan\s*\d+(?:\.\d+)*)"
)


_NUMBER = re.compile(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?")


_THREAD_INSTANCE = re.compile(r"(?i)(?<=thread[_\-])\d+")


def canonicalize_dynamic_name(value: Any) -> Dict[str, Any]:
    """Keep the raw value while replacing likely instance numbers.

    Semantic version/codec/API numbers are protected.  Dynamic values are
    retained separately, so aggregation never destroys useful distributions.
    """
    raw = str(value or "").strip()
    if not raw:
        return {"raw": "", "template": "", "dynamic_tokens": []}
    protected: Dict[str, str] = {}

    def protect(match: re.Match) -> str:
        key = "\x00P%d\x00" % len(protected)
        protected[key] = match.group(0)
        return key

    working = _PROTECTED_NUMBERS.sub(protect, raw)
    tokens: List[Dict[str, Any]] = []

    def thread_repl(match: re.Match) -> str:
        tokens.append({"kind": "thread_instance", "value": int(match.group(0))})
        return "<instance>"

    working = _THREAD_INSTANCE.sub(thread_repl, working)

    def number_repl(match: re.Match) -> str:
        text = match.group(0)
        try:
            value_out: Any = float(text) if "." in text else int(text)
        except ValueError:
            value_out = text
        tokens.append({"kind": "number", "value": value_out})
        return "<number>"

    working = _NUMBER.sub(number_repl, working)
    for key, text in protected.items():
        working = working.replace(key, text)
    return {"raw": raw, "template": working, "dynamic_tokens": tokens}
