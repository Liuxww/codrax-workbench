"""Parse and verify every generated root-cause branch fixture."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))

from perfsage.trace_pipeline_vnext import file_digest,query_snapshot,snapshot
from perfsage.vnext.investigation import analyze_observation
from perfsage.vnext.legacy_report_adapter import _hypothesis_title


def _map_io(result,name):
    for row in (result.get('kernel_wait_context') or {}).get('io_requests') or []:
        row['conversion']=dict(status='mapped',mapped={'display_name':name})
    nested=((result.get('sleep_investigation') or {}).get('top_blocker') or {}).get('result')
    if isinstance(nested,dict):_map_io(nested,name)


def verify(manifest_path):
    manifest_path=Path(manifest_path);manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    results=[]
    for record in manifest['records']:
        path=manifest_path.parent/record['path'];raw=snapshot(path,file_digest(path))
        query=dict(thread_id=record['thread_id'],start_time_us=record['start_time_us'],
            end_time_us=record['end_time_us'],analysis_depth='deep',investigation_profile='all',
            sleep_wakeup_min_duration_us=manifest['analysis_policy']['sleep_wakeup_min_duration_us'])
        facts=query_snapshot(raw,[query],'numpy')[0]
        if record.get('io_name'):_map_io(facts,record['io_name'])
        observation=dict(observation_id=record['name'],thread_id=record['thread_id'],
            start_ns=record['start_time_us']*1000,end_ns=record['end_time_us']*1000,
            comparison={'status':'single_dataset'},result=facts)
        hypotheses,_,_=analyze_observation(observation,observation,policy=manifest['analysis_policy'])
        hypothesis=hypotheses[0]
        nested=(hypothesis.get('sleep_detail') or {}).get('root_cause') or {}
        actual=hypothesis.get('mechanism');actual_nested=nested.get('mechanism')
        sleep_analysis=facts.get('sleep_investigation') or {}
        ok=(actual==record['expected_mechanism'] and
            actual_nested==record.get('expected_nested_mechanism'))
        results.append(dict(name=record['name'],ok=ok,expected=record['expected_mechanism'],
            actual=actual,expected_nested=record.get('expected_nested_mechanism'),
            actual_nested=actual_nested,status=hypothesis.get('status'),title=_hypothesis_title(hypothesis),
            reason=hypothesis.get('reason'),blocker_states=(((facts.get('sleep_investigation') or {})
                .get('top_blocker') or {}).get('states_ns')),
            sleep_segment_count=len(sleep_analysis.get('segments') or []),
            skipped_short_sleep_count=int(sleep_analysis.get('skipped_short_sleep_count') or 0)))
    failures=[row for row in results if not row['ok']]
    print(json.dumps(results,ensure_ascii=False,indent=2))
    if failures:raise SystemExit('%d branch fixtures failed verification' % len(failures))
    return results


def main():
    parser=argparse.ArgumentParser();parser.add_argument('manifest');parser.add_argument('--output')
    args=parser.parse_args();results=verify(args.manifest)
    if args.output:Path(args.output).write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
