"""Package explicit reviewed deployment files, never user data or config."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import runpy
import zipfile


ROOT=Path(__file__).resolve().parents[1]


def build(wheel,output):
    version=runpy.run_path(str(ROOT/'src/perfsage/workbench/ui_assets.py'))['workbench_version']
    workbench_build=version(ROOT,building=True)
    wheel=Path(wheel) if wheel else None
    directory=ROOT/'deploy'/'workbench-linux'
    timer_units=('perfsage-update@.service','perfsage-update@.timer')
    filenames=('install.sh','start.py','update.py','online_update.py','migrate.py','source_runtime.py','native_deployment.py',
               'release_runtime.py','release_probe.py','release_probe_service.py','install_mcp.py','diagnose_upload.py',
               'acceptance-sys.json','online_update.py',*timer_units,
               'retired-source.json','render.py','verify.py','nginx.conf.in','perfsage.service','deployment-assistant.example.json')
    files={'README.md':(directory/'README.md').read_bytes()}
    # Exactly one deployment model: systemd supervises the loopback backend,
    # nginx is the external HTTP entry. Root wrappers delegate to these scripts.
    for name in filenames:
        files['deploy/workbench-linux/'+name]=(directory/name).read_bytes()
    for name in ('start.py','update.py'):
        files[name]=(ROOT/name).read_bytes()
    for name in ('install.sh','nginx.conf.in','perfsage.service',*timer_units):
        if b'\r' in files['deploy/workbench-linux/'+name]:raise ValueError('Linux file must use LF: '+name)
    # Use the release's own resource contract, so a source bundle can actually
    # assemble a fixed generation without missing product documents.
    model=ast.parse((directory/'release_runtime.py').read_text(encoding='utf8'))
    resources=next(ast.literal_eval(node.value) for node in model.body
                   if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='FILES' for t in node.targets))
    for relative in resources:
        files[relative]=(ROOT/relative).read_bytes()
    files['README.md']=files['README.md'].replace(b'../../docs/workbench-common-commands.md',b'docs/workbench-common-commands.md')
    files['docs/workbench-common-commands.md']=files['docs/workbench-common-commands.md'].replace(b'../deploy/workbench-linux/README.md',b'../README.md')
    if wheel:
        with zipfile.ZipFile(wheel) as package:
            for name in ('deployment.py','contracts.py','web/app.js','web/index.html','web/style.css'):
                if package.read('perfsage/workbench/'+name)!=(ROOT/'src'/'perfsage'/'workbench'/name).read_bytes():
                    raise ValueError('Rebuild optional wheel to match current workbench source: '+name)
        files[wheel.name]=wheel.read_bytes()
    # Ship a complete source tree for direct execution; never include runtime,
    # private config, real traces or compiled/temporary files.
    files['pyproject.toml']=(ROOT/'pyproject.toml').read_bytes()
    for guide in (ROOT/'src/perfsage/vnext/guides').glob('*.md'):
        files[guide.relative_to(ROOT).as_posix()]=guide.read_bytes()
    for directory_name in ('src','templates','static','native'):
        for path in (ROOT/directory_name).rglob('*'):
            vendored=directory_name=='native' and 'boost' in path.relative_to(ROOT).parts
            if path.is_symlink():raise ValueError('Source bundle cannot include a link: '+str(path))
            demo=path.parent==ROOT/'src/perfsage/workbench/web/guide' and path.suffix=='.mp4'
            if path.is_file() and '__pycache__' not in path.parts and (vendored or demo or path.suffix in ('.py','.json','.html','.css','.js','.xlsx','.svg','.png','.woff2','.cpp','.h')):
                files[path.relative_to(ROOT).as_posix()]=path.read_bytes()
    # First deployment runs the canonical native smoke suite. Ship its sources
    # and synthetic fixtures, without Python test environments or build outputs.
    for path in (ROOT/'tests').glob('native*.cpp'):
        files[path.relative_to(ROOT).as_posix()]=path.read_bytes()
    for relative in ('tests/fixtures/native_parallel/population_groups.json',
                     'tests/fixtures/native_parallel/4/population_history.json'):
        files[relative]=(ROOT/relative).read_bytes()
    hashes={name:hashlib.sha256(data).hexdigest() for name,data in files.items()}
    files['release.json']=(json.dumps(dict(schema='perfsage-linux-http-bundle/1',
        workbench_build=workbench_build,
        protocol='http',ip_selection='deployment-time RFC1918 IPv4',
        linux_runtime_verification='pending',files_sha256=hashes),indent=2)+'\n').encode()
    files['SHA256SUMS']=''.join(hashlib.sha256(data).hexdigest()+'  '+name+'\n' for name,data in sorted(files.items())).encode()
    output=Path(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for name,data in files.items():archive.writestr(name,data)
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        for name,data in files.items():assert archive.read(name)==data
    return dict(path=str(output.resolve()),sha256=hashlib.sha256(output.read_bytes()).hexdigest(),files=len(files))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheel',help='Optional verified distribution wheel; not used by source deployment')
    parser.add_argument('--output',default=str(ROOT/'outputs/workbench-local/perfsage-linux-http.zip'))
    args=parser.parse_args()
    print(json.dumps(build(args.wheel,args.output),indent=2))
