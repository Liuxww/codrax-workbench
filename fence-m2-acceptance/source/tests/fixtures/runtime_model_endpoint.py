"""Deterministic transport fixture, not a model or performance analysis engine."""
import json
from pathlib import Path
import sys

request,output=sys.argv[1:3]
value=json.loads(Path(request).read_text(encoding='utf8'))
assert value['observation_id']=='frame'
assert Path(value['trace']['path']).read_bytes()==b'synthetic original'
if len(sys.argv)>3 and sys.argv[3]=='slow':
    import subprocess,time
    subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'])
    Path(request).with_name('entered').write_text('ready',encoding='utf8')
    time.sleep(60)
Path(output).write_text(json.dumps(dict(artifact_schema_version=1,status='unavailable',reason_code='fixture_no_claim')),encoding='utf8')
