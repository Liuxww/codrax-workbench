"""Missing file paths use native dev/inode event counts, never invented zero."""
import hashlib

import pytest

from perfsage.analysis.results import wait_evidence_text
from perfsage.vnext.legacy_report_adapter import _hypothesis_detail,adapt
from perfsage.vnext.native_result_projection import trace_result
from test_fence_report_quality import wait_trace
from test_native_parallel_1_sources_scopes import _execute,_source,_config


@pytest.mark.parametrize('path',[None,'/data/config.db'])
def test_saved_io_identity_and_count_keep_file_precedence(path):
    detail=dict(dev='8:0',ino_text='0xffffffffffffffff',file_path=path,
        count=3,impact_duration_ns=12_000_000)
    hypothesis=dict(status='supported',mechanism='io_blocking',io_detail=detail)
    expected=path or 'dev 8:0 ino 0xffffffffffffffff'
    for text in (wait_evidence_text(hypothesis),_hypothesis_detail(hypothesis)):
        assert expected in text and '3次' in text and '0次' not in text


def test_null_inode_text_keeps_known_zero_inode():
    from perfsage.analysis.result_formatting import io_object_label
    assert io_object_label(dict(dev=0,ino_text=None,ino=0))=='dev 0 ino 0'


@pytest.mark.parametrize('identified',[True,False])
def test_native_filemap_counts_or_explicit_missing_identity_reach_report(tmp_path,identified):
    path=wait_trace(tmp_path/'io.ftrace','io')
    text=path.read_text('utf8')
    if identified:
        text=text.replace('ino=0x2a','ino=0xffffffffffffffff')
        original=next(line for line in text.splitlines(True) if 'mm_filemap_add_to_page_cache:' in line)
        text+=original.replace('1.005000000:','1.006000000:')
        text=''.join(sorted(text.splitlines(True),key=lambda line:float(line.split(' .... ')[1].split(': ')[0])))
    else:text=''.join(line for line in text.splitlines(True) if 'mm_filemap_add_to_page_cache:' not in line)
    path.write_text(text,encoding='utf8')
    source=_source('io',path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    analysis=_execute(tmp_path,[source])['analysis']
    primary=analysis['findings'][0]['primary_conclusion']
    assert primary['mechanism']=='io_blocking' and primary['status']=='supported'
    detail=primary['io_detail']
    if identified:
        assert detail['file']=='dev 8:0 ino 0xffffffffffffffff'
        assert detail['count']==2
    else:
        assert detail['file'] is None and detail['count'] is None
    payload=adapt(trace_result(analysis,dict(run_id='io-counts',sources=[source],config=_config())))
    evidence='\n'.join(row.get('evidence','') for row in payload['frame']['items'][0]['target']['analysis_results'])
    if identified:assert 'dev 8:0 ino 0xffffffffffffffff' in evidence and '2次' in evidence
    else:assert '次数未记录' in evidence and 'IO文件： 0次' not in evidence
