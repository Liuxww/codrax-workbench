"""Select existing answer sections by offsets, without rewriting their prose."""
from html.parser import HTMLParser
import re


TAIL_HEADINGS = {'跨工件关系边界（系统确定性）', 'Trace 指标快照', '引用', 'Citations', '关键代码', 'Key snippets'}
TAIL_PARAGRAPHS = {'引用：', '引用:', 'Citations:', '关键代码：', '关键代码:', 'Key snippets:'}
TAIL_QUOTES = ('系统补充：', 'Trace 因果投影覆盖边界')
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}


def without_delivery_inventory(text):
    """Omit the input-catalog inventory paragraph from presentation only."""
    catalogs = ('briefing.json', 'execution-pairs.jsonl', 'facts-index.jsonl')
    return re.sub(r'<p\b[^>]*>.*?</p\s*>',
        lambda match: '' if all(name in match[0] for name in catalogs) else match[0],
        text, flags=re.S | re.I)


def display_identifiers(text, labels):
    """Replace known identifier text only; keep markup, links and raw reports intact."""
    from html import escape
    if not labels:
        return text
    pattern = re.compile(r'(?<![\w-])(' + '|'.join(re.escape(k) for k in sorted(labels, key=len, reverse=True)) + r')(?![\w-])')
    lines = [0]
    for line in text.splitlines(keepends=True):
        lines.append(lines[-1] + len(line))
    edits = []

    class Labels(HTMLParser):
        def handle_data(self, data):
            line, column = self.getpos()
            start = lines[line - 1] + column
            for match in pattern.finditer(data):
                edits.append((start + match.start(), start + match.end(), escape(labels[match[0]])))

    Labels(convert_charrefs=False).feed(text)
    for start, end, label in reversed(edits):
        text = text[:start] + label + text[end:]
    return text


class _Blocks(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.text = text
        self.lines = [0]
        for line in text.splitlines(keepends=True):
            self.lines.append(self.lines[-1] + len(line))
        self.container = 'main' if re.search(r'<main\b', text, re.I) else 'body' if re.search(r'<body\b', text, re.I) else None
        self.stack, self.blocks, self.active, self.omit = [], [], [], []
        self.current = None
        self.start, self.end = 0, len(text)

    def position(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        start = self.position()
        end = start + len(self.get_starttag_text())
        if tag == self.container:
            self.start = end
        if (self.stack[-1] if self.stack else None) == self.container:
            block = [tag, start, end, []]
            if tag in VOID:
                self.blocks.append(block)
            else:
                self.current = (len(self.stack) + 1, block)
        if tag in ('script', 'style', 'iframe'):
            self.active.append((tag, start))
        if tag not in VOID:
            self.stack.append(tag)

    def handle_data(self, data):
        if self.current:
            self.current[1][3].append(data)

    def handle_endtag(self, tag):
        end = self.text.find('>', self.position()) + 1
        if self.current and self.current[0] == len(self.stack) and self.current[1][0] == tag:
            self.current[1][2] = end
            self.blocks.append(self.current[1])
            self.current = None
        if self.active and self.active[-1][0] == tag:
            _, start = self.active.pop()
            self.omit.append((start, end))
        if tag == self.container:
            self.end = self.position()
        if tag in self.stack:
            del self.stack[len(self.stack) - 1 - self.stack[::-1].index(tag):]


def answer_html(text):
    parsed = _Blocks(text)
    parsed.feed(text)
    parsed.close()
    blocks = parsed.blocks
    start, end, found = parsed.start, parsed.end, False
    for tag, a, b, words in blocks:
        if tag == 'h1' and ''.join(words).strip() == '回答':
            start, found = b, True
            break
    omit = list(parsed.omit)
    for index, (tag, a, b, words) in enumerate(blocks):
        if a < start:
            continue
        label = ''.join(words).strip()
        if ((found and tag == 'h1') or
                (tag in ('h2', 'h3') and label in TAIL_HEADINGS) or
                (tag == 'p' and label in TAIL_PARAGRAPHS) or
                (tag == 'blockquote' and label.startswith(TAIL_QUOTES))):
            end = min(end, a)
            break
        # Remove the file-evidence roster, keeping the subsequent conclusion.
        # Numbered quantitative reasoning has a different shape and stays.
        if tag == 'ol' and index + 1 < len(blocks):
            following = ''.join(blocks[index + 1][3]).strip()
            roster = re.match(r'<ol\b[^>]*>\s*<li>\s*(?:<p>)?\s*<strong>[^<]+\.(?:jsonl?|ftrace)</strong>\s*—', text[a:b])
            if roster and following.startswith('结论：'):
                omit.append((a, b))
    result = text[start:end]
    for a, b in sorted(omit, reverse=True):
        if start <= a < b <= end:
            result = result[:a - start] + result[b - start:]
    return without_delivery_inventory(result)


def answer_markdown(text):
    plain, position, fence = [], 0, None
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        marker = re.match(r'(`{3,}|~{3,})', stripped)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None:
            plain.append((position, line, stripped))
        position += len(line)
    start = next((position + len(line) for position, line, stripped in plain if stripped == '# 回答'), 0)
    end = len(text)
    for position, line, stripped in plain:
        if position < start:
            continue
        if (stripped.lstrip('# ').strip() in TAIL_HEADINGS or
                stripped in ('**引用**：', '**Citations:**', '**关键代码**：', '**Key snippets:**') or
                any(stripped.startswith('> **' + prefix) for prefix in TAIL_QUOTES)):
            end = position
            break
    return re.sub(r'^1\. \*\*[^\n*]+\.(?:jsonl?|ftrace)\*\* —.*?(?=^\*\*结论：\*\*)', '', text[start:end], flags=re.M | re.S)
