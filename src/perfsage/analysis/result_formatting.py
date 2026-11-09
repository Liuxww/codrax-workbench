"""Format saved measurements and object identities without inferring evidence."""
import math
import json


def priority_pair_text(hypothesis):
    """Use the saved parent witness; child priorities cannot replace it."""
    relation=hypothesis.get('priority_relation')
    if relation is not None:
        waiting=relation.get('waiting_priority');blocker=relation.get('blocker_priority')
    else:
        detail=hypothesis.get('priority_detail') or {}
        waiting=detail.get('waiting_thread_priority');blocker=detail.get('blocker_thread_priority')
    return '等待线程优先级 %s；阻塞线程优先级 %s' % (
        waiting if waiting is not None else '未记录',blocker if blocker is not None else '未记录')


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


def blocker_state_text(observation):
    """Display native-selected observations, without selecting a state here."""
    if not isinstance(observation,dict) or observation.get('schema')!='native-blocker-state-observation/1':return ''
    measured=[]
    for row in observation.get('components') or []:
        if not isinstance(row,dict):continue
        amount=row.get('observed_ns');label=row.get('label')
        if not isinstance(label,str) or not isinstance(amount,(int,float)) or isinstance(amount,bool) or not math.isfinite(amount) or amount<0:continue
        text='%s %.3f ms'%(label,amount/1e6)
        obj=io_object_label(row.get('io_detail'))
        if obj:text+='（'+obj+'）'
        measured.append(text)
    if not measured:return ''
    return '阻塞线程状态：'+'；'.join(measured)


def saved_io_objects(cause):
    """Read saved nested/merged IO facts; retain identities and estimates intact."""
    output=[];seen=set();visited=set()
    def collect(row,depth):
        if not isinstance(row,dict) or depth>16 or id(row) in visited:return
        visited.add(id(row))
        detail=row.get('io_detail') or {}
        if not isinstance(detail,dict):detail={}
        observation=(row.get('sleep_detail') or {}).get('blocker_state_observation') or row.get('blocker_state_observation') or {}
        observed_io=[]
        if isinstance(observation,dict) and observation.get('schema')=='native-blocker-state-observation/1':
            observed_io=[item['io_detail'] for item in observation.get('components') or []
                         if isinstance(item,dict) and isinstance(item.get('io_detail'),dict)]
        for item in ([detail]+list(detail.get('other_files') or [])+list(row.get('io_objects') or [])+observed_io):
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
