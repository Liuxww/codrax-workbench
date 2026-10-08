"""Local default-profile registration; never invokes a model or edits tools."""
import hashlib
import json
import shutil
from pathlib import Path
from .storage import encode, audit


def connect_defaults(store, discover=shutil.which, *, executable=None, cwd=None):
    with store.db() as db:
        profiles=[dict(row) for row in db.execute("SELECT * FROM profiles WHERE project_id IS NULL AND name IN ('默认分析','基础规则（无模型）')")]
    updates=[]
    for profile in profiles:
        try:
            config=json.loads(profile['config'])
            codrax=dict(config.get('codrax') or {})
            endpoints=codrax.get('executables') or []
            if not endpoints:
                path=executable or discover('codrax')
                if path:
                    endpoints=[dict(id='Codrax 01',path=str(Path(path).resolve()),args=[
                        '--request','{request_prompt}','--htrace','{trace_path}','--root-causes-out','{output_json}'])]
                    if cwd:endpoints[0]['cwd']=cwd
            if not endpoints:continue
            codrax.update(enabled=True,executables=endpoints)
            semantic=codrax.get('semantic_version','unconfigured')
            if semantic=='unconfigured' or semantic.startswith('codrax-auto-cli/1:'):
                digest=hashlib.sha256()
                for endpoint in endpoints:
                    path=endpoint if isinstance(endpoint,str) else endpoint['path']
                    with Path(path).open('rb') as stream:
                        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
                digest.update(encode(endpoints).encode('utf-8'))
                codrax['semantic_version']='codrax-auto-cli/1:'+digest.hexdigest()
            from ..vnext.codrax_runner import validate_config
            codrax=validate_config(codrax)
            config['codrax']=codrax
            if encode(config)!=profile['config']:updates.append((profile,config))
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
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
