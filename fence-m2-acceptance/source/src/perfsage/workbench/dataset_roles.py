"""Analysis-local input roles; never mutate uploaded dataset identities."""
from .contracts import WorkbenchError


def validate_roles(value, dataset_ids):
    if not isinstance(value, dict) or any(key not in dataset_ids or role not in ('target', 'baseline')
                                          for key, role in value.items()):
        raise WorkbenchError('invalid_datasets')
    if value and (set(value) != set(dataset_ids) or 'target' not in value.values()):
        raise WorkbenchError('invalid_datasets')
    return value


def apply_role(entry, request, dataset_id):
    role = (request.get('dataset_roles') or {}).get(dataset_id)
    return dict(entry, side=role) if role else dict(entry)
