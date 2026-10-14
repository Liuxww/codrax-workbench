"""Task-local case selection from frozen business identities, without Trace reads."""
import json
from .contracts import WorkbenchError
from .version_units import execution_identity
from ..vnext.case_identity import from_source


def validate(value):
    if not isinstance(value,str) or not value.strip() or len(value)>256:
        raise WorkbenchError('invalid_test_case')
    return value


def item_case(item):
    identity=execution_identity(item)
    return identity.get('test_case_name') if identity else None


def asset_cases(request):
    items={(group['selection_id'],item['id']):item_case(item)
           for group in request.get('version_groups',[]) for item in group['items'] if item['kind']=='trace'}
    return {asset:items.get(tuple(json.loads(key))) for key,asset in request.get('version_completed',{}).items()}


def entry_case(entry,assets):
    source=dict(entry.get('prepared_context') or {},path=entry['path'])
    identity=from_source(source)
    return identity['test_case_name'] if identity else assets.get(entry['asset_id'])


def choices(request,manifest):
    assets=asset_cases(request)
    names={item_case(item) for group in request.get('version_groups',[]) for item in group['items'] if item['kind']=='trace'}
    names.update(entry_case(entry,assets) for entry in manifest.get('entries',[]) if entry['kind']=='trace')
    return sorted(name for name in names if name)


def select_entries(entries,request,case):
    assets=asset_cases(request)
    selected=[entry for entry in entries if entry['kind']!='trace' or entry_case(entry,assets)==case]
    if not any(entry['kind']=='trace' for entry in selected):
        raise WorkbenchError('test_case_unavailable',409,message='所选用例没有可分析的 Trace，请重新选择数据或用例。')
    if any(entry['kind']=='metrics' for entry in selected):
        raise WorkbenchError('test_case_unavailable',409,message='整批指标文件不能用于单用例分析，请选择 Trace 数据。')
    return selected
