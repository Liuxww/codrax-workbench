"""Bounded, read-only retrieval from the registered published report."""
import hashlib
import heapq
import json
import re
from decimal import Decimal, ROUND_HALF_UP
from html.parser import HTMLParser
from itertools import zip_longest
from .contracts import WorkbenchError

PLATFORM_LABELS={'harmony':'鸿蒙','guest':'卓易通','aosp':'安卓','unassigned':'安卓 · 未对应'}


def report_explanation_requested(message):
    """Explain saved conclusions/decision evidence without reopening Trace."""
    from .assistant_intents import without_filenames
    text = without_filenames(message)
    # Quoted report prose names a topic, not an instruction to execute it.
    intent = re.sub(r'`[^`\n]+`|“[^”\n]+”|‘[^’\n]+’|"[^"\n]+"|「[^」\n]+」|『[^』\n]+』', ' ', text)
    directive = re.search(
        r'(?:^|[，,。；;])\s*(?:请|帮我|请帮我)?(?:调用|使用|用|交给|让|通过)\s*(?:codrax\s+agent|MCP)|'
        r'(?:^|[，,。；;])\s*(?:请|帮我|请帮我)?(?:深入调查|进一步调查|读取原始\s*Trace|解析原始\s*Trace|重新取证|核实|验证)', intent, re.I)
    if directive:
        return False
    if (re.match(r'\s*(?:请|帮我|请帮我)?(?:为什么|为何|报告|这份报告|解释报告|说明报告|这条结论|这个根因)', intent)
            and re.search(r'(?:是什么意思|什么意思|含义|定义|如何理解|怎么理解|怎么解释)[？?。！!\s]*$|(?:为什么|为何).{0,12}报告.{0,20}(?:建议|写|提到|标注)', intent)):
        return True
    if re.search(r'codrax\s+agent|MCP|原始\s*Trace|深入(?:分析|调查|取证)|深度分析|深挖|进一步(?:分析|调查|取证)|重新分析|核实|验证|取证', intent, re.I):
        return False
    return bool(re.search(
        r'报告(?:中|里|内|的|结果|结论)|(?:根据|依据|基于|这份|当前|已有|现有|已发布|原|该)(?:的)?报告|'
        r'(?:解释|说明|追问|解读|为什么|为何).{0,12}报告|'
        r'报告.{0,12}(?:为什么|为何|如何|怎么|判定|判断|依据|来源|根因|结论|结果|含义)|'
        r'(?:判定|判断|归因).{0,8}(?:依据|方式|标准|条件|来源)|'
        r'(?:为什么|为何|如何|怎么).{0,6}(?:判定|判断)|'
        r'(?:根因|结论).{0,12}(?:依据|来源|来自|得出|为什么|为何)', text))


def is_report_question(message,history=(),selected_job_id=None):
    if not isinstance(message,str):return False
    from .performance_knowledge import is_mechanism_question
    if is_mechanism_question(message,history):
        # An open task's concrete function/state question remains a report
        # follow-up. Explicit platform/theory questions may leave that context.
        report_reference=re.search(r'报告|结果|这(?:个|一?帧|次|份)|该|上述|当前任务',message)
        general=re.search(r'什么是|机制|原理|区别|一般|通常',message,re.I) and not report_reference
        previous=next((row.get('content','') for row in reversed(history) if row.get('role')=='user'),'')
        general_history=is_mechanism_question(previous) and bool(re.search(r'aosp|android|安卓|鸿蒙|openharmony|机制|原理|区别|什么是|关系|如何判断|如何验证',previous,re.I))
        if not selected_job_id or general or general_history and not report_reference:return False
        return True
    if any(word in message for word in ('取消','停止','恢复','重跑','重新分析','归档','加载结果','下载','打开','查看报告','提交','新建')):return False
    if report_explanation_requested(message):return True
    if selected_job_id and re.search(r'详细|展开|再解释|怎么改|怎么处理|有什么建议|其他建议|下一步|如何解决|怎么解决|怎么办|是什么意思|什么意思|有什么含义',message):return True
    return any(word in message for word in ('为什么','原因','结论','证据','影响','报告内容','分析结果','多少','哪个问题','哪些问题','核心问题','主要问题','性能问题','问题是什么','如何优化','怎么优化','这个问题','解释','依据','总结报告','总结这','优化建议'))


def report_followup_query(message,history=()):
    """Keep the last user topic for excerpt ranking; never retain report payloads."""
    from .assistant_intents import requested_application
    if (not re.search(r'这个|该|上述|刚才|这类|它|详细|展开|再解释|下一步|进一步(?:取证|分析)|深入取证|继续(?:取证|分析)',message)
            or requested_application(message)
            or re.search(r'job-[a-f0-9]+|(?<![a-f0-9])[a-f0-9]{8}(?![a-f0-9])',message)):
        return message
    previous=next((row.get('content','') for row in reversed(history)
                   if row.get('role')=='user'),'')
    return previous[-1024:]+'\n'+message if previous else message


def is_summary_question(question):
    return any(word in question for word in ('核心','主要','总结','概览','总览','性能问题'))


def _overview_stream(emit):
    import ijson
    from ijson.common import ObjectBuilder

    fields = {'application_checks', 'version_comparison', 'core_issues', 'issue_list',
              'root_cause_distribution', 'application_distribution'}

    @ijson.coroutine
    def collect():
        overview = {}
        field = ''
        builder = None
        remaining = 0
        while True:
            path, event, value = yield
            if path == 'overview' and event == 'end_map':
                emit(overview)
            if event == 'map_key' and path == 'overview':
                field, builder = ('overview.' + value, ObjectBuilder()) if value in fields else ('', None)
                remaining = 4 * 1024 * 1024
                continue
            if builder is None or not (path == field or path.startswith(field + '.')):
                continue
            remaining -= 64 + (len(value) if isinstance(value, str) else 0)
            if remaining < 0:
                builder = None
                continue
            builder.event(event, float(value) if event == 'number' and type(value) is not int else value)
            if path == field and event not in ('start_map', 'start_array', 'map_key'):
                overview[field.removeprefix('overview.')] = builder.value
                builder = None

    return ijson.parse_coro(collect())


def overview_excerpts(script, *, explain_ratios=False):
    """Read the renderer's JSON overview without executing JavaScript or loading frame graphs."""
    prefix=re.match(r'\s*const\s+REPORT_DATA\s*=\s*\{',script)
    if not prefix:return []
    depth=1;index=prefix.end();decoder=json.JSONDecoder();overview=None
    while index<len(script) and depth:
        char=script[index]
        if char=='"':
            if depth==1:
                try:key,end=decoder.raw_decode(script,index)
                except ValueError:return []
                index=end
                if key=='overview':
                    colon=re.match(r'\s*:\s*',script[index:])
                    if colon:
                        try:overview,_=decoder.raw_decode(script,index+colon.end())
                        except ValueError:return []
                        break
                continue
            # Skip string contents, including escaped quotes, without decoding large values.
            index+=1
            while index<len(script):
                if script[index]=='\\':index+=2;continue
                if script[index]=='"':break
                index+=1
        elif char in '{[':depth+=1
        elif char in '}]':depth-=1
        index+=1
    if not isinstance(overview,dict):return []
    return _format_overview(overview, explain_ratios=explain_ratios)


def _format_overview(overview, *, explain_ratios=False):
    texts=[];comparison=overview.get('version_comparison') or {}
    for check in overview.get('application_checks',[]):
        if isinstance(check,dict) and isinstance(check.get('message'),str):
            texts.append('指定应用检查结果：'+check['message'][:1200])
    if isinstance(comparison,dict) and isinstance(comparison.get('target_frame_count'),(int,float)):
        texts.append('概览：当前数据丢帧总数 %s。'%comparison['target_frame_count'])
        if comparison.get('frame_count_delta') is not None:
            texts.append('概览版本对比：基线丢帧 %s，目标丢帧 %s，差值 %s。'%(
                comparison.get('baseline_frame_count'),comparison.get('target_frame_count'),comparison['frame_count_delta']))
    # These are the exact published overview rows, not recomputed from selected frames.
    for field,label,keys in (
        ('core_issues','概览核心问题',('root_cause','title','name','main_app_name','affected_frames','total_frame_ratio','evidence_summary')),
        ('issue_list','概览问题与证据',('root_cause','app_name','affected_frames','total_frame_ratio','evidence_summary')),
        ('root_cause_distribution','概览根因分布',('root_cause','affected_frames','total_frame_ratio')),
        ('application_distribution','概览应用分布',('app_name','target_count','baseline_count'))):
        rows=overview.get(field,[])
        if not isinstance(rows,list):continue
        if field in ('root_cause_distribution','application_distribution'):
            rows=sorted((row for row in rows if isinstance(row,dict)),key=lambda row:row.get('affected_frames',row.get('target_count',0)) if isinstance(row.get('affected_frames',row.get('target_count',0)),(int,float)) else 0,reverse=True)
        for row in rows[:6 if field in ('core_issues','issue_list') else 4]:
            if not isinstance(row,dict):continue
            values={key:row[key] for key in keys if key in row and isinstance(row[key],(str,int,float))}
            if comparison.get('frame_count_delta') is None:values.pop('baseline_count',None)
            labels={'root_cause':'根因','title':'结论','name':'名称','main_app_name':'主要应用','app_name':'应用',
                    'affected_frames':'影响帧数','total_frame_ratio':'占比（%）','evidence_summary':'证据',
                    'target_count':'当前数据丢帧数','baseline_count':'基线丢帧数'}
            if values:
                text=label+'：'+'；'.join(labels[key]+'：'+str(value) for key,value in values.items())
                if field=='core_issues':
                    locations=row.get('main_atom_operations')
                    if isinstance(locations,list) and locations:
                        names={'app_name':'应用','test_scene_name':'用例','atom_scene_operation':'操作','affected_frames':'影响帧数'}
                        text+='；已保存位置分布（逐项原值，不重新统计；摘录不保证完整）：'+ ' / '.join(
                            '，'.join(names[key]+'='+str(item[key]) for key in names
                                     if key in item and isinstance(item[key],(str,int,float)))
                            for item in locations if isinstance(item,dict))
                        text+='；【摘录说明，非报告原文：主要应用标签不能代表全部归属；所列保存值不含位置百分比，换算比例仅作本轮解释】'
                        if explain_ratios:
                            for item in locations:
                                count=item.get('affected_frames') if isinstance(item,dict) else None
                                if type(count) is not int or count<0:continue
                                for name,denominator in (('本根因',row.get('affected_frames')),('全任务',comparison.get('target_frame_count'))):
                                    if type(denominator) is not int or denominator<=0:continue
                                    value=(Decimal(count)*100/Decimal(denominator)).quantize(Decimal('0.1'),rounding=ROUND_HALF_UP)
                                    text+='；【本轮算术换算，非原报告统计：位置应用=%s，%s帧 ÷ %s帧(%s)≈%s%%】'%(item.get('app_name','未知'),count,denominator,name,value)
                    else:text+='；完整应用归属未提供，不能将全组影响帧数归给主要应用'
                texts.append(text[:1200])
    return [re.sub(r'https?://\S+|[A-Za-z]:[\\/]\S+|(?:/[^\s/]+){2,}','[路径省略]',text) for text in texts[:24]]


class ReportExcerpts(HTMLParser):
    BLOCKS={'p','li','tr','h1','h2','h3','h4','summary','figcaption','dt','dd'}
    SKIP={'script','style','svg','noscript'}

    def __init__(self,question,collector=None):
        super().__init__(convert_charrefs=True)
        self.collector=collector;self.heading_anchor='';self.block_anchor=''
        self.skip=0;self.block=None;self.parts=[];self.length=0;self.heading='';self.serial=0;self.candidates=[];self.metric_depth=0
        self.script_prefix=None;self.overview_parser=None;self.platform=None;self.platform_payload=False
        self.overview=[];self.platform_overviews=[];self.summary=is_summary_question(question)
        self.terms=set(re.findall(r'[a-zA-Z0-9_#]{2,}',question.lower()))
        for word in re.findall(r'[\u4e00-\u9fff]+',question):
            self.terms.update(word[i:i+2] for i in range(len(word)-1) if word[i:i+2] not in {'为什么','为什','什么','这个','报告','分析','结果','问题','原因'})

    def feed(self,data):
        super().feed(data)
        # HTMLParser retains an entire unfinished raw-text element. Deliver
        # completed data to the same callback now, retaining only a possible
        # split closing tag. The stdlib still owns tokenization and tag parsing.
        if self.cdata_elem in ('script','style') and self.rawdata:
            prefixes='|'.join(re.escape(self.cdata_elem[:i]) for i in range(len(self.cdata_elem)+1))
            pending=re.search(r'<(?:/\s*(?:'+prefixes+r')\s*)?$',self.rawdata,re.I)
            cut=0 if self.interesting.match(self.rawdata) else pending.start() if pending else len(self.rawdata)
            if len(self.rawdata)-cut>4096:
                raise WorkbenchError('report_format_unsupported',422,message='报告脚本结束标签超过4096字符，无法安全建立索引。')
            if cut:
                self.handle_data(self.rawdata[:cut])
                self.updatepos(0,cut)
                self.rawdata=self.rawdata[cut:]

    def handle_starttag(self,tag,attrs):
        anchor=dict(attrs).get('id','')
        if tag in ('h1','h2','h3','h4'):self.heading_anchor=anchor
        if tag=='template' and 'data-platform-report' in dict(attrs):
            self.platform=dict(attrs)['data-platform-report']
        if tag=='script':
            self.platform_payload='data-platform-payload' in dict(attrs)
            self.script_prefix='const REPORT_DATA =' if self.platform_payload else ''
        if tag in self.SKIP:self.skip+=1
        if self.skip:return
        if self.metric_depth:
            if tag=='article':self.metric_depth+=1
            self.handle_data(' ');return
        if tag=='article' and 'metric-card' in dict(attrs).get('class','').split():
            self.flush();self.block='article';self.block_anchor=anchor or self.heading_anchor;self.metric_depth=1;return
        if tag in self.BLOCKS:
            self.flush();self.block=tag;self.block_anchor=anchor or self.heading_anchor
        elif tag in ('br','td','th'):self.handle_data(' ')

    def handle_endtag(self,tag):
        if tag=='script':
            self.script_prefix=None;self.overview_parser=None
            if self.platform_payload:self.platform=None
        if tag in self.SKIP:self.skip=max(0,self.skip-1);return
        if not self.skip and self.metric_depth:
            if tag=='article':
                self.metric_depth-=1
                if not self.metric_depth:self.flush()
            return
        if not self.skip and tag==self.block:self.flush()

    def handle_data(self,data):
        if self.script_prefix is not None:
            data=self.script_prefix+data
            self.script_prefix=None
            prefix=re.match(r'\s*const\s+REPORT_DATA\s*=\s*(?=\{)',data)
            if prefix:
                self.overview_parser=_overview_stream(self._add_overview)
                data=data[prefix.end():]
            elif len(data)<64 and ('const REPORT_DATA ='.startswith(data.lstrip()) or
                                    re.fullmatch(r'\s*const\s+REPORT_DATA\s*=\s*',data)):
                self.script_prefix=data
        if self.overview_parser is not None:
            import ijson
            try:self.overview_parser.send(data.encode('utf-8'))
            except ijson.JSONError:self.overview_parser=None
        if not self.skip and self.block and self.length<1200:
            fragment=data[:1200-self.length];self.parts.append(fragment);self.length+=len(fragment)

    def flush(self):
        text=' '.join(''.join(self.parts).split());tag=self.block
        self.parts=[];self.length=0;self.block=None
        if not text:return
        # File navigation and internal paths are not evidence for a diagnosis.
        text=re.sub(r'https?://\S+|[A-Za-z]:[\\/]\S+|(?:/[^\s/]+){2,}','[路径省略]',text)
        if tag in ('h1','h2','h3','h4'):self.heading=text[:160]
        content=(self.heading+' · '+text) if self.heading and text!=self.heading else text
        self.serial+=1
        if self.collector and tag not in ('h1','h2','h3','h4'):self.collector(self.serial,content,self.block_anchor)
        score=sum(1 for term in self.terms if term in content.lower())
        item=(score,-self.serial,content)
        if len(self.candidates)<24:heapq.heappush(self.candidates,item)
        elif item>self.candidates[0]:heapq.heapreplace(self.candidates,item)

    def _add_overview(self, overview):
        rows=_format_overview(overview)
        platform=PLATFORM_LABELS.get(self.platform)
        if platform:
            self.platform_overviews.append([row+'；报告平台：'+platform for row in rows])
            self.overview=[row for group in zip_longest(*self.platform_overviews) for row in group if row is not None]
        else:
            self.overview=rows
        self.overview_parser=None

    def excerpts(self):
        self.close()
        self.flush()
        ranked=[item[2] for item in sorted(self.candidates,reverse=True)]
        texts=(self.overview+ranked) if self.summary else (ranked[:12]+self.overview+ranked[12:])
        return [{'reference':index,'text':text} for index,text in enumerate(texts[:24],1)]


def report_context(store,job,question,*,max_read_bytes=None,collector=None,artifact_row=None,check=lambda:None,resolve_path=None):
    row=artifact_row
    if row is None:
        with store.db() as db:
            row=db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='report.html'",(job['id'],)).fetchone()
    if not row:return dict(status='pending' if job['status'] not in ('completed','partial','failed','cancelled') else 'unavailable',job_id=job['id'],excerpts=[])
    if row['state']!='published':return dict(status='archived',job_id=job['id'],excerpts=[])
    if resolve_path is None:
        from .artifacts import artifact_path_resolver
        resolve_path=artifact_path_resolver(store,job['project_id'])
    path=resolve_path(row['path'])
    parser=ReportExcerpts(question,collector);digest=hashlib.sha256();scanned=0;limit=64*1024*1024;read_bytes=0
    import codecs
    decoder=codecs.getincrementaldecoder('utf-8')('replace')
    try:
        with path.open('rb') as stream:
            for chunk in iter(lambda:stream.read(65536),b''):
                check()
                read_bytes+=len(chunk)
                if max_read_bytes is not None and read_bytes>max_read_bytes:
                    raise WorkbenchError('report_budget_exceeded',422,message='报告超过本轮读取预算，请在报告页查看。')
                digest.update(chunk)
                if scanned<limit:parser.feed(decoder.decode(chunk));scanned+=len(chunk)
    except FileNotFoundError:return dict(status='missing',job_id=job['id'],excerpts=[])
    except OSError:raise WorkbenchError('artifact_unavailable',404) from None
    if digest.hexdigest()!=row['sha256']:raise WorkbenchError('artifact_changed',409)
    excerpts=parser.excerpts()
    if collector:
        for index,text in enumerate(parser.overview,1):collector(-index,text,'')
    return dict(status='ready',job_id=job['id'],excerpts=excerpts,
                scope='Question-ranked excerpts from the published report, not exhaustive. No new Trace analysis.',
                truncated=path.stat().st_size>limit)
