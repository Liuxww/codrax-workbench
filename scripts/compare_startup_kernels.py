"""Compare isolated startup outputs, retaining all analytical fields."""
import argparse
import json
from pathlib import Path


def differences(a,b,path=''):
    if type(a) is not type(b):yield path;return
    if isinstance(a,dict):
        for key in sorted(set(a)|set(b)):
            p=path+'/'+key
            if key not in a or key not in b:yield p
            else:yield from differences(a[key],b[key],p)
    elif isinstance(a,list):
        if len(a)!=len(b):yield path+'/length'
        for index,(x,y) in enumerate(zip(a,b)):yield from differences(x,y,path+'/'+str(index))
    elif a!=b:yield path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference',type=Path);parser.add_argument('candidate',type=Path)
    args=parser.parse_args()
    a=json.loads(args.reference.read_text(encoding='utf8'))
    b=json.loads(args.candidate.read_text(encoding='utf8'))
    paths=list(differences(a,b))
    print(json.dumps(dict(equal=not paths,differences=paths[:100],difference_count=len(paths)),indent=2))


if __name__=='__main__':main()
