"""Package explicit reviewed deployment files, never user data or config."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile


ROOT=Path(__file__).resolve().parents[1]


def build(wheel,output):
    wheel=Path(wheel)
    directory=ROOT/'deploy'/'workbench-linux'
    filenames=('README.md','install.sh','start.py','start_user.py','update.py','migrate.py','render.py','verify.py','nginx.conf.in','perfsage.service','deployment-assistant.example.json')
    files={name:(directory/name).read_bytes() for name in filenames}
    for name in ('install.sh','nginx.conf.in','perfsage.service'):
        if b'\r' in files[name]:raise ValueError('Linux deployment file must use LF: '+name)
    with zipfile.ZipFile(wheel) as package:
        for name in ('deployment.py','contracts.py','web/app.js','web/index.html','web/style.css'):
            if package.read('perfsage/workbench/'+name)!=(ROOT/'src'/'perfsage'/'workbench'/name).read_bytes():
                raise ValueError('Rebuild wheel to match current workbench source: '+name)
    files[wheel.name]=wheel.read_bytes()
    hashes={name:hashlib.sha256(data).hexdigest() for name,data in files.items()}
    files['release.json']=(json.dumps(dict(schema='perfsage-linux-http-bundle/1',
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
    parser.add_argument('--wheel',default=str(ROOT/'outputs/workbench-local/dist/perfsage-0.1.0-py3-none-any.whl'))
    parser.add_argument('--output',default=str(ROOT/'outputs/workbench-local/perfsage-linux-http.zip'))
    args=parser.parse_args()
    print(json.dumps(build(args.wheel,args.output),indent=2))
