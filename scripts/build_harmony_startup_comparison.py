"""Build multi-app startup test captures from real HiTrace .sys containers.

Copy event-format/process metadata and complete raw CPU pages around a real
launch. Apply a single monotonic clock warp to all CPU pages; never fabricate
startup/function/scheduler events or inject precomputed analysis conclusions.
"""
import argparse
import gc
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.startup_pipeline import _parse_cached
from perfsage.startup_harmony import locate_startups
from perfsage.startup_auto import run_startup_traces
from perfsage.sys_trace import (FILE_HEADER,SEGMENT_HEADER,PAGE_HEADER,EVENT_HEADER,
    PAGE_SIZE,SEGMENT_RAW_TRACE)


def warp_ns(time,origin,scale,adjustments):
    return round(origin+(time-origin)*scale+sum(
        max(0,min(time,b)-a)*scale*(factor-1) for a,b,factor in adjustments))


def mutate_page(page,origin,scale,adjustments):
    result=bytearray(page)
    base=PAGE_HEADER.unpack_from(page)[0]
    newbase=warp_ns(base,origin,scale,adjustments)
    struct.pack_into('@Q',result,0,newbase)
    cursor=PAGE_HEADER.size
    while cursor+EVENT_HEADER.size<=PAGE_SIZE:
        delta,size=EVENT_HEADER.unpack_from(page,cursor)
        if not size:break
        if cursor+EVENT_HEADER.size+size>PAGE_SIZE:raise ValueError('raw event exceeds page')
        newdelta=warp_ns(base+delta,origin,scale,adjustments)-newbase
        if not 0<=newdelta<=0xffffffff:raise ValueError('warped page timestamp delta overflows uint32')
        struct.pack_into('@I',result,cursor,newdelta)
        cursor+=EVENT_HEADER.size+((size+3)&~3)
    return bytes(result)


def page_bounds(page):
    base=PAGE_HEADER.unpack_from(page)[0];cursor=PAGE_HEADER.size;first=last=None
    while cursor+EVENT_HEADER.size<=PAGE_SIZE:
        delta,size=EVENT_HEADER.unpack_from(page,cursor)
        if not size:break
        if cursor+EVENT_HEADER.size+size>PAGE_SIZE:raise ValueError('raw event exceeds page')
        stamp=base+delta
        first=stamp if first is None else min(first,stamp)
        last=stamp if last is None else max(last,stamp)
        cursor+=EVENT_HEADER.size+((size+3)&~3)
    return first,last


def write_sample(source,destination,lo,hi,origin,scale,adjustments):
    destination.parent.mkdir(parents=True,exist_ok=True)
    page_count=0
    with source.open('rb') as stream,destination.open('wb') as out:
        header=stream.read(FILE_HEADER.size)
        cpu_count=(FILE_HEADER.unpack(header)[3]>>1)&0x1f
        out.write(header)
        while stream.tell()<source.stat().st_size:
            segment_type,size=SEGMENT_HEADER.unpack(stream.read(SEGMENT_HEADER.size))
            if not SEGMENT_RAW_TRACE<=segment_type<=SEGMENT_RAW_TRACE+cpu_count:
                data=stream.read(size);out.write(SEGMENT_HEADER.pack(segment_type,size));out.write(data)
                continue
            pages=[]
            for _ in range(size//PAGE_SIZE):
                page=stream.read(PAGE_SIZE);first,last=page_bounds(page)
                if first is not None and first<=hi and last>=lo:
                    pages.append(mutate_page(page,origin,scale,adjustments))
            stream.seek(size%PAGE_SIZE,1)
            if pages:
                out.write(SEGMENT_HEADER.pack(segment_type,len(pages)*PAGE_SIZE))
                for page in pages:out.write(page)
                page_count+=len(pages)
    if not page_count:raise ValueError('no raw pages overlap startup')
    return page_count


def choose_work(facts,launch):
    spans=[s for s in facts['slices'] if s['thread_id']==launch['thread_id'] and not s.get('incomplete')
           and launch['start_us']<=s['start_us']<s['end_us']<=launch['first_frame_us']]
    selected=[]
    for tokens in [('JsAbilityStage::LoadModule','HandleLaunchApplication','JsUIAbility::Init'),
                   ('JsUIAbility::OnStart','PageRouterManager::RunPage'),
                   ('JsUIAbility::OnSceneCreated','JsUIAbility::OnForeground')]:
        candidates=[s for s in spans if any(t in s['name'] for t in tokens) and
            all(min(s['end_us'],p['end_us'])<=max(s['start_us'],p['start_us']) for p in selected)]
        if not candidates:
            candidates=[s for s in spans if
                all(min(s['end_us'],p['end_us'])<=max(s['start_us'],p['start_us']) for p in selected)]
        if not candidates:raise ValueError('source lacks three disjoint measured startup work intervals')
        selected.append(max(candidates,key=lambda s:s['end_us']-s['start_us']))
    return selected


def build(sources,output,cache):
    manifest=dict(synthetic=True,policy='real metadata/events retained; complete CPU pages cropped; all record timestamps share one monotonic transform',applications=[],samples=[])
    for app_index,source in enumerate(sources,1):
        source=Path(source).resolve()
        print('Discovering startup:',source,flush=True)
        facts,hit=_parse_cached(str(source),cache)
        launches=[r for r in locate_startups(facts,source) if r['first_frame_us'] is not None]
        if not launches:raise ValueError('No observed UIAbility startup with app RS submission: '+str(source))
        launch=max(launches,key=lambda r:(any('HandleLaunchApplication' in s['name'] for s in facts['slices']
            if s['thread_id']==r['thread_id']),r['first_frame_us']-r['start_us']))
        work=choose_work(facts,launch)
        lo=round((launch['start_us']-100_000)*1000)
        hi=round((launch['first_frame_us']+400_000)*1000)
        origin=round(launch['start_us']*1000)
        application=dict(source=str(source),application_name=launch['application_name'],thread_id=launch['thread_id'],
            startup_id=launch['startup_id'],source_interval_us=[lo/1000,hi/1000],work=[
                dict(name=s['name'],start_us=s['start_us'],end_us=s['end_us']) for s in work])
        manifest['applications'].append(application)
        print('Application:',launch['application_name'],'work:',[s['name'] for s in work],flush=True)
        profiles=[('baseline',1,.96,[0,0,0]),('baseline',2,1.,[0,0,0]),('baseline',3,1.04,[0,0,0]),
            ('target',1,.98,[80,0,0]),('target',2,1.01,[65,120,0]),('target',3,1.03,[95,0,140]),
            ('target',4,.90,[0,0,0]),('target',5,1.,[75,0,0])]
        for side,iteration,scale,delays in profiles:
            changes=[(round(s['start_us']*1000),round(s['end_us']*1000),
                1+delay*1000/((s['end_us']-s['start_us'])*scale)) for s,delay in zip(work,delays)]
            path=output/'traces'/('app-%d'%app_index)/side/('app-%d-%s-%d-constructed.sys'%(app_index,side,iteration))
            pages=write_sample(source,path,lo,hi,origin,scale,changes)
            manifest['samples'].append(dict(application_name=launch['application_name'],side=side,iteration=iteration,
                path=str(path.resolve()),scale=scale,added_work_ms=delays,raw_pages=pages,bytes=path.stat().st_size))
        del facts;gc.collect()
        (output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources',nargs='+')
    parser.add_argument('--output',default='outputs/harmony-multi-app-startup-20261003')
    parser.add_argument('--cache',default='outputs/startup-auto-20261002/harmony/trace_cache')
    parser.add_argument('--workers',type=int,default=2)
    parser.add_argument('--run',action='store_true')
    args=parser.parse_args();output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    manifest=build(args.sources,output,args.cache)
    if args.run:
        result=run_startup_traces([s['path'] for s in manifest['samples'] if s['side']=='target'],output/'report',
            baselines=[s['path'] for s in manifest['samples'] if s['side']=='baseline'],workers=args.workers,synthetic=True)
        from refresh_startup_report import refresh
        refresh(result['result_path'],manifest_path=output/'manifest.json')
        print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)


if __name__=='__main__':main()
