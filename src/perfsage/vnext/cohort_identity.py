"""Bounded candidate buckets: business labels and severity remain metadata."""


def cohort_scope(row):
    scope=row.get('scope') or {}
    source=str(row.get('source_id') or 'unknown')
    result={key:scope[key] for key in ('platform','application','process_role','thread_role')
            if scope.get(key) not in (None,'')}
    if not result.get('platform'):result['platform']='unknown-source:'+source
    if not result.get('application'):result['application']='unknown-source:'+source
    if row.get('metric_definition_id'):result['metric_definition_id']=row['metric_definition_id']
    return tuple(sorted((key,str(value)) for key,value in result.items()))


def business_labels(rows):
    return {key:sorted({str((row.get('scope') or {}).get(key)) for row in rows
                       if (row.get('scope') or {}).get(key) not in (None,'')})
            for key in ('operation','operation_id','test_case','point_id')}
