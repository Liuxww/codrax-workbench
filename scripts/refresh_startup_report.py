"""Re-render saved startup facts without reparsing traces or altering findings."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.startup_report import render_startup_report
from perfsage.report_recovery import atomic_text


def refresh(result_path,output=None,manifest_path=None):
    result_path=Path(result_path)
    result=json.loads(result_path.read_text(encoding='utf-8'))
    if manifest_path:
        manifest=json.loads(Path(manifest_path).read_text(encoding='utf-8'))
        samples={str(Path(s['path']).resolve()):s for s in manifest['samples']}
        for row in result['startups']:
            sample=samples.get(str(Path(row['trace_path']).resolve()))
            if sample:
                row['sample_provenance']=dict(timestamp_modified=sample['scale']!=1 or any(sample['added_work_ms']),
                    iteration=sample['iteration'])
    target=Path(output) if output else result_path.with_name('report.html')
    atomic_text(target,render_startup_report(result))
    print('Report:',target.resolve())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result')
    parser.add_argument('--output')
    parser.add_argument('--manifest')
    args=parser.parse_args()
    refresh(args.result,args.output,args.manifest)


if __name__=='__main__':main()
