"""Isolated whole-task comparison of optional kernels on existing inputs."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('import_file',type=Path);parser.add_argument('workspace',type=Path)
    parser.add_argument('--native-library',type=Path,required=True)
    parser.add_argument('--reference-library',type=Path,
                        help='Old native build: isolate new kernels without disabling existing parsing acceleration')
    args=parser.parse_args()
    if args.workspace.exists():parser.error('choose a fresh workspace; preserve previous results')
    args.workspace.mkdir(parents=True)
    imported=json.loads(args.import_file.read_text(encoding='utf8'))
    config=args.workspace/'config.json';config.write_text(json.dumps(imported['config']),encoding='utf8')
    command=[sys.executable,str(Path(__file__).with_name('benchmark_analysis_regression.py')),
             '--config',str(config),'--workers','2','--indexed-results']
    for row in imported['sources']:
        command.extend(['--baseline' if row.get('side')=='baseline' else '--target',row['path']])
    for native in (False,True):
        environment=dict(os.environ)
        library=args.native_library if native else args.reference_library
        if library:environment['PERFSAGE_NATIVE_LIBRARY']=str(library.resolve())
        environment['PERFSAGE_DISABLE_NATIVE']='0' if library else '1'
        workspace=args.workspace/('candidate' if native else 'reference')
        selected=command+['--workspace',str(workspace)]
        if native:selected.extend(['--reference',str(args.workspace/'reference'/'conclusions.json')])
        print('stage=whole_task native='+str(native),flush=True)
        subprocess.run(selected,env=environment,check=True)


if __name__=='__main__':main()
