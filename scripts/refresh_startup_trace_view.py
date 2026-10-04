"""Refresh startup charts from cached Trace facts, keeping analysis unchanged."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.startup_pipeline import _parse_cached
from perfsage.startup_trace_view import startup_trace_view
from perfsage.startup_analysis import describe_startup
from perfsage.startup_report import render_startup_report
from perfsage.report_recovery import atomic_text


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result')
    parser.add_argument('--trace-cache',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    result=json.loads(Path(args.result).read_text(encoding='utf-8'))
    rows=result['startups']
    for index,row in enumerate(rows,1):
        end=row.get('complete_us') or min(row['evidence_end_us'],
            (row.get('first_frame_us') or row['evidence_end_us'])+200_000)
        facts,hit=_parse_cached(row['trace_path'],args.trace_cache,[(row['start_us'],end)])
        chart_row=row
        if 'slices' not in row or 'execution_tracks' not in row:
            # Compact results keep conclusions, not duplicate intermediate
            # stacks. Rehydrate only for this explicit chart refresh request.
            hydrated=describe_startup(row,facts)
            chart_row=dict(row,slices=hydrated['slices'],execution_tracks=hydrated['execution_tracks'])
        row['trace_view']=startup_trace_view(chart_row,facts)
        context=row['trace_view'].get('context_thread_ids',{})
        print('%d/%d desktop=%s RS=%s cache=%s'%(index,len(rows),context.get('desktop'),context.get('rs'),hit),flush=True)
        print('RS selected frames:',json.dumps(row['trace_view'].get('rs_frame_selection',[]),ensure_ascii=True),flush=True)
        del facts
    atomic_text(Path(args.output),render_startup_report(result))
    print('Report:',Path(args.output).resolve(),flush=True)


if __name__=='__main__':main()
