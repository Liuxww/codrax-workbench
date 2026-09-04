from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence


class ContractValidationError(ValueError):
    """Raised when a production wire-contract payload is invalid."""

    def __init__(self, errors: Sequence[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def validate_perfsage_context(context: Mapping[str, Any]) -> None:
    """Validate the strict production v2 context and report JSON paths.

    v1 is deliberately not validated here because it is only a compatibility
    input. New internal production data must call this function before invoking
    PerfSage.
    """
    if str(context.get("schema_version") or "") != "2.0":
        return
    schema = _load_schema("perfsage-context.schema.json")
    _validate(context, schema)


def _validate(instance: Mapping[str, Any], schema: Mapping[str, Any]) -> None:
    try:
        try:
            from jsonschema import Draft202012Validator
        except ImportError:  # jsonschema 3.x used by some existing internal envs
            from jsonschema.validators import Draft7Validator as Draft202012Validator
    except ImportError as exc:  # pragma: no cover - packaging protects this path
        raise ContractValidationError([
            "jsonschema dependency is required for perfsage_context 2.0 validation"
        ]) from exc
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(instance), key=lambda item: list(item.absolute_path))
    if not errors:
        return
    messages = []
    for error in errors:
        path = "$" + "".join(
            "[%d]" % value if isinstance(value, int) else "." + str(value)
            for value in error.absolute_path
        )
        messages.append("%s: %s" % (path, error.message))
    raise ContractValidationError(messages)


def _load_schema(name: str) -> Mapping[str, Any]:
    root = Path(__file__).resolve().parents[2]
    try:
        return json.loads((root / "contracts" / name).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:  # pragma: no cover - packaging error
        raise ContractValidationError(["cannot load contract schema %s: %s" % (name, exc)]) from exc
