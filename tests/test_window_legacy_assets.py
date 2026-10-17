"""Saved window HTML uses the same assets in a source and installed package."""
from pathlib import Path
from shutil import copyfile
from perfsage import reporting
from perfsage.vnext.window_legacy_html import _html


def test_saved_window_html_is_identical_with_installed_assets(tmp_path,monkeypatch):
    result=dict(kind='fence-gap',windows=[],trace_count=0)
    expected=_html(result)
    assets=tmp_path/'installed'/'static'
    assets.mkdir(parents=True)
    source=reporting.ReportRenderer().static_dir
    for name in ('report.css','frame_trace_evidence.js'):
        copyfile(source/name,assets/name)
    monkeypatch.setattr(reporting,'__file__',str(tmp_path/'lib'/'site-packages'/'perfsage'/'reporting.py'))
    monkeypatch.setattr(reporting.sys,'prefix',str(tmp_path/'installed'))
    assert _html(result)==expected
