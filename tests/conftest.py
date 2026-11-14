"""Import deployment helpers as their Linux script entry points do."""
from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'deploy/workbench-linux'))


@pytest.fixture
def offline_summary_model(monkeypatch):
    """Exercise real report publication with a bounded external-model stub."""
    from perfsage.vnext import summary_llm

    async def respond(endpoint,messages,*args,**kwargs):
        return dict(summary='离线验证：报告使用已保存的原生分析事实。',highlights=[],
                    issues=[],other_issues='',limitations='未调用外部模型。'),{}

    monkeypatch.setattr(summary_llm,'_request',respond)
    return dict(enabled=True,endpoints=[dict(id='offline-test',url='https://offline.invalid/chat/completions',
                                            model='offline-test')])
