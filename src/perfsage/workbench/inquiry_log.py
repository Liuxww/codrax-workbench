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
    if line.startswith('› Runtime artifacts ready ('):
        return 'Trace 已准备，开始分析'
    if line.startswith('› '):
        wait = re.search(r'(?:等待模型响应 已 |still waiting for the model · )([0-9hms]{1,20})\b', line)
        if wait:
            return '等待模型响应 ' + wait[1]


class InquiryLog:
    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.partial = b''
        self.skip_line = False

    def read(self, *, final):
        if not self.path.is_file():
            return
        with self.path.open('rb') as source:
            source.seek(self.offset)
            while chunk := source.read(65536):
                self.offset += len(chunk)
                parts = (self.partial + chunk).split(b'\n')
                self.partial = parts.pop()
                for part in parts:
                    if not self.skip_line and (line := public_progress(part)):
                        yield line
                    self.skip_line = False
                if self.skip_line or len(self.partial) > 8192:
                    self.skip_line = True
                    self.partial = b''
            if final and self.partial and not self.skip_line:
                if line := public_progress(self.partial):
                    yield line
                self.partial = b''
