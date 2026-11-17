"""Task-local case selection from frozen business identities, without Trace reads."""
import json
from .contracts import WorkbenchError
from .version_units import execution_identity
from ..vnext.case_identity import from_source


def validate(value):
    if not isinstance(value,str) or not value.strip() or len(value)>256:
        raise WorkbenchError('invalid_test_case')
    return value


def selected_cases(request):
    """One selection contract for admission, acquisition and task projections.

    Empty tuple means all cases; the legacy scalar remains accepted on replay.
    """
    if 'test_case_names' not in request:
        return (validate(request['test_case_name']),) if 'test_case_name' in request else ()
    values=request['test_case_names']
    if ('test_case_name' in request or not isinstance(values,list) or not values):
        raise WorkbenchError('invalid_test_case')
    names=tuple(validate(value) for value in values)
    if len(set(names))!=len(names):raise WorkbenchError('invalid_test_case')
    return tuple(sorted(names))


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


def platform_allows_case(request,name,side=None,*,excel_windows=False):
    """Execution-only policy; Excel owns guest windows regardless of case suffix."""
    if not name:return True
    config=request.get('configuration',{})
    platforms=request.get('frame_platform_by_side',config.get('frame_platform_by_side',{})) or {}
    platform=platforms.get(side,request.get('frame_platform',config.get('frame_platform','all')))
    if platform=='guest':return excel_windows or '_DH' in name
    if platform=='harmony':return '_DH' not in name
    return True


def has_platform_case_filter(request,*,excel_windows=False):
    config=request.get('configuration',{})
    platforms=request.get('frame_platform_by_side',config.get('frame_platform_by_side',{})) or {}
    return any(value in (('harmony',) if excel_windows else ('guest','harmony')) for value in
               [request.get('frame_platform',config.get('frame_platform')), *platforms.values()])


def choices(request,manifest):
    assets=asset_cases(request)
    names={item_case(item) for group in request.get('version_groups',[]) for item in group['items'] if item['kind']=='trace'}
    names.update(entry_case(entry,assets) for entry in manifest.get('entries',[]) if entry['kind']=='trace')
    return sorted(name for name in names if name)


def common_cases(datasets):
    """Union datasets within each task role, then intersect target and baseline."""
    sides={}
    for role,names in datasets:
        sides.setdefault(role,set()).update(names)
    target=sides.get('target',set())
    return sorted(target & sides['baseline'] if 'baseline' in sides else target)


def requires_case_selection(kind,datasets):
    """Startup and sides without case identities may analyze all inputs."""
    sides={}
    for role,names in datasets:
        sides.setdefault(role,set()).update(names)
    return kind!='startup' and bool(sides) and all(sides.values())


def select_entries(entries,request,case,*,require_all=True):
    names=selected_cases({'test_case_name':case} if isinstance(case,str) else {'test_case_names':case})
    assets=asset_cases(request)
    selected=[entry for entry in entries if entry['kind']!='trace' or entry_case(entry,assets) in names]
    found={entry_case(entry,assets) for entry in selected if entry['kind']=='trace'}
    if require_all and not set(names)<=found:
        raise WorkbenchError('test_case_unavailable',409,message='所选用例没有可分析的 Trace，请重新选择数据或用例。')
    if any(entry['kind']=='metrics' for entry in selected):
        raise WorkbenchError('test_case_unavailable',409,message='整批指标文件不能用于指定用例分析，请选择 Trace 数据。')
    return selected
