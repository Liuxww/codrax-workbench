"""Measure the public automatic-startup task path without mutating service tasks."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from threading import Event,Thread

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace',type=Path)
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--target',action='append',required=True)
    parser.add_argument('--baseline',action='append',default=[])
    parser.add_argument('--native-library',type=Path)
    parser.add_argument('--reference-library',type=Path)
    parser.add_argument('--child',action='store_true')
    parser.add_argument('--profile',action='store_true',help='Profile each launch investigation in its worker thread')
    args=parser.parse_args()
    if args.workspace.exists():parser.error('choose a fresh workspace')
    if args.child:
        from perfsage.vnext import tasks
        if args.profile:
            import cProfile
            import hashlib
            from perfsage import startup_pipeline
            original=startup_pipeline.describe_startup
            profiles=args.workspace/'profiles';profiles.mkdir(parents=True)
            def describe(row,facts):
                profile=cProfile.Profile();profile.enable()
                try:return original(row,facts)
                finally:
                    profile.disable()
                    name=hashlib.sha256(str(row.get('startup_id')).encode('utf8')).hexdigest()[:16]
                    profile.dump_stats(str(profiles/(name+'.prof')))
            startup_pipeline.describe_startup=describe
            parse_original=startup_pipeline._parse_cached
            def parse(path,*arguments,**options):
                profile=cProfile.Profile();profile.enable()
                try:return parse_original(path,*arguments,**options)
                finally:
                    profile.disable()
                    name=hashlib.sha256(str(path).encode('utf8')).hexdigest()[:16]
                    profile.dump_stats(str(profiles/('parse-'+name+'.prof')))
            startup_pipeline._parse_cached=parse
        config=json.loads(args.config.read_text(encoding='utf8'))
        config['frame_platform']='aosp';config['workers']=2
        import psutil
        stop=Event();peak=[0];process=psutil.Process()
        def sample():
            while not stop.is_set():
                total=0
                for item in [process]+process.children(recursive=True):
                    try:total+=item.memory_info().rss
                    except (psutil.NoSuchProcess,psutil.AccessDenied):pass
                peak[0]=max(peak[0],total);stop.wait(.25)
        monitor=Thread(target=sample,daemon=True);monitor.start()
        started=perf_counter()
        try:
            submitted=tasks.submit_startup_task(args.workspace,'startup-kernels',args.target,
                baseline=args.baseline,configuration=config)
            result=tasks.execute_task(args.workspace,submitted['run_id'])
        finally:stop.set();monitor.join()
        elapsed=perf_counter()-started
        measurement=dict(seconds=elapsed,status=result,run_id=submitted['run_id'],
            sampled_peak_tree_rss_bytes=peak[0],profiled=args.profile,
            input_scope=dict(target_paths=len(args.target),baseline_paths=len(args.baseline),
                             requested_mode='comparison' if args.baseline else 'independent'))
        (args.workspace/'measurement.json').write_text(json.dumps(measurement,indent=2),encoding='utf8')
        print(json.dumps(measurement,indent=2),flush=True)
        return
    args.workspace.mkdir(parents=True)
    for name,library in (('reference',args.reference_library),('candidate',args.native_library)):
        environment=dict(os.environ)
        environment['PERFSAGE_NATIVE_LIBRARY']=str(library.resolve())
        environment['PERFSAGE_INTERVAL_LIBRARY']=str(library.resolve())
        environment['PERFSAGE_DISABLE_NATIVE']='0'
        environment['PYTHONHASHSEED']='0'  # Existing set-derived tied entries must be reproducible.
        command=[sys.executable,__file__,str(args.workspace/name),'--config',str(args.config),'--child']
        for path in args.target:command.extend(['--target',path])
        for path in args.baseline:command.extend(['--baseline',path])
        if args.profile:command.append('--profile')
        print('stage=startup native='+name,flush=True)
        subprocess.run(command,env=environment,check=True)


if __name__=='__main__':main()
