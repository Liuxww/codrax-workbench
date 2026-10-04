"""Read cached original Trace facts to audit input-to-startup evidence (no inference)."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',default='outputs/harmony-multi-app-startup-20261003/manifest.json')
    parser.add_argument('--cache',default='outputs/startup-auto-20261002/harmony/trace_cache')
    parser.add_argument('--output',default='outputs/harmony-startup-input-audit/audit.json')
    args=parser.parse_args()
    result=[]
    for app in json.loads(Path(args.manifest).read_text(encoding='utf-8'))['applications']:
        source=Path(app['source']);digest=hashlib.sha256()
        with source.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
        artifacts=list((Path(args.cache)/(digest.hexdigest()+'.sqlite3.artifacts')).glob('*.json.gz'))
        if len(artifacts)!=1:raise ValueError('expected one cached snapshot for '+str(source))
        print('Reading original facts:',source,flush=True)
        with gzip.open(artifacts[0],'rt',encoding='utf-8') as stream:raw=json.load(stream)
        names=raw['thread_names'];pids=raw.get('thread_process_ids',{})
        start=(app['source_interval_us'][0]+100000)*1000
        stop=app['source_interval_us'][1]*1000
        keywords=re.compile(r'DispatchTouchEvent|touchEventDispatch|Pointer|touchId|InputEvent|Launch|StartAbility|startAbility|StartUIAbility|StartSpecifiedAbility|OnStart|OnCreate|HandleLaunchApplication|spawn|LoadApplication|LoadAbility|StartProcess|photos|amap',re.I)
        counts=Counter();near=[];ups=[]
        for tid,functions in raw['functions'].items():
            for f in functions:
                name=f['name']
                if not keywords.search(name):continue
                counts[name]+=1
                row=dict(thread_id=int(tid),process_id=pids.get(tid,pids.get(int(tid))),thread_name=names.get(tid,names.get(int(tid))),
                    start_us=f['start_ns']/1000,end_us=f['end_ns']/1000,name=name,marker_complete=f.get('marker_complete'))
                if 'DispatchTouchEvent' in name and re.search(r'\btype\s*[=:]\s*1\b',name):ups.append(row)
                if start-3_000_000_000<=f['start_ns']<=stop:near.append(row)
        near.sort(key=lambda r:r['start_us']);ups.sort(key=lambda r:r['start_us'])
        binders=[b for b in raw.get('binder_events',[]) if start-3_000_000_000<=b['timestamp_ns']<=stop]
        item=dict(source=str(source),application_name=app['application_name'],main_thread_id=app['thread_id'],
            application_start_us=start/1000,input_up_count=len(ups),input_up_events=ups,
            nearby_events=near,binder_events=binders,marker_counts=counts.most_common(80))
        result.append(item)
        print('App:',app['application_name'],'UP events:',len(ups),'nearby events:',len(near),flush=True)
        for row in near:
            if start/1000-100000<=row['start_us']<=start/1000+50000 and re.search(r'type=1|StartUIAbilityBySCB|HandleLaunchApplication|photos|amap|LoadApplication|LoadAbility|StartProcess|spawn',row['name'],re.I):
                print(json.dumps(row,ensure_ascii=True),flush=True)
        del raw
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Audit:',output.resolve(),flush=True)


if __name__=='__main__':main()
