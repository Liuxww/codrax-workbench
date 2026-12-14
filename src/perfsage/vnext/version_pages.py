"""Model windows over the saved version evidence. F and D keys never change across windows."""
import json
from collections import defaultdict

from .summary_llm import INPUT_BYTES, InvalidSummaryResponse


def byte_size(value):
    return len(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf8'))


def scoped_catalog(catalog, labels):
    operations=catalog.get('operations',{})
    subset={k:operations[k] for k in dict.fromkeys(labels) if k in operations}
    page=dict(operations=subset,coverage=catalog.get('coverage',{}))
    if stats:=catalog.get('problem_statistics'):
        scoped_stats={}
        for op in subset.values():
            groups=op.get('problem_groups',{})
            keys=[item['id'] for item in groups.get('sample',())]
            keys.extend(groups.get('additional_ids',()))
            scoped_stats.update((key,stats[key]) for key in keys if key in stats)
        page['problem_statistics']=scoped_stats
    if catalog.get('single_version'):
        return dict(page,single_version=True)
    ids={op['operation_id'] for op in subset.values()}
    account=catalog.get('execution_account',{})
    scoped={k:account[k] for k in ('original','remaining','comparable','unverified','platform_coverage') if k in account}
    scoped['comparable_operations']=[r for r in account.get('comparable_operations',()) if r['operation_id'] in ids]
    scoped['comparable_cases']=[r for r in account.get('comparable_cases',()) if ids.intersection(r.get('operations',()))]
    return dict(page,execution_account=scoped)


def planning_pages(context):
    """Keep operations together when possible. A single large operation can span pages."""
    limit=INPUT_BYTES*2//3
    if byte_size(context)<=limit:
        yield context
        return
    by_label=defaultdict(dict)
    for ref,entry in context['index'].items():
        by_label[entry['operation']][ref]=entry
    prior={g['operation']:g for g in context['prior']}
    catalog=context.get('catalog',{})
    page=dict(index={},prior=[])
    labels=[]
    size=0
    for label,entries in by_label.items():
        group=prior.get(label,{})
        overhead=byte_size(scoped_catalog(catalog,[label]))+64
        # Use compact sizes to split a long single-operation index in linear time.
        units=[(ref,row,byte_size(row)+len(ref)+6) for ref,row in entries.items()]
        units.extend((None,item,byte_size(item)+2) for item in group.get('findings',()))
        header={k:v for k,v in group.items() if k!='findings'}
        overhead+=byte_size(header)
        if labels and size+overhead+sum(u[2] for u in units)>limit:
            yield dict(page,catalog=scoped_catalog(catalog,labels))
            page,labels,size=dict(index={},prior=[]),[],0
        bucket=None
        for ref,value,cost in units:
            if cost+overhead>limit:
                raise InvalidSummaryResponse('version planning record exceeds page budget: '+str(ref or value['decision_key']))
            if size+cost+(overhead if bucket is None else 0)>limit:
                yield dict(page,catalog=scoped_catalog(catalog,labels))
                page,labels,size,bucket=dict(index={},prior=[]),[],0,None
            if bucket is None:
                labels.append(label)
                size+=overhead
                bucket=[]
                if group:
                    page['prior'].append(dict(header,findings=bucket))
            if ref is None:
                bucket.append(value)
            else:
                page['index'][ref]=value
            size+=cost
    if labels:
        yield dict(page,catalog=scoped_catalog(catalog,labels))


def decision_scope(item, facts):
    """Group only observations comparable to the lead, never a different wait or platform."""
    lead=facts[item['refs'][0]]
    dimensions=('kind','scope','function','metric','caliber','mechanism','platform','layer','thread_role')
    sides=defaultdict(list)
    for ref in item['refs']:
        fact=facts[ref]
        if fact.get('side') in ('target','baseline') and all(fact.get(k)==lead.get(k) for k in dimensions):
            sides[fact['side']].append(ref)
    if not sides:
        return {}
    return dict(primary={k:lead[k] for k in dimensions if k in lead},sides=dict(sides))


def decision_pages(findings, facts, limit):
    """One finding and all of its supports travel together. Share details within each page."""
    batch={}
    details={}
    size=0
    for key,item in findings.items():
        refs=dict.fromkeys(item['refs'])
        cost=byte_size(item)+len(key)+6
        sizes={r:byte_size(facts[r])+len(r)+6 for r in refs}
        if cost+sum(sizes.values())>limit:
            # A partial record must not count as reviewed. It stays unresolved.
            continue
        increment=cost+sum(n for r,n in sizes.items() if r not in details)
        if batch and (size+increment>limit or len(batch)>=32):
            yield batch,details
            batch,details,size={}, {},0
            increment=cost+sum(sizes.values())
        batch[key]=item
        details.update((r,facts[r]) for r in refs)
        size+=increment
    if batch:
        yield batch,details
