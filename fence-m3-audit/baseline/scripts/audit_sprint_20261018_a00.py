"""Read-only D1 coordination audit; never builds, analyzes or changes task state."""
import argparse
import json
import re
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit


SPRINT = 'docs/agent-tasks/sprint-20261018'
STATES = {'implemented', 'in_progress', 'design', 'paused', 'superseded'}
CLAIMS = {'confirmed', 'awaiting_handoff'}


def local_path(root, value):
    if not isinstance(value, str) or not value or '\\' in value:
        raise ValueError('repository-relative POSIX path required')
    path = Path(value)
    if path.is_absolute() or '..' in path.parts or ':' in value:
        raise ValueError('path escapes repository')
    resolved = (root / path).resolve()
    resolved.relative_to(root.resolve())
    return resolved


def validate_ledger(root, ledger):
    errors = []
    if ledger.get('schema') != 'codrax-sprint-ledger/1':
        errors.append('unsupported ledger schema')
    tasks = ledger.get('tasks', [])
    ids = [task.get('id') for task in tasks]
    expected = {'A%02d' % number for number in range(18)}
    if set(ids) != expected or len(ids) != len(set(ids)):
        errors.append('exactly A00..A17 required')
    owners = {}
    for task in tasks:
        identity = task.get('id')
        if task.get('state') not in STATES or task.get('claim') not in CLAIMS:
            errors.append('%s: invalid state/claim' % identity)
        if not task.get('next_action') or not task.get('role'):
            errors.append('%s: missing role/next action' % identity)
        if not set(task.get('depends_on', [])) <= expected - {identity}:
            errors.append('%s: invalid dependencies' % identity)
        if task.get('claim') == 'awaiting_handoff' and task.get('owned_files'):
            errors.append('%s: unconfirmed file ownership' % identity)
        if not task.get('existing_evidence'):
            errors.append('%s: missing current implementation evidence' % identity)
        if task.get('state') == 'implemented' and not task.get('delivery_evidence'):
            errors.append('%s: completed without delivery evidence' % identity)
        paths = [row['path'] for row in task.get('existing_evidence', [])]
        paths += task.get('owned_files', []) + task.get('delivery_evidence', [])
        for value in paths:
            try:
                if not local_path(root, value).is_file():
                    errors.append('%s: missing file %s' % (identity, value))
            except (ValueError, OSError):
                errors.append('%s: unsafe path %s' % (identity, value))
        for value in task.get('owned_files', []):
            if value in owners:
                errors.append('ownership conflict: %s (%s, %s)' % (value, owners[value], identity))
            owners[value] = identity
    interfaces = ledger.get('interfaces', [])
    interface_ids = [row.get('id') for row in interfaces]
    if len(interface_ids) != len(set(interface_ids)):
        errors.append('duplicate interface ID')
    for row in interfaces:
        if row.get('state') not in STATES or not set(row.get('owners', [])) <= expected:
            errors.append('invalid interface: %s' % row.get('id'))
        if not row.get('contract') or not row.get('next_action'):
            errors.append('incomplete interface: %s' % row.get('id'))
        else:
            try:
                if not local_path(root, row['contract']).is_file():
                    errors.append('missing contract: %s' % row['contract'])
            except (ValueError, OSError):
                errors.append('unsafe interface contract')
    return errors


def missing_document_links(root, documents):
    missing = []
    for document in documents:
        text = local_path(root, document).read_text(encoding='utf-8')
        for match in re.finditer(r'(?<!!)\[[^\]\n]*\]\(([^\s)]+)(?:\s+"[^"]*")?\)', text):
            target = unquote(match.group(1).strip('<>'))
            parts = urlsplit(target)
            if parts.scheme or parts.netloc or not parts.path:
                continue
            path = (root / document).parent / parts.path
            if not path.exists():
                missing.append({'document': document, 'target': target,
                                'line': text.count('\n', 0, match.start()) + 1})
    return missing


def audit(root):
    started = time.perf_counter()
    ledger = json.loads((root / SPRINT / 'ledger.json').read_text(encoding='utf-8'))
    errors = validate_ledger(root, ledger)
    missing = missing_document_links(root, ledger['link_audit_documents'])
    return {'schema': 'codrax-sprint-audit/1', 'validation_errors': errors,
            'missing_document_links': missing, 'tasks': len(ledger['tasks']),
            'interfaces': len(ledger['interfaces']),
            'seconds': time.perf_counter() - started,
            'scope': 'coordination metadata only; no native or business acceptance'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output', type=Path)
    options = parser.parse_args()
    root = options.root.resolve()
    result = audit(root)
    if options.output:
        destination = options.output.resolve()
        destination.relative_to(root / 'outputs' / 'sprint-20261018-a00')
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return bool(result['validation_errors'] or result['missing_document_links'])


if __name__ == '__main__':
    raise SystemExit(main())
