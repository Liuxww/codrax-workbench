"""Small, report-ready startup results; full facts live in the Trace cache."""
import hashlib
import json


def feature_path_keys(row):
    if 'feature_path_keys' in row:
        return set(row['feature_path_keys'])
    return {hashlib.sha256(json.dumps(f['path'],ensure_ascii=False,
                    separators=(',',':')).encode('utf-8')).hexdigest()
            for f in row.get('features', [])}


def compact_startup_result(result, trace_cache=None):
    """Do not mutate the analysis model or discard report-selected evidence.

    Keep the legacy SVG fallback when there is no selected Trace view. Results
    remain independently renderable; cache availability is only needed to
    rebuild charts or rerun analysis, not to read conclusions.
    """
    output=dict(result)
    output['result_storage']=dict(version=1,kind='report_ready',
        trace_cache=str(trace_cache) if trace_cache is not None else None,
        omitted_fields=['features','time_budget','slices','execution_tracks'])
    rows=[]
    for original in result.get('startups', []):
        row=dict(original)
        row['feature_path_keys']=sorted(feature_path_keys(row))
        row.pop('features',None)
        row.pop('time_budget',None)
        if row.get('trace_view'):
            row.pop('slices',None)
            row.pop('execution_tracks',None)
        rows.append(row)
    output['startups']=rows
    return output
