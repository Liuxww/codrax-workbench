"""Local default-profile registration; never invokes a model or edits tools."""
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from .storage import encode, audit


DEFAULT_PROFILES = "SELECT * FROM profiles WHERE project_id IS NULL AND name IN ('默认分析','基础规则（无模型）') ORDER BY id"
GIT_REVISION = re.compile(r'[0-9a-fA-F]{7,40}(?:-dirty)?')


def _hash_executable(path, digest):
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)


def _release_revision(path):
    """Local paired builds can omit Go build metadata. Bind the receipt to this binary."""
    try:
        release = json.loads(Path(path).with_name('release.json').read_text(encoding='utf-8'))
        revision = release.get('codrax_revision') if isinstance(release, dict) else None
        if not isinstance(revision, str) or not GIT_REVISION.fullmatch(revision):
            return None
        digest = hashlib.sha256()
        _hash_executable(path, digest)
        if digest.hexdigest() == release.get('codrax_sha256'):
            return revision
    except (OSError, ValueError):
        return None


def agent_versions(store):
    """Snapshot the default profile's CLI versions once, outside the login path."""
    with store.db() as db:
        profile = db.execute(DEFAULT_PROFILES).fetchone()
    config = json.loads(profile['config']).get('codrax') if profile else None
    if not config or not config.get('enabled'):
        return []
    versions = []
    for path in dict.fromkeys(item if isinstance(item, str) else item['path'] for item in config['executables']):
        try:
            result = subprocess.run([path, '--version'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=3, check=True)
        except (OSError, subprocess.SubprocessError):
            versions.append(None)
            continue
        match = re.fullmatch(rb'codrax ([\w.+-]+)(?: \(built [^;\r\n]+(?:; revision ([\w-]+))?\))?', result.stdout.strip())
        if not match:
            versions.append(None)
            continue
        revision = (match[2] or b'').decode('ascii')
        if not GIT_REVISION.fullmatch(revision):
            revision = _release_revision(path)
        versions.append((match[1].decode('ascii'), revision))
    return [dict(version=item[0], revision=item[1]) if item else None for item in dict.fromkeys(versions)]


def connect_defaults(store, discover=shutil.which, *, executable=None, cwd=None, configuration=None):
    if configuration is not None:
        from ..vnext.codrax_runner import validate_config
        managed=dict(configuration)
        managed.setdefault('semantic_version','unconfigured')
        # Validate the complete operator section before changing any profile.
        # Auto versioning below hashes the executable and invocation arguments.
        if managed.get('enabled') and managed['semantic_version']=='unconfigured':
            managed['semantic_version']='codrax-auto-cli/1:pending'
        managed=validate_config(managed)
    with store.db() as db:
        profiles=[dict(row) for row in db.execute(DEFAULT_PROFILES)]
    updates=[]
    for profile in profiles:
        try:
            config=json.loads(profile['config'])
            codrax=dict(managed if configuration is not None else config.get('codrax') or {})
            endpoints=codrax.get('executables') or []
            if not endpoints and configuration is None:
                path=executable or discover('codrax')
                if path:
                    endpoints=[dict(id='Codrax 01',path=str(Path(path).resolve()),args=[
                        '--request','{request_prompt}','--htrace','{trace_path}','--root-causes-out','{output_json}'])]
                    if cwd:endpoints[0]['cwd']=cwd
            if not endpoints and configuration is None:continue
            codrax.update(enabled=codrax['enabled'] if configuration is not None else True,executables=endpoints)
            semantic=codrax.get('semantic_version','unconfigured')
            if codrax['enabled'] and (semantic=='unconfigured' or semantic.startswith('codrax-auto-cli/1:')):
                digest=hashlib.sha256()
                for endpoint in endpoints:
                    path=endpoint if isinstance(endpoint,str) else endpoint['path']
                    _hash_executable(path, digest)
                digest.update(encode(endpoints).encode('utf-8'))
                codrax['semantic_version']='codrax-auto-cli/1:'+digest.hexdigest()
            from ..vnext.codrax_runner import validate_config
            codrax=validate_config(codrax)
            config['codrax']=codrax
            if encode(config)!=profile['config']:updates.append((profile,config))
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            if configuration is not None:raise
            continue
    with store.db(write=True) as db:
        # Missing tools do not stop history/report access, but admission must not
        # silently turn the required default integration into a rules-only run.
        db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                   ('default_codrax_profiles',encode([row['id'] for row in profiles])))
        for profile,config in updates:
            changed=db.execute('UPDATE profiles SET config=?,revision=revision+1 WHERE id=? AND revision=?',
                (encode(config),profile['id'],profile['revision'])).rowcount
            if changed:audit(db,None,'profile.codrax_default',profile['id'])
    return len(updates)


def require_default_tool(db, profile):
    row=db.execute("SELECT value FROM settings WHERE key='default_codrax_profiles'").fetchone()
    if not row or profile['id'] not in json.loads(row[0]):return
    from .contracts import WorkbenchError
    from ..vnext.codrax_runner import validate_config
    try:
        config=json.loads(profile['config']).get('codrax',{})
        if not config.get('enabled'):raise ValueError('default tool missing')
        validate_config(config)
    except (ValueError,TypeError,KeyError,OSError):
        raise WorkbenchError('codrax_unavailable',503,message='默认 Codrax 未就绪，请检查服务端工具配置。') from None
