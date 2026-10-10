"""Excel scheduling shares facts and exposes distinct task progress phases."""
import json
from pathlib import Path
from threading import Barrier

from perfsage.vnext import startup_windows as windows
from perfsage.analysis_progress import AnalysisProgress


def test_excel_sources_and_rows_overlap_and_reuse_one_parse(monkeypatch,tmp_path):
    source_barrier=Barrier(2);row_barrier=Barrier(2)
    parsed=[];guest_calls=[];events=[]
    paths=[tmp_path/'a.sys',tmp_path/'b.sys']
    for path in paths:path.touch()
    rows=[dict(row=i+1,trace=str(path),application_name='app',start_ms=1000,end_ms=2000)
          for i,path in enumerate([paths[0],paths[0],paths[1],paths[1]])]
    def parse(path,*args,**kwargs):
        source_barrier.wait(5)
        parsed.append(path)
        return {'slices':[],'source':path},False
    monkeypatch.setattr(windows,'_parse_cached',parse)
    def guests(facts,path,**kwargs):
        guest_calls.append(path)
        return []
    monkeypatch.setattr('perfsage.startup_guest.locate_guest_startups',guests)
    def discover(item,facts,path,*args):
        # The first two Excel rows use the same source but remain independent.
        row_barrier.wait(5)
        return dict(start_us=1000000,first_frame_us=1500000,trace_path=path,
                    milestone_evidence={'start':'external_Excel_interval_start'}),None
    monkeypatch.setattr(windows,'_discover_in_window',discover)
    def analyze(provider,output,**kwargs):
        assert [record['startup_id'] for record in provider.records]==['Excel row %d'%i for i in range(1,5)]
        assert len(kwargs['preloaded_facts'])==2
        assert kwargs['workers']==2
        for path,(facts,hit) in kwargs['preloaded_facts'].items():
            assert facts['source']==path and not hit
        kwargs['on_progress'](dict(stage='startup',finished=0,total=4,unit='startups'))
        kwargs['on_progress'](dict(stage='startup',finished=4,total=4,unit='startups'))
        (output/'analysis.json').write_text(json.dumps({'status':'PASS','errors':[]}))
        (output/'report.html').write_text('report')
    monkeypatch.setattr(windows,'run_startup_analysis',analyze)
    windows.run_startup_rows(rows,tmp_path/'out',trace_workers=2,on_progress=events.append)
    assert sorted(parsed)==sorted(str(path.resolve()) for path in paths)
    assert sorted(guest_calls)==sorted(parsed)
    assert events[0]==dict(stage='parse',finished=0,total=2,unit='traces')
    assert dict(stage='parse',finished=2,total=2,unit='traces') in events
    assert dict(stage='startup_discovery',finished=4,total=4,unit='windows') in events
    result=json.loads((tmp_path/'out'/'result.json').read_text())
    assert [item['window']['row'] for item in result['windows']]==[1,2,3,4]


def test_progress_callback_counts_failures_as_finished():
    events=[]
    progress=AnalysisProgress('startup_analysis_progress',2,on_progress=events.append)
    progress.advance(failed=True)
    progress.advance()
    assert events==[dict(stage='startup',finished=i,total=2,unit='startups') for i in range(3)]
