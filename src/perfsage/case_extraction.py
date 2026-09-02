from __future__ import annotations

import hashlib
import json
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union
from xml.etree import ElementTree

from .case_library import CaseLibrary, CaseLibraryError
from .model import ModelClient


SUPPORTED_EXTENSIONS = {".txt", ".md", ".markdown", ".html", ".htm", ".docx", ".pdf"}

EXTRACTION_SYSTEM_PROMPT = """你是内部Android性能历史案例抽取器，不是方案生成器。
你的任务是把给定原文中明确存在的优化案例转换为结构化JSON草稿。

硬性规则：
1. 一篇文档可能有零个、一个或多个案例；按独立问题和修改机制拆分。
2. 只能提取原文明确支持的事实。缺少字段时使用空数组、空字符串或unknown，禁止补写经验。
3. 不得把原因分析、待办、猜测或未验证建议写成verified案例。
4. 历史收益必须同时保留指标、数值、单位、测试条件；缺一时标记incomplete。
5. source_refs必须引用输入中的source_id、section_hint、start_line和end_line，并给出不超过160字的source_excerpt。
6. review_status固定为pending，source_type固定为internal_document。
7. 不得输出代码仓、Trace或输入之外的文件路径。
8. 只返回JSON对象，不要Markdown。
"""


@dataclass(frozen=True)
class DocumentChunk:
    source_id: str
    source_path: str
    section_hint: str
    start_line: int
    end_line: int
    text: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "source_path": self.source_path,
            "section_hint": self.section_hint,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "text": self.text,
        }


class CaseDocumentExtractor:
    def __init__(self, model: ModelClient, max_chunk_chars: int = 12000):
        if max_chunk_chars < 2000:
            raise ValueError("max_chunk_chars must be at least 2000")
        self.model = model
        self.max_chunk_chars = max_chunk_chars

    def extract(self, inputs: Sequence[Union[str, Path]]) -> CaseLibrary:
        chunks = load_document_chunks(inputs, self.max_chunk_chars)
        cases: List[Dict[str, Any]] = []
        for chunk in chunks:
            payload = {
                "task": "extract_android_performance_cases",
                "output_schema": _output_schema(),
                "document_chunk": chunk.to_dict(),
            }
            raw = self.model.generate_json(
                [
                    {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ]
            )
            cases.extend(_normalize_extracted_cases(raw, chunk))
        return CaseLibrary.merge(
            [CaseLibrary(cases, "internal-pending")],
            library_id="perfsage-internal-pending",
        )


def load_document_chunks(
    inputs: Sequence[Union[str, Path]], max_chunk_chars: int = 12000
) -> List[DocumentChunk]:
    files = _discover_files(inputs)
    chunks: List[DocumentChunk] = []
    for path in files:
        text = read_document(path)
        if not text.strip():
            continue
        chunks.extend(_chunk_document(path, text, max_chunk_chars))
    if not chunks:
        raise CaseLibraryError("no readable content found in input documents")
    return chunks


def read_document(path: Union[str, Path]) -> str:
    selected = Path(path)
    suffix = selected.suffix.lower()
    if suffix in {".txt", ".md", ".markdown"}:
        return _read_text(selected)
    if suffix in {".html", ".htm"}:
        parser = _TextHTMLParser()
        parser.feed(_read_text(selected))
        return "\n".join(parser.parts)
    if suffix == ".docx":
        return _read_docx(selected)
    if suffix == ".pdf":
        return _read_pdf(selected)
    raise CaseLibraryError("unsupported document type: %s" % selected)


def build_combined_library(
    extracted: CaseLibrary,
    base_paths: Optional[Sequence[Union[str, Path]]] = None,
    include_public: bool = True,
) -> CaseLibrary:
    libraries: List[CaseLibrary] = []
    if include_public:
        libraries.append(CaseLibrary.bundled_public())
    for path in base_paths or []:
        libraries.append(CaseLibrary.from_file(path))
    libraries.append(extracted)
    return CaseLibrary.merge(libraries, "perfsage-combined-case-library")


def _discover_files(inputs: Sequence[Union[str, Path]]) -> List[Path]:
    files: List[Path] = []
    for value in inputs:
        path = Path(value)
        if path.is_file():
            if path.suffix.lower() in SUPPORTED_EXTENSIONS:
                files.append(path)
        elif path.is_dir():
            files.extend(
                child
                for child in path.rglob("*")
                if child.is_file() and child.suffix.lower() in SUPPORTED_EXTENSIONS
            )
        else:
            raise CaseLibraryError("input path not found: %s" % path)
    return sorted(set(item.resolve() for item in files), key=lambda item: str(item).lower())


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CaseLibraryError("cannot decode text document: %s" % path)


def _read_docx(path: Path) -> str:
    try:
        with zipfile.ZipFile(str(path)) as archive:
            xml = archive.read("word/document.xml")
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        raise CaseLibraryError("cannot read docx %s: %s" % (path, exc)) from exc
    root = ElementTree.fromstring(xml)
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = []
    for paragraph in root.iter(namespace + "p"):
        parts = [node.text or "" for node in paragraph.iter(namespace + "t")]
        text = "".join(parts).strip()
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs)


def _read_pdf(path: Path) -> str:
    reader_class = None
    try:
        from pypdf import PdfReader as reader_class  # type: ignore
    except ImportError:
        try:
            from PyPDF2 import PdfReader as reader_class  # type: ignore
        except ImportError as exc:
            raise CaseLibraryError(
                "PDF extraction requires pypdf; install it inside the offline environment"
            ) from exc
    try:
        reader = reader_class(str(path))
        pages = []
        for index, page in enumerate(reader.pages, start=1):
            pages.append("[PDF page %d]\n%s" % (index, page.extract_text() or ""))
        return "\n".join(pages)
    except Exception as exc:
        raise CaseLibraryError("cannot extract pdf %s: %s" % (path, exc)) from exc


def _chunk_document(path: Path, text: str, max_chars: int) -> List[DocumentChunk]:
    lines = text.splitlines()
    chunks: List[DocumentChunk] = []
    buffer: List[Tuple[int, str]] = []
    size = 0
    section = path.stem
    source_prefix = hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:12]
    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line:
            continue
        if _looks_like_heading(line):
            section = line[:120]
        addition = len(line) + 1
        if buffer and size + addition > max_chars:
            chunks.append(_make_chunk(path, source_prefix, section, buffer, len(chunks)))
            overlap: List[Tuple[int, str]] = []
            overlap_size = 0
            for item in reversed(buffer):
                if overlap_size + len(item[1]) > min(1000, max_chars // 6):
                    break
                overlap.insert(0, item)
                overlap_size += len(item[1]) + 1
            buffer = overlap
            size = overlap_size
        buffer.append((line_number, line))
        size += addition
    if buffer:
        chunks.append(_make_chunk(path, source_prefix, section, buffer, len(chunks)))
    return chunks


def _make_chunk(
    path: Path,
    source_prefix: str,
    section: str,
    lines: Sequence[Tuple[int, str]],
    index: int,
) -> DocumentChunk:
    return DocumentChunk(
        source_id="%s-chunk-%04d" % (source_prefix, index + 1),
        source_path=str(path),
        section_hint=section,
        start_line=lines[0][0],
        end_line=lines[-1][0],
        text="\n".join("%d: %s" % item for item in lines),
    )


def _looks_like_heading(line: str) -> bool:
    if line.startswith("#"):
        return True
    if len(line) <= 50 and re.match(r"^(第?[一二三四五六七八九十0-9]+[章节、.．]|[0-9]+(?:\.[0-9]+)*\s+)", line):
        return True
    return len(line) <= 28 and line.endswith(("方案", "优化", "总结", "背景", "问题", "验证"))


def _normalize_extracted_cases(raw: Mapping[str, Any], chunk: DocumentChunk) -> List[Dict[str, Any]]:
    values = raw.get("cases", []) if isinstance(raw, Mapping) else []
    if not isinstance(values, list):
        raise CaseLibraryError("model extraction result cases must be an array")
    result = []
    for index, value in enumerate(values):
        if not isinstance(value, Mapping):
            continue
        title = str(value.get("title") or "").strip()
        mechanism = str(value.get("mechanism") or "unknown").strip() or "unknown"
        recommendation = value.get("recommendation") or {}
        if not title or not isinstance(recommendation, Mapping):
            continue
        source_refs = _validated_source_refs(value.get("source_refs"), chunk)
        marker = "%s|%s|%s|%d" % (chunk.source_path, title, mechanism, index)
        case_id = "internal-" + hashlib.sha256(marker.encode("utf-8")).hexdigest()[:16]
        result.append(
            {
                "case_id": case_id,
                "title": title,
                "source_type": "internal_document",
                "review_status": "pending",
                "domains": _string_list(value.get("domains")),
                "root_cause_categories": _string_list(value.get("root_cause_categories")),
                "mechanism": mechanism,
                "keywords": _string_list(value.get("keywords")),
                "applicability": _mapping(value.get("applicability")),
                "recommendation": dict(recommendation),
                "contraindications": _string_list(value.get("contraindications")),
                "validation": _string_list(value.get("validation")),
                "historical_benefit": _mapping(value.get("historical_benefit")),
                "source_refs": source_refs,
                "extracted_at": datetime.now(timezone.utc).isoformat(),
            }
        )
    return result


def _validated_source_refs(value: Any, chunk: DocumentChunk) -> List[Dict[str, Any]]:
    refs = value if isinstance(value, list) else []
    result = []
    for raw in refs:
        if not isinstance(raw, Mapping):
            continue
        if str(raw.get("source_id") or "") != chunk.source_id:
            continue
        try:
            start = max(chunk.start_line, int(raw.get("start_line", chunk.start_line)))
            end = min(chunk.end_line, int(raw.get("end_line", chunk.end_line)))
        except (TypeError, ValueError):
            continue
        if end < start:
            continue
        result.append(
            {
                "source_id": chunk.source_id,
                "source_path": chunk.source_path,
                "section": str(raw.get("section_hint") or chunk.section_hint)[:120],
                "start_line": start,
                "end_line": end,
                "source_excerpt": str(raw.get("source_excerpt") or "")[:160],
            }
        )
    if not result:
        result.append(
            {
                "source_id": chunk.source_id,
                "source_path": chunk.source_path,
                "section": chunk.section_hint,
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
                "source_excerpt": "",
            }
        )
    return result


def _mapping(value: Any) -> Dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _string_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _output_schema() -> Dict[str, Any]:
    return {
        "cases": [
            {
                "title": "string",
                "domains": ["jank|startup|other"],
                "root_cause_categories": ["string"],
                "mechanism": "stable_snake_case_or_unknown",
                "keywords": ["string"],
                "applicability": {"conditions": [], "required_evidence": []},
                "recommendation": {"summary": "string", "actions": []},
                "contraindications": [],
                "validation": [],
                "historical_benefit": {
                    "status": "complete|incomplete|not_reported",
                    "metrics": [],
                    "environment": "string",
                },
                "source_refs": [
                    {
                        "source_id": "must equal input source_id",
                        "section_hint": "string",
                        "start_line": "integer within input range",
                        "end_line": "integer within input range",
                        "source_excerpt": "at most 160 Chinese chars",
                    }
                ],
            }
        ]
    }


class _TextHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: List[str] = []

    def handle_data(self, data: str) -> None:
        text = re.sub(r"\s+", " ", data).strip()
        if text:
            self.parts.append(text)
