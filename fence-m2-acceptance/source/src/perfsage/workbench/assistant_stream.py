"""Bounded model text previews; operation plans are never streamed as actions."""
import json
import re
import time


def reply_preview(content, report=False):
    if not report and not re.search(r'"action"\s*:\s*"chat"', content):
        return ''
    match=re.search(r'"reply"\s*:\s*"',content)
    if not match:return ''
    start=match.end();end=start;escaped=False
    while end<len(content):
        char=content[end]
        if char=='"' and not escaped:break
        escaped=char=='\\' and not escaped
        end+=1
    fragment=content[start:end]
    # A network chunk may end in the middle of a JSON escape sequence.
    for trim in range(min(7,len(fragment)+1)):
        try:return json.loads('"'+(fragment[:-trim] if trim else fragment)+'"')[:4096]
        except ValueError:continue
    return ''


def read_model_stream(response, emit, report=False):
    content='';received=0;last='';updated=0;finish=None
    for line in response:
        received+=len(line)
        if received>1024*1024:raise ValueError('model stream too large')
        if not line.startswith(b'data:'):continue
        data=line[5:].strip()
        if data==b'[DONE]':break
        value=json.loads(data)
        if value.get('error'):raise ValueError('model stream error')
        choices=value.get('choices',[])
        if not choices:continue
        choice=choices[0];delta=choice.get('delta',{}).get('content') or ''
        if not isinstance(delta,str):raise ValueError('invalid stream delta')
        content+=delta
        if len(content)>65536:raise ValueError('model response too large')
        preview=reply_preview(content,report)
        now=time.monotonic()
        if preview and preview!=last and now-updated>=0.04:
            emit(dict(type='text',text=preview,provisional=True));last=preview;updated=now
        if choice.get('finish_reason'):finish=choice['finish_reason']
    if finish not in ('stop','length'):raise ValueError('incomplete model stream')
    return dict(message=dict(content=content),finish_reason=finish)
