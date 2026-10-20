"""Format saved measurements and object identities without inferring evidence."""
import math
import json


def impact_text(*records):
    for record in records:
        for key,scale in (('impact_duration_ns',1e6),('impact_ns',1e6),('impact_duration_ms',1)):
            value=(record or {}).get(key)
            if isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>=0:
                return '%.2f ms'%(value/scale)
    return '未量化'


def io_object_label(detail):
    if not isinstance(detail,dict):return None
    for key in ('file','file_path','path'):
        value=detail.get(key)
        if isinstance(value,str) and value.strip():return value
    dev=detail.get('dev');ino=detail.get('ino_text')
    if ino is None or ino=='':ino=detail.get('ino')
    if dev is not None and dev!='' and ino is not None and ino!='':return 'dev %s ino %s'%(dev,ino)
    return None


def saved_io_objects(cause):
    """Read saved nested/merged IO facts; retain identities and estimates intact."""
    output=[];seen=set();visited=set()
    def collect(row,depth):
        if not isinstance(row,dict) or depth>16 or id(row) in visited:return
        visited.add(id(row))
        detail=row.get('io_detail') or {}
        if not isinstance(detail,dict):detail={}
        for item in ([detail]+list(detail.get('other_files') or [])+list(row.get('io_objects') or [])):
            label=io_object_label(item)
            if label is None:continue
            projected=dict(item,file=label)
            identity=json.dumps(projected,sort_keys=True,ensure_ascii=False)
            if identity not in seen:seen.add(identity);output.append(projected)
        collect(row.get('state_hypothesis'),depth+1)
        collect((row.get('sleep_detail') or {}).get('root_cause'),depth+1)
        for item in row.get('merged_explanations') or []:collect(item,depth+1)
    collect(cause,0)
    return output
