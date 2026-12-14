"""Project the CLI's non-TTY progress records into the foreground chat stream."""
import re


# The same terminal also contains the complete request, model reasoning and
# tool arguments. Publish only the renderer's fixed stage labels and counters.
_STAGES = {
    '正在理解问题', '已理解问题', 'Understanding the request', 'Request understood',
    '正在深入分析', '已完成深入分析', 'Investigating', 'Investigation complete',
    '正在收集证据', '已完成证据收集', 'Collecting evidence', 'Evidence collected',
    '正在交叉验证证据', '已交叉验证证据', 'Cross-validating evidence', 'Evidence cross-validated',
    '正在归纳探索线索', '已归纳探索结果', 'Consolidating exploration threads', 'Findings consolidated',
    '正在提炼关键发现', '已提炼关键发现', 'Distilling key findings', 'Key findings distilled',
    '正在撰写最终答案', '已撰写最终答案', '已生成最终答案', 'Composing the final answer', 'Final answer composed',
    '正在预检性能数据', '已完成性能预检', 'Pre-checking performance trace', 'Performance trace pre-check complete',
}


def public_progress(raw):
    line = raw.decode('utf-8', 'replace').strip()
    if line[:2] in ('→ ', '✓ ') and line[2:] in _STAGES:
        return line
    if line.startswith('⇢ '):
        tool = re.search(r'\b(trace_query|trace_schema|trace_summary|trace_catalog)\b', line)
        round_no = re.search(r'(?:第\s*|\bRound\s+)(\d{1,4})(?:\s*轮|\b)',line)
        prefix = '第 %s 轮 · ' % round_no[1] if round_no else ''
        return '⇢ ' + prefix + (tool[1] if tool else '调用调查工具')
    if line.startswith('↻ '):
        return '↻ 调查步骤正在重试'
    if line.startswith('✗ '):
        return '✗ 调查步骤执行失败'
    if line.startswith(('› Runtime artifacts ready (','› 运行时附件已就绪（')):
        return 'Trace 已准备，开始分析'
    if line.startswith('› '):
        wait = re.search(r'(?:等待模型响应 已 |still waiting for the model · )([0-9hms]{1,20})\b', line)
        if wait:
            return '等待模型响应 ' + wait[1]


def investigation_progress(raw,*,include_wait=False):
    """Read comparable progress counters from recognised CLI milestones."""
    line=raw.decode('utf-8','replace').strip()
    if line.startswith(('↻ 正在重新请求模型 (','↻ retrying model request (')):
        return (('model retry',int(line.endswith((' · 被临时限流',' · 限流(请求过频)',' · rate limit',' · quota')))),)
    note = re.match(r'^⋯ (探索|Investigate|Explore) · (?:第\s*(\d{1,4})\s*轮|Round\s+(\d{1,4})\b)', line)
    if note:
        return (('exploration round', int(note[2] or note[3])),)
    if line.startswith('⇢ '):
        round_no=re.search(r'第\s*(\d{1,4})\s*轮|\bRound\s+(\d{1,4})\b',line)
        if round_no:
            return ((line[:round_no.start()],int(round_no[1] or round_no[2])),)
    if line.startswith(('progress: stage=','进度：阶段=')):
        stage=re.split(r' (?:status|状态)=',line,maxsplit=1)[0]
        source=re.search(r' (?:path|路径)=(.*?)(?= (?:output|输出|bytes|字节|records|记录|elapsed|耗时)=|$)',line)
        scope=stage+' '+(source[1] if source else '')
        return tuple((scope+' '+name,int(count)) for name,count in
                     re.findall(r' (bytes|字节|records|记录)=(\d+)',line))
    for marker in (' · 已收到模型语义输出，持续生成中',
                   ' · semantic model output received; generation continues'):
        if line.startswith('› ') and marker in line:
            trace=re.split(r'等待模型响应|still waiting for the model',line,maxsplit=1)[0]
            return (('first semantic output '+trace,1),)
    label=public_progress(raw)
    if include_wait and label and label.startswith('等待模型响应 '):
        return (('model wait',1),)
    if label and (label.startswith(('→ ','✓ ')) or label=='Trace 已准备，开始分析'):
        return ((label,1),)


class InquiryLog:
    def __init__(self, path, *, project=public_progress, offset=0):
        self.path = path
        self.project = project
        self.offset = offset
        self.partial = b''
        self.skip_line = False

    def read(self, *, final, max_bytes=None):
        if not self.path.is_file():
            return
        with self.path.open('rb') as source:
            source.seek(self.offset)
            remaining=max_bytes
            while chunk := source.read(65536 if remaining is None else min(65536,remaining)):
                if remaining is not None:
                    remaining-=len(chunk)
                self.offset += len(chunk)
                parts = (self.partial + chunk).split(b'\n')
                self.partial = parts.pop()
                for part in parts:
                    if not self.skip_line and (line := self.project(part)):
                        yield line
                    self.skip_line = False
                if self.skip_line or len(self.partial) > 8192:
                    self.skip_line = True
                    self.partial = b''
            if final and self.partial and not self.skip_line:
                if line := self.project(self.partial):
                    yield line
                self.partial = b''
