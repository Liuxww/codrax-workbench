"""Action contracts and bounded resource grounding for the assistant."""
from .identifiers import JOB_ID, DATASET_ID, job_handles
import json
import re
from .contracts import WorkbenchError, TASK_KINDS, MODES

EXTRA_ACTIONS = ('datasets', 'profiles', 'roots', 'reports', 'download', 'evidence', 'resources',
                 'audit', 'accounts', 'password', 'account', 'logout', 'refresh', 'more_jobs',
                 'more_datasets', 'submit_analysis', 'import_directory', 'model_info', 'dataset_files',
                 'reset_account', 'disable_account', 'archive', 'load-results','import_version',
                 'delete_job','delete_dataset','release_version','import_links','window_template',
                 'history','projects','create_project','create_account','source_comparison',
                 'new_conversation','archive_conversation','delete_conversation','rename_conversation','browse_directory')
JOB_ACTIONS = ('job', 'cancel', 'resume', 'rerun', 'reports', 'download', 'evidence', 'archive', 'load-results','delete_job')
PARAMETERS = {
    'analysis': ('dataset_ids', 'profile_id', 'analysis_kind', 'mode', 'history_ids', 'frame_platform','frame_platform_by_side','analysis_intensity'),
    'submit_analysis': ('dataset_ids', 'profile_id', 'analysis_kind', 'mode', 'history_ids', 'frame_platform','frame_platform_by_side','analysis_intensity'),
    'directory': ('root_id', 'relative_path', 'side'),
    'import_directory': ('root_id', 'relative_path', 'side', 'analysis_kind', 'mode', 'frame_platform'),
    'import_version': ('version_name','product_name','analysis_kind','mode','frame_platform'),
    'upload': ('side', 'kind'),
    'evidence': ('evidence_id',),
    'dataset_files': ('dataset_ids',),
    'reset_account': ('account_id',),
    'disable_account': ('account_id',),
    'delete_dataset': ('dataset_ids',),
    'release_version': ('dataset_ids',),
    'import_links': ('urls','analysis_kind','mode','frame_platform','side'),
    'create_project': ('name',),
    'rename_conversation': ('name',),
    'browse_directory': ('root_id','relative_path'),
    'source_comparison': ('sources','analysis_kind','mode','frame_platform','analysis_intensity'),
}
for _action in ('analysis','submit_analysis','import_directory','import_version','import_links','source_comparison'):
    PARAMETERS[_action]+=('test_case_name','test_case_names','application_name')
for _action in ('analysis','submit_analysis'):
    PARAMETERS[_action]+=('dataset_roles',)


def _job_trace_names(db,job):
    """Human handle for a task: the filenames it involves, bounded and ordered."""
    try:frozen=json.loads(job.get('request') or '{}')
    except (ValueError,TypeError):frozen={}
    datasets=frozen.get('dataset_ids',[]) if isinstance(frozen,dict) else []
    datasets=[value for value in datasets[:100] if isinstance(value,str)] if isinstance(datasets,list) else []
    if isinstance(job.get('dataset_id'),str):datasets.append(job['dataset_id'])
    if not datasets:return []
    names=db.execute('SELECT DISTINCT name FROM assets WHERE dataset_id IN ('
                     +','.join('?' for _ in datasets)+') ORDER BY name LIMIT 3',datasets).fetchall()
    return [row['name'][:128] for row in names]


def resource_context(store, selected_job_id=None, attachment_ids=None, message='', *, report_only=False, admin=False):
    """Bounded metadata only: no Trace, model configuration, credentials or paths."""
    if selected_job_id is not None and (not isinstance(selected_job_id, str) or not re.fullmatch(JOB_ID, selected_job_id)):
        raise WorkbenchError('invalid_assistant_context')
    if attachment_ids is None:attachment_ids = []
    if not isinstance(attachment_ids, list) or len(attachment_ids) > 10 or any(not isinstance(x, str) for x in attachment_ids) or len(set(attachment_ids)) != len(attachment_ids):
        raise WorkbenchError('invalid_assistant_attachments')
    with store.db() as db:
        jobs = [dict(row) for row in db.execute('SELECT id,kind,status,created,dataset_id,request FROM jobs ORDER BY created DESC,id DESC LIMIT 20')]
        # Explicit task identities must resolve across history, not only the recent page.
        identities=set(re.findall(rf'(?<![a-f0-9])(?:{JOB_ID}|{DATASET_ID}|[a-f0-9]{{8}})(?![a-f0-9])',message))
        job_identities = identities | job_handles(message)
        if selected_job_id:
            job_identities.add(selected_job_id)
        for identity in job_identities:
            historical=db.execute('SELECT id,kind,status,created,dataset_id,request FROM jobs WHERE id=? OR substr(id,-8)=? LIMIT 3',
                                  (identity,identity)).fetchall()
            jobs.extend(dict(row) for row in historical if not any(job['id']==row['id'] for job in jobs))
        # A task is named by the files it touches; keep only that human handle in
        # the dialogue context, never the frozen request or raw dataset identity.
        for job in jobs:
            job['trace_names']=_job_trace_names(db,job)
            job.pop('dataset_id',None);job.pop('request',None)
        if selected_job_id and not any(job['id']==selected_job_id for job in jobs):
            raise WorkbenchError('not_found', 404)
        if report_only:
            return dict(jobs=jobs,datasets=[],attachments=[],profiles=[],roots=[],accounts=[],
                selected_job_id=selected_job_id,scope='report_metadata_only',
                limits=dict(jobs=20,datasets=0,files_per_dataset=0,profiles=0,roots=0,accounts=0))
        datasets = [dict(row) for row in db.execute('SELECT id,status,request FROM datasets ORDER BY created DESC,id DESC LIMIT 30')]
        # The 8-hex handle the console shows for a dataset must resolve as well,
        # and across history, not only the recent page (mirrors the job lookup above).
        for identity in identities:
            for row in db.execute('SELECT id,status,request FROM datasets WHERE id=? OR substr(id,-8)=? LIMIT 3',(identity,identity)):
                if not any(item['id']==row['id'] for item in datasets):datasets.append(dict(row))
        from .assistant_intents import explicit_filenames
        names=explicit_filenames(message)
        if len(set(names))>30:raise WorkbenchError('invalid_assistant_context',message='一次最多指定 30 份数据；整批分析请提供目录或版本号。')
        matched_files={}
        for name in names:
            for row in db.execute('SELECT DISTINCT d.id,d.status,d.request FROM datasets d JOIN assets a ON a.dataset_id=d.id WHERE a.name=? LIMIT 31',(name,)):
                if not any(item['id']==row['id'] for item in datasets):datasets.append(dict(row))
                matched_files.setdefault(row['id'],[]).append(name)
        for dataset in datasets:
            selection=json.loads(dataset.pop('request',None) or '{}')
            groups=selection.get('version_groups',[])
            if groups:dataset['versions']=[dict(product_id=group['product_id'],version_id=group['version_id']) for group in groups]
            dataset['source_type']='version' if groups else 'shared' if any(source.get('root_id') for source in selection.get('sources',[])) else 'upload'
            dataset['files'] = [row[0] for row in db.execute('SELECT name FROM assets WHERE dataset_id=? ORDER BY id LIMIT 5', (dataset['id'],))]
            dataset['files']+= [name for name in matched_files.get(dataset['id'],[]) if name not in dataset['files']]
        attachments = []
        for identity in attachment_ids:
            row = db.execute('SELECT id,status FROM datasets WHERE id=?', (identity,)).fetchone()
            if not row:raise WorkbenchError('invalid_assistant_attachments')
            item = dict(row)
            assets = db.execute('SELECT name,side,kind FROM assets WHERE dataset_id=? ORDER BY id LIMIT 5', (identity,)).fetchall()
            item['files'] = [x['name'][:128] for x in assets]
            item['side'] = assets[0]['side'] if assets else ''
            item['kind'] = assets[0]['kind'] if assets else ''
            attachments.append(item)
            if not any(x['id'] == identity for x in datasets):datasets.append(item)
        profiles = [dict(row) for row in db.execute('SELECT id,name FROM profiles ORDER BY id LIMIT 30')]
        from .shared_directories import require_allowed
        from .agent_filesystem import deny_source_path
        roots = [];named_roots=[]
        from ipaddress import IPv4Address
        from .assistant_intents import directory_candidates
        for row in db.execute('SELECT id,label,path FROM import_roots ORDER BY id'):
            try:
                require_allowed(db,row['id'])
                deny_source_path(row['path'])
            except WorkbenchError:continue
            item=dict(id=row['id'],label=row['label'])
            # Only echo a path prefix the user already supplied; never expose
            # unrelated physical mount paths to the dialogue model.
            prefix=row['path'].rstrip('/\\')
            spellings={prefix,prefix.replace('\\','/'),prefix.replace('/','\\')}
            aliases=[name for name in spellings if name and (name+'/' in message or name+'\\' in message or message.strip()==name)]
            # A display prefix does not change an explicitly named IPv4 host.
            # Only registered label metadata supplies aliases, never mount paths.
            for match in re.finditer(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])',row['label']):
                host=match.group()
                try:IPv4Address(host)
                except ValueError:continue
                if (host!=row['label'] and host not in aliases and
                        directory_candidates(message,[dict(id=row['id'],label=host)])):
                    aliases.append(host)
            if aliases:item['aliases']=aliases
            if directory_candidates(message,[item]):
                if len(named_roots)<30:named_roots.append(item)
            elif len(roots)<30:roots.append(item)
        roots=named_roots+roots[:30-len(named_roots)]
        accounts = [dict(row) for row in db.execute('SELECT id,username,enabled FROM users ORDER BY username LIMIT 30')] if admin else []
    return dict(jobs=jobs, datasets=datasets, attachments=attachments, profiles=profiles, roots=roots,
                accounts=accounts,
                selected_job_id=selected_job_id, scope='recent_metadata_only',
                limits=dict(jobs=20, datasets=30, files_per_dataset=5, explicit_filename_matches=30,
                            profiles=30, roots=30, accounts=30))


def resolve_job(job_id, message, context):
    """Only explicit identities or the explicitly referenced open task may resolve."""
    selected = (context or {}).get('selected_job_id')
    semantic = (context or {}).get('semantic_intent', {})
    target = semantic.get('target_job_id') if semantic.get('intent') == 'operation' else None
    if target:
        if not job_id or job_id == target:return target
        raise ValueError('operation target differs from semantic decision')
    if selected and re.fullmatch(r'\s*(?:请|帮我|请帮我)?\s*(?:打开|查看|看看)(?:一下)?(?:当前|这个|该|这份)?(?:的)?报告[。！!?？\s]*', message):
        if not job_id or job_id == selected:return selected
    if selected and any(word in message for word in ('这个任务', '当前任务', '该任务', '当前打开', '这个报告','刚才那个','再跑一次','再分析一次')):
        if not job_id or job_id == selected:return selected
    literal=lambda identity:bool(re.search(r'(?<![a-f0-9])'+re.escape(identity)+r'(?![a-f0-9])',message))
    named=lambda value:bool(re.search(r'(?<![A-Za-z0-9_.@+\-])'+re.escape(value)+r'(?![A-Za-z0-9_.@+\-])',message))
    if job_id and re.fullmatch(JOB_ID, job_id) and literal(job_id):return job_id
    # A task also answers to the files it touches, the title the console shows,
    # not only its id; an ambiguous file must not select one task over another.
    matches = [row['id'] for row in (context or {}).get('jobs', [])
               if literal(row['id']) or literal(row['id'][-8:])
               or any(named(name) for name in (row.get('trace_names') or []) if name)]
    if len(matches) == 1 and (not job_id or job_id == matches[0]):return matches[0]
    if len(matches)>1:return ''
    if re.search(r'最新|最近|刚刚|刚才提交',message):
        candidates=(context or {}).get('jobs',[])
        for word,status in (('失败','failed'),('运行中','running'),('完成','completed'),('取消','cancelled')):
            # A cancellation verb does not mean "latest cancelled task".
            if word in message and (word!='取消' or '已取消' in message):
                candidates=[row for row in candidates if row.get('status')==status]
        if candidates:
            resolved=max(candidates,key=lambda row:row.get('created',0))['id']
            if not job_id or job_id==resolved:return resolved
    if job_id:raise ValueError('job must be explicitly selected')
    return ''


def validate_parameters(action, value, message, context):
    if value is None:value = {}
    if not isinstance(value, dict) or set(value) - set(PARAMETERS.get(action, ())):
        raise ValueError('invalid action parameters')
    value = {key: item for key, item in value.items() if item is not None and item != ''
             and (item != [] or key == 'history_ids' and any(word in message for word in ('清除历史', '不使用历史', '不用历史')))}
    output = dict(value)
    if 'application_name' in value:
        from .assistant_intents import requested_application
        name=value['application_name']
        expected=(context or {}).get('semantic_intent',{}).get('application_name') or requested_application(message,context)
        if not isinstance(name,str) or not 1<=len(name)<=128 or any(ord(c)<32 for c in name) or name!=expected:
            raise ValueError('application must be explicitly named')
    if action=='import_version' and not value.get('version_name'):
        raise ValueError('explicit version is required')
    for key, items in (('dataset_ids', 'datasets'), ('history_ids', None)):
        if key not in value:continue
        ids = value[key]
        if not isinstance(ids, list) or len(ids) > 30 or len(set(x for x in ids if isinstance(x, str))) != len(ids):
            raise ValueError('invalid selected identities')
        attached = {row['id'] for row in (context or {}).get('attachments', [])} if key == 'dataset_ids' else set()
        from .assistant_intents import named_datasets
        named={row['id'] for row in named_datasets(message,context or {})} if key=='dataset_ids' else set()
        if any(not isinstance(x, str) or not x or (x not in message and x not in attached and x not in named) for x in ids):
            raise ValueError('selection must be explicitly named')
        if items and any(x not in {row['id'] for row in (context or {}).get(items, [])} for x in ids):
            raise ValueError('unknown dataset')
    for key, items in (('profile_id', 'profiles'), ('root_id', 'roots'), ('account_id', 'accounts')):
        if key not in value:continue
        identity = value[key]
        rows = (context or {}).get(items, [])
        row = next((row for row in rows if row['id'] == identity), None)
        name = row.get('name', row.get('label', row.get('username',''))) if row else ''
        names = [item for item in rows if item.get('name', item.get('label', item.get('username',''))) == name]
        if key=='account_id':
            from .assistant_intents import account_named
            if not row or not account_named(row,message):raise ValueError('account must be explicitly and uniquely named')
        if not row or not (identity in message or name and name in message and len(names) == 1 or any(alias in message for alias in (row or {}).get('aliases',[]))):
            raise ValueError('resource must be explicitly and uniquely named')
    from ..vnext.platform_scope import PLATFORMS
    for key, allowed in (('analysis_kind', TASK_KINDS), ('mode', MODES), ('frame_platform', PLATFORMS), ('side', ('target', 'baseline')), ('kind', ('trace', 'metrics', 'windows'))):
        if key in value and value[key] not in allowed:raise ValueError('invalid form option')
    from ..analysis_intensity import validate_intensity
    validate_intensity(value.get('analysis_intensity','medium'))
    if 'frame_platform_by_side' in value:
        from ..vnext.platform_scope import validate_side_platforms
        from .assistant_intents import automatic_platform_requested
        validate_side_platforms(value['frame_platform_by_side'])
        if automatic_platform_requested(message):
            output.pop('frame_platform_by_side')
            output['frame_platform']='auto'
        elif not ('卓易通' in message and any(word in message.lower() for word in ('安卓','aosp'))):
            raise ValueError('cross-platform comparison must be explicitly requested')
    if 'relative_path' in value:
        path = value['relative_path']
        default_root=path=='.' and any(row['id']==value.get('root_id') and message.strip() in row.get('aliases',[]) for row in (context or {}).get('roots',[]))
        if not isinstance(path, str) or not path or len(path) > 1024 or path not in message and not default_root:
            raise ValueError('path must be literal')
        if path.startswith(('/', '\\')) or ':' in path or '..' in path.replace('\\', '/').split('/'):
            raise ValueError('invalid relative path')
    for key in ('version_name','product_name'):
        if key in value and (not isinstance(value[key],str) or not value[key] or len(value[key])>128 or value[key] not in message):
            raise ValueError('version selection must be literal')
    if 'evidence_id' in value and (not isinstance(value['evidence_id'], str) or not value['evidence_id'] or len(value['evidence_id']) > 128 or value['evidence_id'] not in message):
        raise ValueError('evidence must be explicitly named')
    if 'test_case_name' in value and (not isinstance(value['test_case_name'],str) or not value['test_case_name'] or len(value['test_case_name'])>256 or value['test_case_name'] not in message):
        raise ValueError('test case must be explicitly named')
    if 'test_case_names' in value:
        from .case_selection import selected_cases
        try:names=selected_cases(value)
        except WorkbenchError:raise ValueError('invalid test cases') from None
        if any(name not in message for name in names):raise ValueError('test cases must be explicitly named')
    if 'dataset_roles' in value:
        roles=value['dataset_roles']
        if not isinstance(roles,dict) or set(roles)!=set(value.get('dataset_ids',[])) or any(side not in ('target','baseline') for side in roles.values()):raise ValueError('invalid dataset roles')
    if 'urls' in value:
        from urllib.parse import urlsplit
        urls=value['urls']
        if not isinstance(urls,list) or not 1<=len(urls)<=10 or any(not isinstance(url,str) or url not in message for url in urls):raise ValueError('invalid literal links')
        for url in urls:
            parsed=urlsplit(url)
            if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:raise ValueError('invalid source URL')
    if 'name' in value and (not isinstance(value['name'],str) or not 1<=len(value['name'])<=128 or value['name'] not in message):raise ValueError('project name must be literal')
    if 'sources' in value:
        sources=value['sources']
        from .version_source_contract import MAX_GROUPS_PER_SIDE
        if not isinstance(sources,list) or not 2<=len(sources)<=2*MAX_GROUPS_PER_SIDE:raise ValueError('comparison requires bounded explicit sources')
        if len(sources)!=2 and not all(isinstance(source,dict) and source.get('source_kind')=='version' for source in sources):raise ValueError('only version lists support multiple sources per side')
        for source in sources:
            if not isinstance(source,dict) or source.get('source_kind') not in ('directory','version','dataset'):raise ValueError('invalid comparison source')
            if source['source_kind']=='dataset':
                if set(source)!={'source_kind','dataset_id','side'}:raise ValueError('invalid dataset comparison source')
                validate_parameters('submit_analysis',dict(dataset_ids=[source['dataset_id']]),message,context)
                if source.get('side') not in ('target','baseline'):raise ValueError('invalid comparison side')
                continue
            source_action='import_'+source['source_kind']
            validate_parameters(source_action,{key:item for key,item in source.items() if key not in ('source_kind','side')},message,context)
            if source.get('side') not in ('target','baseline'):raise ValueError('invalid comparison side')
        if {source['side'] for source in sources}!={'target','baseline'}:raise ValueError('comparison requires target and baseline')
        if any(sum(source['side']==side for source in sources)>MAX_GROUPS_PER_SIDE for side in ('target','baseline')):raise ValueError('too many comparison versions on one side')
        identities=[(source.get('product_name',''),source.get('version_name'),source['side']) for source in sources if source['source_kind']=='version']
        if len(identities)!=len(set(identities)):raise ValueError('duplicate comparison version')
    return output
