"""References originate in authorized local query results, never model-supplied URLs."""
from .identifiers import JOB_ID
import hashlib
import re

from .contracts import WorkbenchError


class ReportReferences:
    def __init__(self):
        self.sources={}
        self.jobs=[]
        self.question=''

    def register(self,result,question):
        if result.get('status')!='ready':return result
        job=result['job_id']
        if job not in self.jobs:self.jobs.append(job)
        self.question=result.get('question',question)[:2048]
        excerpts=[]
        for row in result.get('excerpts',[]):
            identity=row.get('excerpt_id') or hashlib.sha256(row['text'].encode()).hexdigest()
            key=(job,identity)
            if key not in self.sources:
                self.sources[key]=dict(reference=len(self.sources)+1,job_id=job,excerpt_id=identity,
                    sha256=result.get('sha256',''),text=row['text'],anchor=row.get('anchor',''))
            excerpts.append(dict(row,reference=self.sources[key]['reference']))
        return dict(result,excerpts=excerpts)

    def finish(self,reply):
        # Normalize explicit citation syntax only; the number must still resolve
        # to an excerpt actually retrieved in this turn. Never guess a replacement.
        reply=re.sub(r'\[\s*(?:n\s*=|ref(?:erence)?\s*[:=])\s*(\d+)\s*\]',
                     lambda match:'[%d]'%int(match.group(1)),reply,flags=re.I)
        cited={int(ref) for ref in re.findall(r'\[(\d+)\]',reply)}
        allowed={source['reference'] for source in self.sources.values()}
        if self.jobs and (cited-allowed or not cited and not re.search(r'未提供|没有提供|无法|不足|未记录|未知|请.*(?:明确|确认|指定)',reply)):
            raise WorkbenchError('invalid_report_citation',503,message='部分引用无法对应本轮已核验的报告证据，暂不能发布该结论。')
        if len(cited)>24:raise WorkbenchError('agent_budget_exceeded',429)
        result=dict(provider='langchain',reply=reply)
        if self.jobs:
            sources=[row for row in self.sources.values() if row['reference'] in cited]
            result.update(sources=sources,inquiry_context=dict(job_ids=self.jobs,question=self.question,
                references=[{key:row[key] for key in ('reference','job_id','excerpt_id')} for row in sources]))
            if len(self.jobs)==1:result['report_job_id']=self.jobs[0]
        return result


def validate_context(value):
    if (not isinstance(value,dict) or not {'job_ids','question'}<=set(value) or set(value)-{'job_ids','question','references','method_id'}
            or 'method_id' in value and (not isinstance(value['method_id'],str) or not re.fullmatch(r'method-[a-f0-9]{32}',value['method_id']))
            or not isinstance(value['job_ids'],list) or not 1<=len(value['job_ids'])<=2
            or any(not isinstance(job,str) or not re.fullmatch(JOB_ID,job) for job in value['job_ids'])
            or len(set(value['job_ids']))!=len(value['job_ids'])
            or not isinstance(value['question'],str) or not 1<=len(value['question'])<=2048):
        raise WorkbenchError('invalid_assistant_context')
    refs=value.get('references',[])
    if not isinstance(refs,list) or len(refs)>24:raise WorkbenchError('invalid_assistant_context')
    seen=set()
    for row in refs:
        if (not isinstance(row,dict) or set(row)!={'reference','job_id','excerpt_id'}
                or type(row['reference']) is not int or not 1<=row['reference']<=144 or row['reference'] in seen
                or row['job_id'] not in value['job_ids']
                or not isinstance(row['excerpt_id'],str) or not re.fullmatch(r'[a-f0-9]{64}:-?\d{1,10}',row['excerpt_id'])):
            raise WorkbenchError('invalid_assistant_context')
        seen.add(row['reference'])
    return value


def validate_sources(value):
    if not isinstance(value,list) or len(value)>24:raise WorkbenchError('invalid_conversation')
    seen=set()
    for row in value:
        if (not isinstance(row,dict) or set(row)!={'reference','job_id','excerpt_id','sha256','text','anchor'}
                or type(row['reference']) is not int or not 1<=row['reference']<=144 or row['reference'] in seen
                or not isinstance(row['job_id'],str) or not re.fullmatch(JOB_ID,row['job_id'])
                or not isinstance(row['sha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',row['sha256'])
                or not isinstance(row['excerpt_id'],str) or not re.fullmatch(re.escape(row['sha256'])+r':-?\d+',row['excerpt_id'])
                or not isinstance(row['text'],str) or not 1<=len(row['text'])<=1600
                or not isinstance(row['anchor'],str) or len(row['anchor'])>256):
            raise WorkbenchError('invalid_conversation')
        seen.add(row['reference'])
    return value
