"""Omit the agent transcript request while preserving the answer verbatim."""
from html import escape
from html.parser import HTMLParser
import re


class _Transcript(HTMLParser):
    def __init__(self,text):
        super().__init__(convert_charrefs=True)
        self.text=text
        self.lines=[0]
        for line in text.splitlines(keepends=True):self.lines.append(self.lines[-1]+len(line))
        self.headings=[];self.heading=None;self.frames=[]

    def position(self):
        line,column=self.getpos()
        return self.lines[line-1]+column

    def handle_starttag(self,tag,attrs):
        if tag=='h1':self.heading=[self.position(),None,[]]
        if tag=='iframe':
            raw=self.get_starttag_text()
            for key,value in attrs:
                if key=='srcdoc' and value is not None:
                    self.frames.append((self.position(),raw,value))

    def handle_data(self,data):
        if self.heading is not None:self.heading[2].append(data)

    def handle_endtag(self,tag):
        if tag=='h1' and self.heading is not None:
            self.heading[1]=self.position()+len('</h1>')
            self.headings.append(self.heading);self.heading=None


def without_request_html(text):
    parsed=_Transcript(text);parsed.feed(text);parsed.close()
    changes=[]
    # Only the transcript's leading H1 pair denotes input versus answer.
    # Headings describing problems inside the answer are left untouched.
    if len(parsed.headings)>=2:
        first,second=parsed.headings[:2]
        if ''.join(first[2]).strip()=='问题' and ''.join(second[2]).strip()=='回答':
            changes.append((first[0],second[0],''))
    for offset,raw,body in parsed.frames:
        cleaned=without_request_html(body)
        if cleaned!=body:
            replacement=re.sub(r'''(\bsrcdoc\s*=\s*)(["'])(.*?)\2''',
                lambda match:match[1]+'"'+escape(cleaned,quote=True)+'"',raw,count=1,flags=re.I|re.S)
            changes.append((offset,offset+len(raw),replacement))
    for start,end,replacement in sorted(changes,reverse=True):text=text[:start]+replacement+text[end:]
    return text


def without_request_markdown(text):
    return re.sub(r'^# 问题\s*\r?\n.*?(?=^# 回答\s*\r?$)','',text,count=1,flags=re.M|re.S)
