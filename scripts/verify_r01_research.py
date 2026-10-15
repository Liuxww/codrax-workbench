"""Offline R01 proposal provenance check; no model, checkout or mutable HEAD."""
import argparse
import json
from pathlib import Path
import subprocess


def verify(directory,cache):
    paths={'aosp-base':'aosp-base.git','aosp-native':'aosp-native.git','oh-graphic':'graphic.git','oh-arkui':'arkui.git'}
    manifest=json.loads((directory/'source-manifest.json').read_text(encoding='utf8'))
    repositories={row['id']:row for row in manifest['repositories']}
    checked=0;failures=[];texts={}
    for identity,repo in repositories.items():
        local=cache/paths[identity]
        for file in repo['files']:
            spec=repo['resolved_commit']+':'+file['path']
            actual=subprocess.check_output(['git','-C',str(local),'rev-parse',spec],text=True).strip()
            if actual!=file['blob']:failures.append(dict(kind='blob_mismatch',repository=identity,path=file['path']))
            raw=subprocess.check_output(['git','-C',str(local),'show',spec])
            texts[(repo['resolved_commit'],file['path'])]=raw.decode('utf8').replace('\r\n','\n')
            checked+=1
    proposals=json.loads((directory/'mechanisms-addendum.json').read_text(encoding='utf8'))['proposals']
    evidence=0
    for proposal in proposals:
        for item in proposal.get('source_evidence') or []:
            excerpt=item.get('exact_excerpt','').replace('\r\n','\n')
            source=texts.get((item.get('commit'),item.get('path')))
            if not excerpt or source is None or excerpt not in source:
                failures.append(dict(kind='excerpt_not_literal',mechanism=proposal['mechanism_id'],evidence=item.get('evidence_id'),path=item.get('path')))
            evidence+=1
    return dict(files=checked,excerpts=evidence,failures=failures,
        note='Identity and literal excerpts only; not causal or device compatibility validation')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--research',type=Path,default=Path('luna-r01-render-presentation-followup'))
    parser.add_argument('--cache',type=Path,default=Path('outputs/public-code-baseline-20261015'))
    arguments=parser.parse_args()
    result=verify(arguments.research,arguments.cache)
    print(json.dumps(result,ensure_ascii=False))
    raise SystemExit(bool(result['failures']))
