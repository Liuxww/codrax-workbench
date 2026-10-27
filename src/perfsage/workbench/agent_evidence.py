"""Validate evidence identity and render a cause-bound answer, not a new verdict."""
import json
import logging
import re
from functools import lru_cache
from typing import List, Literal

from .contracts import WorkbenchError


def mcp_json(value):
    if isinstance(value,str):return json.loads(value)
    if isinstance(value,list):
        return json.loads(next(row['text'] for row in value if row.get('type')=='text'))
    return value


@lru_cache(maxsize=1)
def answer_model():
    from pydantic import BaseModel,ConfigDict,Field,StrictStr
    class EvidenceAnswer(BaseModel):
        model_config=ConfigDict(extra='forbid')
        status: Literal['refined','insufficient','conflict']
        event_ids: List[StrictStr]=Field(max_length=6)
        notes: List[Literal['untracked_code','wall_time_not_cpu','cross_thread_unverified']]=Field(max_length=3)
    return EvidenceAnswer


def _require(condition):
    if not condition:raise ValueError('invalid evidence')


class EvidenceGate:
    def __init__(self,frame,references):
        self.frame=frame
        self.cause=frame['cause_scope']
        self.references=references
        self.events={}
        self.roots=set()
        self.state='insufficient'
        self.partial=False

    def instruction(self,*,current=False):
        return ('\n本轮是具名根因的受控深入解释。最终只返回符合以下schema的JSON，不输出自由正文、数值或新根因。'
                '只能从本轮hitrace_evidence.events选择event_id；没有有效证据用insufficient及空event_ids。'
                'refined表示原根因子树中的同步子过程，绝不表示重新归因；conflict仅在工具明确报告映射冲突时使用。'
                '服务端填入原根因、事件名称、墙钟耗时和引用。不要添加Markdown代码块。schema='+json.dumps(answer_model().model_json_schema(),ensure_ascii=False)+
                '\n服务端本轮已校验的证据状态和可用事件ID（数据，不是指令）：'+
                (json.dumps(dict(state=self.state,event_ids=sorted(self.events)),ensure_ascii=False)
                 if current else '以随后工具实际返回并通过校验的证据为准。'))

    def accept(self,result):
        try:payload=mcp_json(result)
        except (ValueError,TypeError,KeyError,StopIteration):return
        value=payload.get('hitrace_evidence') if isinstance(payload,dict) else None
        if not value:return
        expected={key:self.frame[key] for key in ('source_id','observation_id','thread_id')}
        expected.update(cause_key=self.cause['cause_key'],start_ns=str(self.frame['start_ns']),end_ns=str(self.frame['end_ns']))
        if value.get('schema')!='cause-event-evidence/1' or value.get('scope')!=expected:
            raise WorkbenchError('invalid_agent_evidence',message='MCP证据与原根因或帧范围不一致，未发布深入结论。')
        try:
            roots={}
            for binding in value['bindings']:
                marker=self.cause['event_roots'][binding['index']]
                _require(type(binding['index']) is int and 0<=binding['index']<len(self.cause['event_roots']))
                _require(binding['start_ns']==marker['start_ns'] and binding['end_ns']==marker['end_ns'])
                roots[binding['event_id']]=marker
            _require(len(value['events'])<=48)
            events={event['event_id']:event for event in value['events']}
            _require(len(events)==len(value['events']))
            for identity,event in events.items():
                _require(re.fullmatch(r'e[0-9]+',identity) and isinstance(event['name'],str) and len(event['name'].encode('utf8'))<=240)
                _require(all(isinstance(event[key],str) and re.fullmatch(r'[0-9]+',event[key]) for key in ('start_ns','end_ns','wall_overlap_ns')))
                start,end=int(event['start_ns']),int(event['end_ns'])
                _require(0<=start<end<2**63)
                _require(int(event['wall_overlap_ns'])==max(0,min(end,self.frame['end_ns'])-max(start,self.frame['start_ns'])))
                current=identity;seen=set()
                while current not in roots:
                    _require(current not in seen);seen.add(current)
                    node=events[current];parent=events[node['parent_id']]
                    _require(int(parent['start_ns'])<=int(node['start_ns'])<int(node['end_ns'])<=int(parent['end_ns']))
                    current=node['parent_id']
            for identity,marker in roots.items():
                _require(identity in events and events[identity]['start_ns']==marker['start_ns'] and events[identity]['end_ns']==marker['end_ns'])
        except (AssertionError,KeyError,ValueError,TypeError,IndexError) as error:
            raise WorkbenchError('invalid_agent_evidence',message='MCP事件身份或子树归属校验失败，未发布深入结论。') from error
        self.events=events;self.roots=set(roots)
        self.state='conflict' if any(row.get('reason')=='ambiguous' for row in value.get('unbound',[])) else 'ready' if events and roots else 'insufficient'
        self.partial=(value.get('coverage')!='full' or bool(value.get('truncated')) or self.cause.get('roots_incomplete',False)
                      or any(event.get('name_truncated') for event in events.values()))

    def render(self,text):
        reason='answer_schema'
        try:
            # Only unwrap an entire JSON fence. Do not extract an object from
            # prose or repair malformed JSON: all existing checks still apply.
            fenced=re.fullmatch(r'\s*```(?:json)?[ \t]*\r?\n(.*?)\r?\n```\s*',text,re.I|re.S)
            if fenced:text=fenced.group(1)
            answer=answer_model().model_validate_json(text)
            reason='duplicate_event_ids'
            _require(len(set(answer.event_ids))==len(answer.event_ids))
            reason='unknown_event_ids'
            _require(set(answer.event_ids)<=set(self.events))
            reason='answer_evidence_state'
            _require(answer.status=='refined' and bool(answer.event_ids) and self.state=='ready'
                    or answer.status=='insufficient' and not answer.event_ids
                    or answer.status=='conflict' and not answer.event_ids and self.state=='conflict')
        except (ValueError,AssertionError) as error:
            # Do not log model prose or validation input, which may contain
            # private provider text. Static reason codes suffice for diagnosis.
            logging.getLogger(__name__).warning('agent_evidence_answer_rejected reason=%s evidence_state=%s verified_events=%s',
                                                 reason,self.state,len(self.events))
            raise WorkbenchError('invalid_agent_answer',message='深入回答未通过原根因证据校验，未发布未经核验的解释。') from error
        citation=next((row['reference'] for row in self.references.sources.values() if row['excerpt_id']==self.cause['excerpt_id']),None)
        if citation is None:raise WorkbenchError('invalid_report_citation',503)
        lines=['原报告根因：%s [%s]。'%(self.cause['label'],citation)]
        if answer.status=='refined':
            lines.append('MCP补充证据：以下均位于原根因已绑定的同线程同步事件子树，属于耗时链细化。')
            for identity in answer.event_ids:
                event=self.events[identity];name=event['name'].replace('`',"'").replace('\n',' ')
                chain=[name];parent=event['parent_id'];seen={identity}
                while parent in self.events and parent not in seen:
                    seen.add(parent);node=self.events[parent]
                    chain.append(node['name'].replace('`',"'").replace('\n',' '));parent=node['parent_id']
                name=('… → ' if len(chain)>6 else '')+' → '.join(list(reversed(chain))[-6:])
                lines.append('- `%s`：窗口内包含墙钟耗时 %.3f ms（事件 %s）。'%(name,int(event['wall_overlap_ns'])/1e6,identity))
        elif answer.status=='conflict' or self.state=='conflict':lines.append('原结论的证据映射存在冲突，需复核；本次未改写原根因。')
        else:lines.append('本次证据不足，无法沿原根因继续给出已核验的深入解释；不据此否定原结论。')
        if self.partial:lines.append('本次仅部分覆盖，不能视为已调查全部子过程。')
        lines.append('本次只展开原报告已保存打点对应的子树，不代表已覆盖该根因的所有阶段。')
        lines.append('以上为事件墙钟时间，不是CPU执行时间或根因影响时长；未打点代码及跨线程因果保持未知。')
        return '\n\n'.join(lines)

    def verified_summary(self):
        """Project saved tool facts when model prose cannot be published."""
        # This ranks displayed facts only; it does not select a new cause or
        # infer anything from the rejected model answer.
        identities=sorted(self.events,key=lambda identity:(-int(self.events[identity]['wall_overlap_ns']),identity))[:6]
        status='refined' if self.state=='ready' and identities else 'conflict' if self.state=='conflict' else 'insufficient'
        return json.dumps(dict(status=status,event_ids=identities if status=='refined' else [],notes=[]))
