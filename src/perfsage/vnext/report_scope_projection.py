"""Exact saved scope/enum projection; no scene inference from names or timings."""


def private_object_identities(result):
    """Preserve opaque IO identity before online display redacts file paths."""
    import hashlib
    def file_row(row):
        row=dict(row);path=row.get('file_path') or row.get('file') or row.get('path')
        if isinstance(path,str) and path:row['report_file_identity']=hashlib.sha256(path.encode('utf-8')).hexdigest()
        return row
    def hypothesis(value,depth=0):
        if not isinstance(value,dict) or depth>16:return value
        output=dict(value);io=value.get('io_detail')
        if isinstance(io,dict):
            output['io_detail']=file_row(io)
            if isinstance(io.get('other_files'),list):output['io_detail']['other_files']=[file_row(row) for row in io['other_files'] if isinstance(row,dict)]
        if isinstance(value.get('io_objects'),list):output['io_objects']=[file_row(row) for row in value['io_objects'] if isinstance(row,dict)]
        # Match saved_io_objects' cause depth: structural containers do not
        # consume a level before their root cause or observed IO is visited.
        for key in ('sleep_detail','root_cause','state_hypothesis','blocker_state_observation'):
            if isinstance(value.get(key),dict):output[key]=hypothesis(value[key],depth+(key in ('root_cause','state_hypothesis')))
        for key in ('merged_explanations','components'):
            if isinstance(value.get(key),list):output[key]=[hypothesis(row,depth+(key=='merged_explanations')) for row in value[key]]
        return output
    return dict(result,findings=[dict(row,hypotheses=[hypothesis(h) for h in row.get('hypotheses',[])]) for row in result.get('findings',[])])
