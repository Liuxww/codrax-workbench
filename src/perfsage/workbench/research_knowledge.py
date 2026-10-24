"""Bounded excerpts from the repository's mechanism research, for dialogue only."""
from functools import lru_cache
from pathlib import Path
import re
import sys


DOCUMENTS=(
    ('docs/architecture-v1/aosp16-drawing-source-study.md',('aosp-pipeline','frame-timeline','resources')),
    ('docs/architecture-v1/aosp16-p1-mechanisms.md',('presentation','scheduling','blocking')),
    ('docs/architecture-v1/public-execution-source-map.md',('startup','harmony-pipeline','analysis-method','ffrt')),
    ('docs/native-buffer-backpressure.md',('presentation','blocking')),
    ('docs/architecture-v1/oh-guest-native-frame-chain.md',('harmony-pipeline','startup')),
    ('docs/native-resource-solutions.md',('blocking','resources')),
)

# Shipped product documentation only: no model-supplied paths or private config.
PROJECT_DOCUMENTS=(
    ('docs/architecture-implementation.md',('project',)),
    ('docs/codrax-console-user-guide.md',('project',)),
    ('docs/platform-knowledge-base.md',('project',)),
)


@lru_cache(maxsize=9)
def _document(relative):
    # Paths are a fixed repository catalogue, never supplied by the model/user.
    candidates=(Path(__file__).resolve().parents[3]/relative,
                Path(sys.prefix)/'share/perfsage'/relative)
    for path in candidates:
        try:
            with path.open('rb') as stream:return stream.read(196608).decode('utf8',errors='replace')
        except FileNotFoundError:continue
    return ''


def research_context(topic_ids,query):
    return _retrieve(DOCUMENTS,topic_ids,query)


def project_context(query):
    """Reuse the same bounded retrieval for current product docs, not designs."""
    return _retrieve(PROJECT_DOCUMENTS,{'project'},query,budget=3600,per_document=1200,
                     scope='项目说明；保留原文设计/未实现/待验证状态，不是当前任务实测证据')


def _retrieve(documents,topic_ids,query,budget=6000,per_document=None,
              scope='机制研究资料；保留原文设计/未实现/待验证状态，不是当前 Trace 实测证据'):
    terms=[term.lower() for term in re.findall(r'[A-Za-z][A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,}',query)][:40]
    output=[];remaining=budget
    for relative,topics in documents:
        if not set(topics).intersection(topic_ids):continue
        text=_document(relative)
        if not text:continue
        sections=re.split(r'(?m)(?=^#{1,4} )',text)
        # Keep the document introduction/status alongside ranked sections:
        # a design proposal must not be presented as shipped functionality.
        ranked=sorted(enumerate(sections),key=lambda item:(-sum(term in item[1].lower() for term in terms),item[0]))
        excerpts=[sections[0][:700]]
        excerpts.extend(section[:1300] for index,section in ranked[:2] if index!=0)
        bounded=[];available=min(remaining,per_document) if per_document else remaining
        for excerpt in excerpts:
            if available<=0:break
            bounded.append(excerpt[:available]);remaining-=len(bounded[-1]);available-=len(bounded[-1])
        output.append(dict(source=relative,title=text.splitlines()[0].lstrip('# '),
            excerpts=bounded,scope=scope))
        if len(output)==3 or remaining<=0:break
    return output
