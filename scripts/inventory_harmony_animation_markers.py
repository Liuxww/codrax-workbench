"""Read actual animation markers; inventory only, never a matching whitelist."""
import argparse
from collections import defaultdict
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.trace_streamer import prepare,TraceStreamerIndex
from perfsage.progressive_facts import canonicalize_dynamic_name

PATTERN=re.compile(r'animat|animator|transition|spring|interpolat|curve|motion|implicit|onFinish',re.I)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--trace',action='append',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--tool',required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    results=[]
    for number,filename in enumerate(args.trace):
        source=Path(filename).resolve()
        print('解析并搜集动效点位：'+source.name,flush=True)
        digest=sha256()
        with source.open('rb') as stream:
            for chunk in iter(lambda:stream.read(4*1024*1024),b''):digest.update(chunk)
        db=prepare(source,digest.hexdigest(),args.output/('temporary-'+str(number)),dict(executable=args.tool,timeout_seconds=300))
        grouped=defaultdict(lambda:dict(count=0,threads=defaultdict(int),examples=[],min_ms=None,max_ms=0.,async_count=0))
        with TraceStreamerIndex(db) as index:
            names=index.thread_names()
            catalog=index.function_catalog()
            selected=[row['name'] for row in catalog if PATTERN.search(row['name'])]
            for row in index.select_functions(selected):
                raw=row['function_name'];template=canonicalize_dynamic_name(raw)['template']
                value=grouped[template];value['count']+=1
                tid=row['owner_tid'];value['threads'][str(tid)+' '+names.get(str(tid),'')]+=1
                duration=(row['end_ns']-row['start_ns'])/1e6
                value['min_ms']=min(value['min_ms'],duration) if value['min_ms'] is not None else duration
                value['max_ms']=max(value['max_ms'],duration)
                value['async_count']+=int(row['async_marker'])
                if len(value['examples'])<3:value['examples'].append(dict(name=raw,relative_ms=(row['start_ns']-index.bounds[0])/1e6,duration_ms=duration,tid=tid,parent_id=row['parent_id']))
            results.append(dict(trace=source.name,thread_names=names,trace_duration_ms=(index.bounds[1]-index.bounds[0])/1e6,
                                marker_count=sum(v['count'] for v in grouped.values()),markers=[dict(name=k,**v) for k,v in sorted(grouped.items(),key=lambda x:(-x[1]['count'],x[0]))]))
        print('点位模板 %d，实际切片 %d'%(len(grouped),results[-1]['marker_count']),flush=True)
    (args.output/'animation-markers.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    html='<meta charset="utf-8"><title>鸿蒙实际动效点位</title><style>body{font:14px system-ui;margin:32px}td,th{padding:10px;border-bottom:1px solid #ddd;text-align:left}table{border-collapse:collapse;width:100%}code{overflow-wrap:anywhere}</style><h1>鸿蒙 Trace 动效点位搜集</h1><p>官方工具导出的真实切片。名称搜索仅用于搜集，不是帧匹配白名单；出现次数不是覆盖帧数。需进一步验证事件身份及双侧顺序，才能作为切分边界。</p>'
    for result in results:
        html+='<h2>'+escape(result['trace'])+'</h2><table><tr><th>点位模板</th><th>次数</th><th>所属线程</th><th>切片时长范围 ms</th><th>实际名称示例</th></tr>'
        for row in result['markers']:
            html+='<tr><td><code>%s</code></td><td>%d</td><td>%s</td><td>%.3f~%.3f</td><td>%s</td></tr>'%(escape(row['name']),row['count'],escape('; '.join('%s (%d)'%(k,n) for k,n in row['threads'].items())),row['min_ms'],row['max_ms'],escape(row['examples'][0]['name']))
        html+='</table>'
    (args.output/'animation-markers.html').write_text(html,encoding='utf-8')


if __name__=='__main__':main()
