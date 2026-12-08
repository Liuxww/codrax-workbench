"""Name saved operation artifacts using the three labels in the report."""
import re


def operation_artifact_name(operation, identity):
    labels = []
    for field in ('app_name', 'test_scene_name', 'atom_scene_operation'):
        value = operation.get(field)
        if value:
            label = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', '_', value).strip()[:24]
            label = label.encode('utf-8')[:64].decode('utf-8', 'ignore').rstrip('. ')
            if label:
                labels.append(label)
    prefix, separator, suffix = identity.rpartition('-')
    return '-'.join([prefix, *labels, suffix]) if separator and labels else identity


def operation_artifact_directory(root, operation, identity):
    # Saved receipts contain paths into the original directory. Resume in place.
    legacy = root / identity
    return legacy if legacy.is_dir() else root / operation_artifact_name(operation, identity)
