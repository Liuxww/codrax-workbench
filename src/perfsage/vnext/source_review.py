"""Fail-closed source evidence review for optimization candidates."""
import json
from pathlib import Path


def load_index(path):
    if not path:return None
    source=Path(path)
    payload=json.loads(source.read_text(encoding='utf-8'))
    symbols=payload.get('symbols',payload)
    if not isinstance(symbols,dict):
        raise ValueError('source index must contain a symbols object')
    return dict(path=str(source.resolve()),symbols=symbols)


def review(candidate,index):
    """Attach source evidence only for an exact, unique symbol mapping."""
    if not candidate:return candidate
    result=dict(candidate)
    if not index:
        result['source_status']='source_index_not_configured'
        result['recommendation_status']='evidence_only';return result
    symbol=str(result.get('object',{}).get('function') or '')
    matches=index['symbols'].get(symbol,[])
    if isinstance(matches,dict):matches=[matches]
    valid=[]
    for item in matches if isinstance(matches,list) else []:
        if not isinstance(item,dict) or not item.get('path'):continue
        line=item.get('line')
        if isinstance(line,bool) or not isinstance(line,int) or line<1:continue
        valid.append(dict(path=str(item['path']),line=line,signature=item.get('signature')))
    if len(valid)==1:
        result['source_status']='verified_unique_symbol'
        result['source_evidence']=valid[0]
        result['recommendation_status']='ready_for_review'
    elif valid:
        result['source_status']='ambiguous_symbol'
        result['source_candidates']=valid
        result['recommendation_status']='evidence_only'
    else:
        result['source_status']='symbol_not_found'
        result['recommendation_status']='evidence_only'
    return result
