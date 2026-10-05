"""Full regression with source fingerprints before/after a shared-workspace run."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]


def snapshot():
    files=[ROOT/'pyproject.toml']
    for directory in ('src','static','templates','tests'):
        files.extend(path for path in (ROOT/directory).rglob('*') if path.is_file() and
                     path.suffix in ('.py','.js','.cjs','.html','.css','.json'))
    return {str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest() for path in files}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='outputs/current-quality')
    args=parser.parse_args();output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    before=snapshot();(output/'source-before.json').write_text(json.dumps(before,indent=2),encoding='utf8')
    started=time.perf_counter()
    with (output/'final.log').open('w',encoding='utf8') as log:
        result=subprocess.run([sys.executable,'-m','pytest','-q','--tb=short',
            '--junitxml='+str(output/'final.xml')],cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT)
    after=snapshot();(output/'source-after.json').write_text(json.dumps(after,indent=2),encoding='utf8')
    manifest=dict(python=sys.version,executable=sys.executable,seconds=time.perf_counter()-started,
                  returncode=result.returncode,changed_during_run=[path for path in sorted(set(before)|set(after))
                    if before.get(path)!=after.get(path)],log=str(output/'final.log'),junit=str(output/'final.xml'))
    (output/'final-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
    print(json.dumps(manifest,indent=2));return result.returncode


if __name__=='__main__':raise SystemExit(main())
