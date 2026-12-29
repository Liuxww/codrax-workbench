"""Ground explicit console commands in resource metadata, not model confidence."""
from .identifiers import DATASET_ID
import re


def explicit_filenames(message):
    """Literal metadata handles, including quoted/displayed names with spaces."""
    extensions=r'(?:sys|ftrace|systrace|zip|xlsx)'
    names=re.findall(r'[^\s`“”"，,]+\.'+extensions,message,re.I)
    names+=re.findall(r'[`“"]([^`”"]+\.'+extensions+r')[`”"]',message,re.I)
    names+=re.findall(r'(?:分析|检查|排查|对比|比较)\s+([^`“”"，,。]+?\.'+extensions+r')(?=[\s，,。]|$)',message,re.I)
    names+=re.findall(r'(?:解析)\s*([^\s`“”"，,。]+?\.'+extensions+r')',message,re.I)
    return list(dict.fromkeys(names))


def without_filenames(message,context=None):
    names=explicit_filenames(message) if context is None else {
        name for row in context.get('datasets',[])+context.get('attachments',[])
        for name in row.get('files',[]) if name}
    for filename in sorted(names,key=len,reverse=True):
        message=re.sub(r'(?<![A-Za-z0-9_.@+\-])'+re.escape(filename)+r'(?![A-Za-z0-9_.@+\-])',' ',message)
    return message


def automatic_platform_requested(text):
    if '自动识别应用平台' in text or '自动识别平台' in text:return True
    if '鸿蒙' not in text:return False
    if '卓易通' not in text:
        return (any(word in text.lower() for word in ('安卓','aosp','android')) and
                ('对比' in text or '比较' in text or ('目标' in text and '基线' in text)))
    join = r'(?:应用|帧)?\s*(?:[+＋、/和与及]|以及)\s*'
    return '自动' in text or bool(re.search(rf'鸿蒙(?:原生)?{join}卓易通|卓易通{join}鸿蒙',text))


def requested_application(message,context=None):
    """Extract a literal application selector, without guessing from a dataset."""
    literal=message.strip().strip('`“”"')
    package=bool(re.fullmatch(r'(?:com|org|net|io|cn|tv|edu|gov|app|dev)(?:\.[A-Za-z0-9_]+)+',literal,re.I))
    source_file=bool(re.search(r'\.(?:ftrace|systrace|sys|trace|db|zip|xlsx|html|json|txt)$',literal,re.I))
    if literal.lower() in ('微信','wechat') or package and not source_file:return literal
    # A source filename may contain an app or the word 启动. It locates data,
    # never supplies the user's application selector.
    message=without_filenames(message,context)
    # A shared source handle selects input, just as a filename does; it must
    # not become an application selector when followed by “的丢帧”.
    for offset,label,path,root in reversed(directory_candidates(message,(context or {}).get('roots',[]))):
        end=message.find(path,offset)
        if end>=0:message=message[:offset]+' 数据 '+message[end+len(path):]
    if not re.search(r'启动|丢帧|掉帧|卡顿|性能|CPU|内存|功耗|耗电|I/O|\bIO\b|网络|延迟|指定应用|应用名|应用包名|包名|应用是|应用为|\bjank\b',message,re.I):return None
    performance_patterns=(
        r'(?:区间|范围|窗口)(?:内|中|里)?\s*(?:的)?\s*[`“"]?([^\s`”"，,。]+?)[`”"]?\s*应用',
        r'(?:创建|新建|提交|发起)(?:一个|一项|新的)?\s*[`“"]?([^\s`”"，,。]+?)[`”"]?\s*(?:应用)?的\s*(?:性能|CPU|内存|功耗|耗电|I/O|IO\b|网络|延迟)',
        r'(?:分析|调查|排查|诊断|检查)\s*[`“"]?([^\s`”"，,。]+?)[`”"]?\s*(?:应用)?的\s*(?:性能|CPU|内存|功耗|耗电|I/O|IO\b|网络|延迟)')
    patterns=(
        r'(?:指定应用|应用名|应用包名|包名|应用是|应用为)\s*[:：=为是]?\s*[`“"]?([^\s`”"，,。]+)',
        *performance_patterns,
        r'(?:的|里|中|内)\s*[`“"]?([^\s`”"，,。的]+?)[`”"]?\s*的\s*(?:连续|持续)?(?:启动|丢帧|掉帧|卡顿)',
        r'(?:分析|检查|排查)\s*(?:一下|下)?\s*(?:应用\s*)?(?:的\s*)?[`“"]?([^\s`”"，,。]+?)[`”"]?\s*(?:的)?(?:启动|丢帧|掉帧|卡顿)',
        r'(?:微信|WeChat|[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)(?=\s*的?(?:启动|丢帧|掉帧|卡顿))',
        r'的\s*[`“"]?([^\s`”"，,。]+?)[`”"]?\s*的?(?:启动|丢帧|掉帧|卡顿)',
        r'(?:用户反馈|用户反映)\s*(微信|WeChat)(?=在|中|的|\s)',
        r'^\s*[`“"]?([^\s`”"，,。]+?)[`”"]?\s*的?(?:启动|丢帧|掉帧|卡顿)')
    for pattern in patterns:
        match=re.search(pattern,message,re.I)
        if not match:continue
        name=match.group(1) if match.lastindex else match.group()
        if name.endswith('的'):name=name[:-1]
        if name in ('对比','比较') or automatic_platform_requested(name):continue
        if '卓易通' in name and ('安卓' in name or 'aosp' in name.lower()) and pattern!=patterns[0]:continue
        if name.lower() in ('安卓','android','aosp','东湖','双框架','鸿蒙','harmony','harmonyos','卓易通','guest','ios','linux','windows'):continue
        # A displayed dataset handle identifies the input, never the app.
        name=re.sub(rf'^(?:{DATASET_ID}|[a-f0-9]{{8}})的','',name,flags=re.I)
        if re.fullmatch(rf'(?:(?:请|帮我|请帮我|麻烦)?(?:分析|检查|排查))?(?:{DATASET_ID}|[a-f0-9]{{8}})',name,re.I):continue
        if pattern not in performance_patterns:
            name=re.split(r'的?(?:启动|丢帧|掉帧|卡顿)',name,maxsplit=1)[0]
        if name and len(name)<=128 and name not in ('这份','这个','当前','附件','应用','一下','全部','所有','分析','检查','排查') and not re.search(r'trace|ftrace|数据|附件|用户反馈|用户反映|过程中|[/\\]',name,re.I):return name
    return None


JOB_WORDS = (
    ('cancel',r'取消|停止|停掉|终止|别再跑|不要再跑|\bcancel\b|\bstop\b'),
    ('resume',r'恢复|继续执行|接着跑|\bresume\b'),
    ('rerun',r'重跑|重新分析|重新跑|再跑一次|再分析一次|\brerun\b'),
    ('archive',r'归档'),('load-results',r'加载.*结果|恢复.*归档'),
    ('delete_job',r'删除.*(?:任务|job-)'),('download',r'下载.*报告|导出.*报告'),
    ('reports',r'查看.*报告|打开.*报告|看看.*报告'),
    ('evidence',r'查看.*证据'),('job',r'查看.*任务|看看.*任务|任务.*进度'))


def directory_candidates(message,roots):
    """Tokenize literal paths and server phrasing against registered roots."""
    labels={label for root in roots for label in
            ({root['id'],root.get('label','')} | set(root.get('aliases',[])))-{''}}
    text=re.sub(r'(?:和|与|vs)(?=(?:\\\\|//)?(?:'+ '|'.join(re.escape(label) for label in labels)+r')[/\\])',' ',message) if labels else message
    found={}
    for root in roots:
        for label in labels & ({root['id'],root.get('label','')} | set(root.get('aliases',[]))):
            if text.strip()==label and label in root.get('aliases',[]):
                found[(root['id'],'.')]=(0,label,'.',root['id']);continue
            server=(r'\s*(?:服务器\s*)?(?:上|中)?\s*的\s*' if label.endswith('服务器')
                    else r'\s*服务器\s*(?:上|中)?\s*的\s*')
            pattern=(r'(?<![A-Za-z0-9_.])(?:\\\\|//)?'+re.escape(label)+
                     r'(?:[/\\]|'+server+r')')
            for match in re.finditer(pattern,text):
                before=text[:match.start()]
                if before.split() and before.split()[-1].startswith(('http://','https://')):continue
                quote=before[-1:] if before[-1:] in ('`','“','"') else ''
                tail=text[match.end():]
                if tail[:1] in ('`','“','"'):
                    quote=tail[0];tail=tail[1:]
                if quote:
                    end=tail.find('”' if quote=='“' else quote)
                    if end<0:continue
                    path=tail[:end]
                else:
                    path=re.split(r'[\s`“”"，,。]',tail,maxsplit=1)[0]
                path=re.split(r'(?:中|里|内)(?:的)?(?:丢帧|启动|问题|Trace|trace)|的丢帧|的启动',path,maxsplit=1)[0]
                if path:
                    separators=list(re.finditer(r'[\s`“”"，,。]',before))
                    token_start=separators[-1].end() if separators else 0
                    key=(root['id'],token_start)
                    previous=found.get(key)
                    # A user-supplied physical prefix and its shorter registered
                    # label describe one path. Prefer the most specific prefix.
                    if previous is None or len(label)>len(previous[1]):
                        found[key]=(match.start(),label,path,root['id'])
    return sorted(found.values(),key=lambda item:item[0])


def explicit_request(message):
    """Questions and negated instructions must not become side effects."""
    if re.search(r'为什么|为何|怎么回事|如何|怎么(?:操作|取消|恢复|分析|删除)|是否|是不是|会不会',message):return False
    if '能否' in message and '帮我' not in message:return False
    text=re.sub(r'能不能|可不可以','',message)
    if re.search(r'不要(?!再跑)|别(?!再跑)|不用(?!历史)|不需要|暂不|先不|不能',text):return False
    if re.search(r'(?:无需|无须|不必|不(?:再)?)(?:重跑|重新分析|重新跑|新建|创建|提交|发起)',text):return False
    return True


def new_analysis_requested(message):
    """Affirmative task/input requests take precedence over investigations."""
    if not explicit_request(message):
        return False
    text = without_filenames(message)
    if re.search(r'新建.*(?:分析|任务)|创建.*(?:分析|任务)|提交.*(?:分析|任务)|发起.*分析', text):
        return True
    if re.search(r'重新分析|重跑', text):
        if not re.search(r'任务', text) and re.search(r'这一帧|这帧|该帧|时间窗|这个窗口|该窗口|vsync|doFrame', text, re.I):
            return False
        return True
    if re.search(r'(?:^|请|帮我|先|再)(?:导入|接入|上传)', text):
        return True
    application = requested_application(message)
    if application:
        text = text.replace(application, '应用')
    # An open report must not turn a new, registered analysis command into a
    # saved-frame inquiry. Explicit frame/cause investigation retains its path.
    return bool(re.match(r'\s*(?:请|帮我|请帮我)?(?:分析|解析|检查|排查)', text)
                and re.search(r'启动|丢帧|掉帧|卡顿|帧耗时|帧时长|帧间隔|送显|fence|jank', text, re.I)
                and not re.search(r'报告|根因|结论|原因|这一帧|这帧|该帧|选定帧|时间窗|这个窗口|该窗口|vsync|doFrame|深入|深挖|进一步|取证|核实|MCP|codrax\s+agent', text, re.I))


def requested_analysis_kind(message, context=None):
    """Reuse task-kind selection without taking a filename/app name as intent."""
    text = without_filenames(message, context)
    application = requested_application(message, context)
    if application:
        text = text.replace(application, '应用')
    if '启动' in text:
        return 'startup'
    if re.search(r'丢帧|掉帧|卡顿|\bjank\b', text, re.I):
        return 'trace'
    return None


def attached_trace_comparison_requested(message):
    """Resolve an explicit two-attachment reference before selecting a report."""
    pair=r'(?:(?:这|刚上传的|刚才上传的|本轮上传的)?(?:两|二|2)(?:个|份|段)?\s*(?:Trace|轨迹|附件|文件)|这(?:两|2)(?:个|份|段))'
    prompt=r'(?:(?:请|帮我|麻烦|想请你)\s*)*'
    subject=r'(?:(?:的)?(?:性能问题|性能|启动性能|启动|卡顿|丢帧))?'
    return bool(re.fullmatch(prompt+rf'(?:'
        rf'{pair}\s*{subject}(?:的)?(?:差异|区别|有何不同|有什么不同|有什么区别|有什么差异|哪里不同|哪里不一样)(?:是)?(?:什么|哪些|在哪|有多大)?'
        rf'|(?:对比|比较)\s*(?:(?:一下|下)\s*)?{pair}\s*{subject}(?:的)?(?:差异|区别)?'
        rf'|分析\s*(?:(?:一下|下)\s*)?{pair}\s*{subject}(?:的)?(?:差异|区别)'
        rf')[\s。？?！!]*',message.strip(),re.I))


def personal_trace_intent(message):
    """Unambiguous attachment investigations keep their source and detector constraints."""
    text=message.strip().rstrip('。！？?!')
    radar=r'(?:(?:只|仅|严格)?(?:按|用|使用)|只看|仅看)\s*雷达(?:口径|模式)?'
    if re.fullmatch(rf'(?:请|帮我)?\s*{radar}\s*(?:分析|统计|查|看看|对比|比较)?(?:一下)?',text,re.I):
        return 'radar',None
    pruned,count=re.subn(rf'^(?:请|帮我)?\s*{radar}\s*|[,， ]+{radar}\s*(?:分析|统计)?$', '',text,flags=re.I)
    if attached_trace_comparison_requested(pruned):return ('radar' if count else 'auto'),2
    single=r'(?:这(?:份|个|段)|本轮(?:的)?|刚上传的)\s*(?:Trace|轨迹|附件|文件)'
    clauses=re.split(r'[，,；;]',pruned,maxsplit=1)
    if not count and len(clauses)==2 and attached_trace_comparison_requested(clauses[0]) and (
            personal_wait_request(pruned) or re.fullmatch(r'\s*(?:先)?(?:不|不要|不用|无需|别)\s*(?:深查|追根因|追查(?:唤醒|等待)链)',clauses[1])):
        return 'auto',2
    if not count and personal_wait_request(pruned):
        if re.fullmatch(rf'(?:请|帮我)?\s*(?:继续)?(?:追查|调查|分析|核对|查|看看)?\s*{single}(?:里|中|的)?[^，,；;。]{{0,70}}',pruned,re.I):
            return 'auto',1
    if count and re.fullmatch(single,pruned.strip(),re.I):return 'radar',1
    if re.fullmatch(rf'(?:请|帮我)?\s*(?:分析|调查|排查|看一下|看看)\s*(?:一下)?{single}(?:的性能问题)?'
                    rf'|{single}(?:的)?(?:为什么卡|为什么慢|有什么性能问题|有没有卡顿)',pruned,re.I):
        return ('radar' if count else 'auto'),1
    if (re.match(rf'^(?:请|帮我)?\s*{radar}',text,re.I) or re.match(rf'^{single}\s*{radar}',text,re.I)) and not re.search(
            r'新建|创建|提交|生成(?:标准)?(?:报告|任务)|已有报告|已发布报告',text):
        return 'radar_scope_required',None
    return None


def personal_wait_request(message):
    """Recognize an explicit wait-chain question at the attachment entry."""
    focus=re.split(r'[，,；;]',message,maxsplit=1)[-1]
    if re.search(r'不要|不用|无需|不必|别查|不再|不追|不查|\d\s*(?:毫秒|秒|ms|s)(?![A-Za-z])|时间窗|指定范围|指定应用|已有报告|已发布报告',focus,re.I):
        return None
    if not re.search(r'谁(?:把|将)?(?:它|主线程|线程)?唤醒|哪个线程唤醒|唤醒(?:链|源|线程|对象)|等待链|阻塞链|等待对象|根因',focus):
        return None
    kind='root' if re.search(r'等待链|阻塞链|唤醒链|等待对象|根因',focus) else 'wake'
    side='target' if '目标侧' in focus else 'baseline' if '基线侧' in focus else None
    return kind,side


def analysis_form(message, context):
    """Assemble the existing reviewed form after semantic creation admission."""
    from .assistant import validate_plan
    datasets = named_datasets(message, context)
    attachments = context.get('attachments', [])
    if not datasets and len(attachments) == 1:
        datasets = attachments
    parameters = dict(dataset_ids=[row['id'] for row in datasets]) if datasets else {}
    kind = requested_analysis_kind(message, context)
    if kind:
        parameters['analysis_kind'] = kind
    return validate_plan(dict(action='submit_analysis' if datasets else 'analysis', parameters=parameters), message, context)


def named_datasets(message,context):
    rows=context.get('datasets',[])
    found=[]
    tail_counts={}
    for row in rows:tail_counts[row['id'][-8:]]=tail_counts.get(row['id'][-8:],0)+1
    for row in rows:
        names=[row['id']]+row.get('files',[])+([row['name']] if row.get('name') else [])
        # Accept the 8-hex id tail the console displays for a dataset, but never
        # when two visible datasets would share it: a collision is not permission
        # to select either.
        if tail_counts.get(row['id'][-8:])==1:names.append(row['id'][-8:])
        for version in row.get('versions',[]):
            if (re.search(r'版本|对比|比较|\bvs\b',message) or message.strip()==version['version_id']) and ('产品' not in message or version['product_id'] in message):
                names.append(version['version_id'])
        offsets=[message.find(name) for name in names if name and literal_named(name,message)]
        if offsets:found.append((min(offsets),row))
    attachments=context.get('attachments',[])
    if not found and len(attachments)==1 and re.search(r'这个(?:trace|Trace|文件|附件|数据)|这份(?:trace|Trace|数据|附件)|当前附件|刚才那份',message):
        row=next((row for row in rows if row['id']==attachments[0]['id']),attachments[0]);found=[(0,row)]
    if not found and re.search(r'刚(?:刚|才)?(?:上传|导入)|最新.*数据',message) and rows:
        candidates=[row for row in rows if row.get('status') not in ('deleted','deleting') and
                    ('上传' not in message or row.get('source_type','upload')=='upload')]
        if candidates:found=[(0,candidates[0])]
    return [row for _,row in sorted(found,key=lambda item:item[0])]


def literal_named(name,message):
    """Do not turn tester2, dataset-ab or a longer filename into tester/a."""
    return bool(re.search(r'(?<![A-Za-z0-9_.@+\-])'+re.escape(name)+r'(?![A-Za-z0-9_.@+\-])',message))


def account_named(row,message):
    if literal_named(row['id'],message):return True
    name=row.get('username')
    if not name:return False
    quoted=re.escape(name)
    end=r'(?=[^\w.@+\-]|$|的密码)'
    return bool(re.search(r'(?<![\w.@+\-])'+quoted+end,message) or
                re.search(r'(?:账号|账户|用户|禁用|重置)\s*[`“"]?'+quoted+end,message) or
                re.search(r'(?:把|将)\s*'+quoted+r'\s*(?:禁用|重置)(?:\s|[，。]|$)',message))


def literal_version_comparison(message):
    """Two explicitly separated lists; retain complete provider version labels."""
    from .version_source_contract import MAX_GROUPS_PER_SIDE
    count=len(re.findall(r'对比|比较',message))
    if count<2:return None
    if count!=2:return []
    match=re.fullmatch(r'\s*(?:(?:请|帮我|帮忙|麻烦|给我)\s*)?(?:对比|比较)\s*(.+?)\s*(?:对比|比较)\s*(.+?)\s*(?:的)?数据(?:[，,。].*)?\s*',message)
    if not match:return []
    sources=[]
    for side,part in zip(('target','baseline'),match.groups()):
        labels=[label.strip() for label in re.split(r'[、，,]',part)]
        if not 1<=len(labels)<=MAX_GROUPS_PER_SIDE:return []
        for label in labels:
            full=re.fullmatch(r'([\w\u4e00-\u9fff][\w\u4e00-\u9fff .+\-]*?)\s+\d+(?:\.\d+)+(?:\([A-Za-z0-9_.@+\-]+\)|（[A-Za-z0-9_.@+\-]+）)?',label)
            if not full or len(label)>128:return []
            sources.append(dict(source_kind='version',product_name=full.group(1),version_name=label,side=side))
    identities=[(source['side'],source['product_name'],source['version_name']) for source in sources]
    return sources if len(identities)==len(set(identities)) else []


def analysis_restriction(message, context):
    description = without_filenames(message, context)
    if not explicit_request(description):
        description='，'.join(clause for clause in re.split(r'[，,；;。]',description) if explicit_request(clause))
    if (re.search(r'分析|解析|对比|比较|检查|排查', description, re.I)
            and re.search(r'删除|释放|清理', description)
            and re.search(r'并|然后|同时|接着|以及|且|\band\b|\bthen\b', description, re.I)):
        return dict(action='chat',reply='请分开发送分析与删除／释放请求，并分别明确目标。本次没有执行任何操作。')
    if re.search(r'(?:只分析|仅分析|只跑|仅跑|只检查|仅检查|分析原子|指定)\s*(?:原子)?操作\s*[:：]?\s*\S',description):
        return dict(action='chat',reply='当前自然语言入口不支持按操作名称限定分析。本次未提交任务；请使用已包含所需范围的时间窗或选择完整测试用例。')
    if re.search(r'(?:分析|创建任务).*(?:然后|同时|接着|并且|并)(?:再)?(?:列出|列举|解释报告|解读报告)', description):
        return dict(action='chat',reply='本轮包含分析和另一项独立请求，请指定先处理哪项。')


def command_plan(message,context):
    """Return one validated command, or defer dialogue/ambiguous requests."""
    from .assistant import validate_plan
    from .assistant_actions import resolve_job
    if not explicit_request(message):return None
    text=message.lower(); context=context or {}
    description=without_filenames(message,context)
    restriction=analysis_restriction(message,context)
    if restriction:return restriction
    if not context.get('semantic_intent') and re.search(r'(?:改为|改成|修改).*(?:启动分析|丢帧分析|分析配置|草案)',description):
        return dict(action='chat',reply='请通过当前对话的待提交表单修改分析配置。')
    if not context.get('semantic_intent',{}).get('create_analysis') and re.search(r'(?:任务|分析).*进度|进度(?:如何|怎么样|呢)?[？?。]?$',description):
        job=resolve_job('',message,context)
        if job:return validate_plan(dict(action='job',job_id=job),message,context)
        names={name for row in context.get('jobs',[]) for name in row.get('trace_names',[])
               if 0<len(name)<=128 and literal_named(name,message)}
        if len(names)==1:return validate_plan(dict(action='jobs',query=names.pop()),message,context)
        return dict(action='chat',reply='请选中要查询进度的任务，或提供唯一任务编号。')
    if re.search(r'浏览|列出.*目录|打开.*(?:目录|文件夹)',message):
        from .assistant import directory_analysis_draft
        draft=directory_analysis_draft(message,context)
        if draft and draft.get('action')=='import_directory':
            parameters={key:value for key,value in draft['parameters'].items() if key in ('root_id','relative_path')}
            return validate_plan(dict(action='browse_directory',parameters=parameters),message,context)
    if re.search(r'参考历史|历史.*分析|分析.*历史',message):return validate_plan(dict(action='history'),message,context)
    if re.search(r'新建|创建|另开',message) and '对话' in message:
        return validate_plan(dict(action='new_conversation'),message,context)
    if re.search(r'当前对话|这个对话|本次对话',message):
        for action,verb in (('archive_conversation','归档'),('delete_conversation','删除')):
            if verb in message:return validate_plan(dict(action=action),message,context)
        rename=re.search(r'(?:改名为|重命名为)\s*[`“"]?([^`”"，。]+)',message)
        if rename:return validate_plan(dict(action='rename_conversation',parameters=dict(name=rename.group(1).strip())),message,context)
    if re.search(r'对比|比较|\bvs\b',text):
        version_lists=literal_version_comparison(message)
        if version_lists is not None:
            if not version_lists:return dict(action='chat',reply='请分别提供目标和基线的完整版本号，每侧最多两个版本；本次未准备数据或提交分析。')
            return validate_plan(dict(action='source_comparison',parameters=dict(sources=version_lists,
                analysis_kind='startup' if '启动' in message else 'trace')),message,context)
        sources=[]
        for offset,label,path,root in directory_candidates(message,context.get('roots',[])):
            sources.append((offset,dict(source_kind='directory',root_id=root,relative_path=path,side='target')))
        versions=re.finditer(r'版本(?:号)?\s*[:：]?\s*[`“"]?([A-Za-z0-9][A-Za-z0-9_.@+\-]*)|([A-Za-z0-9][A-Za-z0-9_.@+\-]*)\s*版本',message)
        for match in versions:
            sources.append((match.start(),dict(source_kind='version',version_name=match.group(1) or match.group(2),side='target')))
        if not sources:
            for match in re.finditer(r'(?<![A-Za-z0-9_.])\d+(?:[._-]\d+){2,}(?![A-Za-z0-9_.])',message):
                sources.append((match.start(),dict(source_kind='version',version_name=match.group(),side='target')))
        for row in named_datasets(message,context):
            version_ids={version['version_id'] for version in row.get('versions',[])}
            sources=[item for item in sources if item[1].get('version_name') not in version_ids]
            names=[row['id']]+row.get('files',[])+[version['version_id'] for version in row.get('versions',[])]+([row['name']] if row.get('name') else [])
            offset=min((message.find(name) for name in names if name in message),default=0)
            sources.append((offset,dict(source_kind='dataset',dataset_id=row['id'],side='target')))
        if len(sources)==2 and any(item[1]['source_kind']!='dataset' for item in sources):
            sources.sort(key=lambda item:item[0]);values=[item[1] for item in sources]
            values[1]['side']='baseline'
            products=list(re.finditer(r'产品\s*[:：]?\s*[`“"]?([^\s`”"，,]+?)(?:\s|的?版本)',message))
            declared={}
            for index,(offset,value) in enumerate(sources):
                if value['source_kind']=='version':
                    choices=[match for match in products if match.start()<=offset]
                    product=choices[-1] if choices else products[0] if len(products)==1 else None
                    if product:value['product_name']=product.group(1)
                    labels=[value['version_name']]
                elif value['source_kind']=='directory':labels=[value['relative_path']]
                else:
                    row=next(row for row in context['datasets'] if row['id']==value['dataset_id'])
                    labels=[row['id']]+row.get('files',[])+[version['version_id'] for version in row.get('versions',[])]
                for side,words in (('baseline','基线|参考'),('target','目标')):
                    prefix=r'(?:'+words+r')\s*(?:是|为)?\s*(?:来源|版本|目录|文件|数据)?\s*[:：]?\s*$'
                    ordinal='前者|第一份|第一个' if index==0 else '后者|第二份|第二个'
                    if re.search(prefix,message[:offset]) or any(re.search(re.escape(label)+r'\s*(?:作为|做|作|为)\s*(?:'+words+')',message) for label in labels) or re.search(r'(?:'+ordinal+r')\s*(?:作为|做|作|为|是)\s*(?:'+words+')',message):declared[index]=side
            if len(declared)==1:
                index,side=next(iter(declared.items()));declared[1-index]='target' if side=='baseline' else 'baseline'
            if declared:
                for index,side in declared.items():values[index]['side']=side
                if {value['side'] for value in values}!={'target','baseline'}:return dict(action='chat',reply='请分别明确一份目标来源和一份基线来源。')
            return validate_plan(dict(action='source_comparison',parameters=dict(sources=values,
                analysis_kind='startup' if '启动' in message else 'trace')),message,context)
        if sources and len(sources)!=2 and any(item[1]['source_kind']!='dataset' for item in sources):
            return dict(action='chat',reply='请明确目标和基线的两份来源，可以指定目录、版本号或已接入的数据。')
    # Multiple operations need an explicit sequence instead of silently picking one.
    job_actions=[action for action,pattern in JOB_WORDS if re.search(pattern,message,re.I)]
    if 'resume' in job_actions and 'load-results' in job_actions:job_actions.remove('resume')
    if 'archive' in job_actions and 'load-results' in job_actions:job_actions.remove('archive')
    if 'delete_job' in job_actions and 'job' in job_actions:job_actions.remove('job')
    if len(job_actions)>1:return None
    if job_actions:
        action=job_actions[0]
        job=resolve_job('',message,context)
        if job:return validate_plan(dict(action=action,job_id=job),message,context)
        # Preserve list filtering for commands such as 查看失败的任务.
        if action=='job':
            from .assistant import common_plan
            listing = common_plan(message, context)
            return listing if listing.get('action') == 'jobs' else None
        if action=='reports':
            return dict(action='chat', reply='请先选择要打开报告的任务，或提供明确的任务 ID。')
        if action in ('cancel','resume','rerun','archive','load-results','delete_job'):
            return None
    datasets=named_datasets(message,context)
    if new_analysis_requested(message) and re.search(r'新建|创建|提交|发起', description):
        attachments = context.get('attachments', [])
        if not datasets and len(attachments) == 1:
            datasets = attachments
        if not datasets:
            kind = requested_analysis_kind(message, context)
            return validate_plan(dict(action='analysis', parameters=dict(analysis_kind=kind) if kind else {}), message, context)
    urls=re.findall(r'https?://[^\s<>`“”"，。]+',message)
    if urls and re.search(r'下载|接入|导入|分析',message):
        parameters=dict(urls=urls)
        if '分析' in message:parameters['analysis_kind']='startup' if '启动' in message else 'trace'
        return validate_plan(dict(action='import_links',parameters=parameters),message,context)
    for action,verb in (('disable_account','禁用'),('reset_account','重置')):
        if verb in message and re.search(r'账号|账户|密码',message):
            accounts=[row for row in context.get('accounts',[]) if account_named(row,message)]
            if len(accounts)==1:return validate_plan(dict(action=action,parameters=dict(account_id=accounts[0]['id'])),message,context)
            return dict(action='chat',reply='请提供唯一的账号 ID 或完整用户名。')
    for action,pattern in (('delete_dataset',r'删除.*(?:数据|附件|trace|ftrace|sys)'),
                           ('release_version',r'释放.*版本|清理.*版本.*下载'),
                           ('dataset_files',r'下载.*(?:原始|数据|trace|ftrace|sys)|查看.*文件')):
        if re.search(pattern,text):
            if len(datasets)==1:return validate_plan(dict(action=action,parameters=dict(dataset_ids=[datasets[0]['id']])),message,context)
            return dict(action='chat',reply='请指定一份数据的名称或数据 ID；同名数据请使用 ID 区分。')
    if re.search(r'分析|解析|对比|比较|检查.*(?:丢帧|启动)|跑|\banaly[sz]e\b|\bcompare\b|\bvs\b',text) and datasets:
        ids=[row['id'] for row in datasets]
        # A filename collision is not permission to select every matching dataset.
        for name in {name for row in datasets for name in row.get('files',[]) if name in message}:
            if sum(name in row.get('files',[]) for row in datasets)>1 and not all(row['id'] in message for row in datasets):
                return dict(action='chat',reply='文件名对应多份数据，请提供目标数据和基线数据的 ID。')
        parameters=dict(dataset_ids=ids)
        # Never invent the analysis type: an unstated one falls back to the form.
        description=without_filenames(message,context)
        kind = requested_analysis_kind(message, context)
        if kind:parameters['analysis_kind'] = kind
        if '批量' in message:parameters['dataset_roles']={identity:'target' for identity in ids}
        else:
            roles={}
            for row in datasets:
                names=[row['id']]+row.get('files',[])
                for name in names:
                    if name and re.search(r'(?:基线|参考)[：:\s]*'+re.escape(name)+'|'+re.escape(name)+r'\s*(?:作为|做|作|为)\s*(?:基线|参考)',message):roles[row['id']]='baseline'
                    if name and re.search(r'目标[：:\s]*'+re.escape(name)+'|'+re.escape(name)+r'\s*(?:作为|做|作|为)\s*目标',message):roles[row['id']]='target'
            if roles:parameters['dataset_roles']={identity:roles.get(identity,'target') for identity in ids}
        from .assistant import requested_side_platforms
        cross=requested_side_platforms(message)
        if cross:parameters['frame_platform_by_side']=cross
        return validate_plan(dict(action='submit_analysis',parameters=parameters),message,context)
    if len(datasets)==1 and any(message.strip()==version['version_id'] for version in datasets[0].get('versions',[])):
        return validate_plan(dict(action='submit_analysis',parameters=dict(dataset_ids=[datasets[0]['id']])),message,context)
    for action,pattern in (
        ('history',r'历史.*(?:任务|分析|结果)|参考历史'),
        ('window_template',r'下载.*(?:时间窗|excel|模板)'),
        ('model_info',r'(?:什么|哪个|当前).*模型|模型.*名称'),
        ('logout',r'退出登录|登出'),('account',r'我的(?:账号|账户|id)'),
        ('accounts',r'账号管理|账户管理'),('password',r'修改.*密码|改密码'),
        ('resources',r'服务状态|资源限制|队列统计|cpu|内存'),
        ('audit',r'操作记录|审计记录'),('profiles',r'配置列表|可用.*配置'),
        ('roots',r'来源根|登记.*目录'),('datasets',r'数据列表|数据集列表|已上传|已导入'),
        ('more_jobs',r'更多任务|下一页.*任务'),('more_datasets',r'更多数据|下一页.*数据'),
        ('refresh',r'刷新'),('agents',r'agent|槽位|集群|速度'),
        ('upload',r'上传'),('version',r'选择.*版本|版本列表'),
        ('projects',r'项目列表|项目管理'),('create_account',r'创建.*账号|新建.*账户')):
        if re.search(pattern,text):return validate_plan(dict(action=action),message,context)
    project=re.search(r'(?:创建|新建)\s*项目\s*[：:]?\s*[`“"]?([^\s`”"，。]+)',message)
    if project:return validate_plan(dict(action='create_project',parameters=dict(name=project.group(1))),message,context)
    return None


ANALYSIS_KINDS = ('trace', 'startup', 'fence-gap')
ANALYSIS_MODES = ('frame_duration', 'present_fence', 'jank_event_sync', 'frame_interval')
# Only the detectors that compare against a millisecond threshold carry one;
# the Fence detector decides by refresh opportunities and a tolerance ratio.
THRESHOLD_FIELDS = {'frame_duration': 'duration_threshold_ms', 'frame_interval': 'frame_interval_threshold_ms'}


def analysis_options_determined(parameters):
    """Every analysis form option the console would otherwise default must be stated."""
    if not parameters.get('frame_platform') and not parameters.get('frame_platform_by_side'): return False
    kind = parameters.get('analysis_kind')
    if kind not in ANALYSIS_KINDS: return False
    if kind == 'fence-gap': return bool(parameters.get('fence_gap_threshold_ms'))
    if kind == 'startup': return True
    mode = parameters.get('mode')
    if mode not in ANALYSIS_MODES: return False
    field = THRESHOLD_FIELDS.get(mode)
    return not field or bool(parameters.get(field))


def analysis_is_determined(parameters):
    """Automatic submission needs chosen data and every analysis option settled."""
    return bool(parameters.get('dataset_ids')) and analysis_options_determined(parameters)


def execution_mode(value,message,context):
    """Server-owned authorization decision, never accepted from model output."""
    action=value.get('action'); parameters=value.get('parameters') or {}
    if not explicit_request(message):return 'review'
    if action in ('job','reports','download','evidence','datasets','dataset_files','profiles','roots',
                  'resources','audit','accounts','account','agents','refresh','more_jobs','more_datasets',
                  'window_template','history','projects','model_info','browse_directory'):return 'auto'
    if action=='submit_analysis' and parameters.get('dataset_ids') and (re.search(r'分析|解析|对比|比较|跑|检查|\banaly[sz]e\b|\bcompare\b|\bvs\b',message,re.I) or any(message.strip()==version['version_id'] for row in (context or {}).get('datasets',[]) for version in row.get('versions',[]))):
        if re.search(r'对比|比较|compare',message,re.I) and len(parameters['dataset_ids'])>2 and 'baseline' not in parameters.get('dataset_roles',{}).values():return 'review'
        if not analysis_is_determined(parameters):return 'review'
        return 'auto'
    if action=='import_directory' and parameters.get('root_id') and parameters.get('relative_path'):
        # Preparing inputs stays automatic; the analysis it starts is gated.
        if parameters.get('analysis_kind') and not analysis_options_determined(parameters):return 'review'
        return 'auto'
    if action=='import_version' and parameters.get('version_name'):
        if parameters.get('analysis_kind') and not analysis_options_determined(parameters):return 'review'
        return 'auto'
    if action=='source_comparison' and len(parameters.get('sources',[]))==2:
        if not analysis_options_determined(parameters):return 'review'
        return 'auto'
    if action in ('new_conversation','archive_conversation','delete_conversation','rename_conversation'):return 'auto'
    if action=='import_links' and parameters.get('urls'):
        # A link import that also starts an analysis is gated like a submission.
        if parameters.get('analysis_kind') and not analysis_options_determined(parameters):return 'review'
        return 'auto'
    if action in ('cancel','resume','rerun','archive','load-results','delete_job') and value.get('job_id'):
        if any(name==action and re.search(pattern,message,re.I) for name,pattern in JOB_WORDS):return 'auto'
    if action in ('delete_dataset','release_version') and len(parameters.get('dataset_ids',[]))==1:return 'auto'
    if action in ('disable_account','reset_account','logout','create_project'):
        verbs={'disable_account':'禁用','reset_account':'重置','logout':'退出登录|登出','create_project':'创建|新建'}
        if re.search(verbs[action],message):return 'auto'
    return 'review'
