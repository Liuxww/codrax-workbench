"""Print bounded semantic differences without changing either reference file."""
import json
import sys


def differences(a,b,path=''):
    if type(a) is not type(b):yield path,a,b
    elif isinstance(a,dict):
        for key in sorted(set(a)|set(b)):
            yield from differences(a.get(key),b.get(key),path+'/'+str(key))
    elif isinstance(a,list):
        if len(a)!=len(b):yield path+'/length',len(a),len(b)
        for i,(x,y) in enumerate(zip(a,b)):yield from differences(x,y,path+'/'+str(i))
    elif a!=b:yield path,a,b


if __name__=='__main__':
    with open(sys.argv[1],encoding='utf8') as source:a=json.load(source)
    with open(sys.argv[2],encoding='utf8') as source:b=json.load(source)
    rows=list(differences(a,b));print('Differences:',len(rows))
    for path,old,new in rows[:80]:
        print(path);print(' reference:',str(old)[:500]);print(' actual:   ',str(new)[:500])
