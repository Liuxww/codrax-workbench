"""Read the published page as data. Never execute report scripts or follow links."""
import base64
import gzip
from html.parser import HTMLParser
import io
import json
import mmap
import re
import zlib

import ijson

from .agent_queries import MAX_REPORT_BYTES


class _Text(HTMLParser):
    """Keep table rows, headers and nested report documents together."""
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = False

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.skip = True
        elif tag in ('tr', 'p', 'br', 'li', 'div', 'summary', 'h1', 'h2', 'h3', 'h4'):
            self.parts.append('\n')
        elif tag in ('th', 'td'):
            self.parts.append(' | ')
        elif tag == 'iframe' and (doc := dict(attrs).get('srcdoc')):
            self.parts.append(_visible(doc))

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.skip = False

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def _visible(html):
    from ..startup_report_projection import without_request_html
    parser = _Text()
    parser.feed(without_request_html(html) if '问题' in html and '回答' in html else html)
    parser.close()
    return '\n'.join(line.strip() for line in ''.join(parser.parts).splitlines() if line.strip())


_TAG = re.compile(rb'<template\s+data-platform-report="([^"]+)"|<script\b[^>]*>', re.I)
_END = re.compile(rb'</script\b[^>]*>', re.I)
_ASSIGN = re.compile(rb'\bconst\s+(REPORT_DATA|startupViews)\s*=\s*(?=[{\[])')
_PRIVATE = re.compile(r'https?://\S+|file:\S+|[A-Za-z]:[\\/]\S+|(?:/[^\s/]+){2,}')
_HTML = re.compile(r'<(?:html|body|div|section|span|strong|table|details|p|ul|ol|li|h[1-6]|iframe|style|script|br|a)\b[^>]*>', re.I)


def _blocks(data, check):
    """Enumerate script boundaries without copying or decoding the whole report."""
    platform, start = 'report', 0
    while tag := _TAG.search(data, start):
        check()
        if tag.start() > start:
            yield platform + '.page', 'html', start, tag.start()
        if tag[1]:
            platform, start = tag[1].decode(), tag.end()
            continue
        end = _END.search(data, tag.end())
        if not end:
            raise ValueError('unclosed script')
        start = end.end()
        opening = tag[0]
        if b'data-platform-payload' in opening:
            yield platform, 'json', tag.end(), end.start()
        elif sidecar := re.search(rb'id="(codrax-[^"]+)"', opening):
            kind = 'gzip' if b'application/gzip' in opening else 'json'
            yield platform + '.' + sidecar[1].decode(), kind, tag.end(), end.start()
        elif assignment := _ASSIGN.search(data, tag.end(), end.start()):
            stop = end.start()
            if assignment[1] == b'startupViews':
                stop = data.find(b';document.querySelectorAll', assignment.end(), stop)
                if stop < 0:
                    raise ValueError('incomplete startupViews')
            while data[stop-1] in b' \r\n\t;':
                stop -= 1
            yield platform, 'json', assignment.end(), stop
    if start < len(data):
        yield platform + '.page', 'html', start, len(data)


def _values(data, root, kind, start, end, check, search):
    if kind == 'html':
        text = _visible(data[start:end].decode('utf-8-sig'))
        if text:
            yield root, text
        return
    if kind == 'gzip':
        # The renderer stores each large answer/window separately as base64(gzip(JSON)).
        with gzip.GzipFile(fileobj=io.BytesIO(base64.b64decode(data[start:end]))) as stream:
            data = stream.read(MAX_REPORT_BYTES + 1)
        if len(data) > MAX_REPORT_BYTES:
            raise OverflowError
        # Timeline arrays are often millions of scalars. A literal absent from
        # plain UTF-8 keys/values cannot match. Escapes and HTML need decoding.
        if search and b'\\' not in data and b'<' not in data:
            token = search.partition('=')[0]
            if (token and token not in root.casefold() and not token.isdecimal()
                    and '~' not in token and token not in data.decode().casefold()):
                return
        start, end = 0, len(data)

    # ijson supplies scalar events. Track actual array positions instead of its
    # generic "item" prefix so repeated VSYNCs and platform sections stay distinct.
    events = ijson.sendable_list()
    parser = ijson.basic_parse_coro(events)
    stack = []
    path = root
    for pos in range(start, end, 65536):
        check()
        parser.send(data[pos:min(pos+65536, end)])
        for event, value in events:
            if event == 'map_key':
                path = stack[-1][0] + '.' + value.replace('~', '~0').replace('.', '~1')
                continue
            if event in ('end_map', 'end_array'):
                parent, count, _ = stack.pop()
                if count == 0:
                    yield parent, '{}' if event == 'end_map' else '[]'
                continue
            if stack:
                parent, count, array = stack[-1]
                if array:
                    path = parent + '.' + str(count)
                stack[-1][1] += 1
            if event in ('start_map', 'start_array'):
                stack.append([path, 0, event == 'start_array'])
            elif event == 'string':
                yield path, value
            else:
                yield path, str(value) if event == 'number' else json.dumps(value)
        events.clear()
    parser.close()


def read_document(path, report, query, excerpt_id, check):
    """Return a bounded page of citable leaves, with query-independent locators."""
    result = dict(job_id=report['job_id'], sha256=report['sha256'], excerpts=[])
    search = query.get('search', '').casefold()
    scope = query.get('path', '')
    offset = query.get('offset', 0)
    if len(search) > 160 or len(scope) > 1024 or offset < 0:
        return dict(result, status='invalid_query', message='原文检索词最多160字符，路径最多1024字符，offset 从0开始。')
    parts = scope.split('.') if scope else []
    browse = query.get('browse', False)
    children = set()
    pattern = re.compile(r'\.'.join('[^.]+' if p == '*' else re.escape(p) for p in parts) + r'(?=\.|$)') if parts else None
    contiguous = '*' not in parts[1:]
    # A locator addresses a block, scalar and text segment. Its identity is
    # independent of the query, so unrelated HTML/sidecars need no rendering.
    locator = excerpt_id.partition(':-4')[2]
    block_id = int(locator[:8]) if locator else None
    scalar_id = int(locator[8:18]) if locator else None
    page = result['excerpts']
    size = 0
    try:
        with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
            for block, (root, kind, start, end) in enumerate(_blocks(data, check)):
                if block_id is not None and block_id != block:
                    continue
                if parts and parts[0] not in ('*', root.split('.')[0]):
                    continue
                if '.' in root and len(parts)>1 and parts[1] not in ('*', root.split('.')[1]):
                    continue
                if '.' not in root and len(parts)>1 and parts[1].startswith('codrax-'):
                    continue
                if browse and not parts and (root.split('.')[0],) in children:
                    continue
                values = _values(data, root, kind, start, end, check, search)
                entered = False
                for index, (key, value) in enumerate(values):
                    if scalar_id is not None and scalar_id != index:
                        continue
                    if pattern and not pattern.match(key):
                        # JSON traversal is depth-first. Once outside an exact
                        # subtree, the remaining frames cannot contribute.
                        if entered and contiguous:
                            break
                        continue
                    entered = True
                    if browse:
                        child = tuple(key.split('.',len(parts)+1)[:len(parts)+1])
                        if child in children:
                            if root.count('.') >= len(parts):
                                break
                            continue
                    if kind != 'html' and '<' in value and _HTML.search(value):
                        value = _visible(value)
                    if '/' in key or '\\' in key:
                        key = _PRIVATE.sub('[路径省略]', key)
                    if '/' in value or '\\' in value:
                        value = _PRIVATE.sub('[路径省略]', value)
                    # Search the field and value, not all ancestor names. Use
                    # path for subtree selection, even if a field is repeated.
                    field = key.rsplit('.', 1)[-1] + '='
                    if search and search not in (field+value).casefold():
                        continue
                    prefix = key + '='
                    if len(prefix) > 1280:
                        prefix = prefix[:640] + '…' + prefix[-639:]
                    # Overlap keeps a literal match spanning a chunk boundary searchable.
                    width = 1600 - len(prefix)
                    step = width - 160
                    chunks = 1 + max(0, (len(value) - width + step - 1) // step)
                    for part in range(chunks):
                        section = value[part*step:part*step+width]
                        if search and chunks > 1 and search not in (field+section).casefold():
                            continue
                        if browse:
                            children.add(child)
                        key_id = f"{report['sha256']}:-4{block:08d}{index:010d}{part:06d}"
                        if excerpt_id and key_id != excerpt_id:
                            continue
                        if offset:
                            offset -= 1
                            if browse:
                                break
                            continue
                        text = prefix + section
                        size += len(json.dumps(text, ensure_ascii=False).encode()) + 220
                        if size > 44000 or len(page) >= 24:
                            return dict(result, status='ready', next_offset=query.get('offset', 0)+len(page), truncated=True)
                        page.append(dict(text=text, excerpt_id=key_id))
                        if excerpt_id:
                            return dict(result, status='ready')
                        if browse:
                            break
    except (ValueError, ijson.JSONError, gzip.BadGzipFile, zlib.error, EOFError, OverflowError) as error:
        return dict(result, status='incomplete', excerpts=[], message=f'报告内容未读完（{type(error).__name__}），不能据此判定缺失。')
    return dict(result, status='ready' if page else 'no_match', next_offset=None, truncated=False)
