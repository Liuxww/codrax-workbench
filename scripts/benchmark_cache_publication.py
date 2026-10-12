"""Alternate old/new publication on real window facts without parsing Trace."""
import argparse
import ast
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage import stage_cache_vnext as module


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('analysis',type=Path)
    parser.add_argument('workspace',type=Path)
    args=parser.parse_args()
    if args.workspace.exists():parser.error('use a fresh benchmark directory')
    args.workspace.mkdir(parents=True)
    value=json.loads(args.analysis.read_text(encoding='utf8'))['findings']
    source=subprocess.check_output(['git','show','HEAD:src/perfsage/stage_cache_vnext.py'],cwd=str(ROOT)).decode('utf8')
    tree=ast.parse(source)
    body=next(node.body for node in tree.body if isinstance(node,ast.ClassDef) and node.name=='StageCache')
    functions=[node for node in body if isinstance(node,ast.FunctionDef)
               and node.name in ('_value_checksum','_prepare_store')]
    namespace=dict(module.__dict__)
    exec(compile(ast.Module(body=functions,type_ignores=[]),'<reference-cache>','exec'),namespace)
    Reference=type('Reference',(module.StageCache,),{node.name:namespace[node.name] for node in functions})
    original=Reference(args.workspace/'old.sqlite',inline_bytes=0)
    candidate=module.StageCache(args.workspace/'new.sqlite',inline_bytes=0)
    samples=[]
    for iteration,order in enumerate(((original,candidate),(candidate,original),(original,candidate))):
        results={}
        for cache in order:
            started=perf_counter();metadata=cache._prepare_store('facts',value)
            publish=perf_counter()-started
            started=perf_counter();checksum=cache._value_checksum(value)
            verify=perf_counter()-started
            assert metadata['checksum']==checksum
            results['old' if cache is original else 'new']=dict(publish_seconds=publish,
                verify_seconds=verify,checksum=checksum,bytes=metadata['uncompressed_bytes'])
        assert results['old']['checksum']==results['new']['checksum']
        assert results['old']['bytes']==results['new']['bytes']
        samples.append(results)
    print(json.dumps(samples))


if __name__=='__main__':main()
