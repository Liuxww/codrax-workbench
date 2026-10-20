import hashlib
import json
import re
from pathlib import Path

root = Path(r'F:\Pythonproject\PerfSage\fence-m2-acceptance')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def normalize(value):
    if isinstance(value, str):
        return re.sub(r'fence-parity-[A-Za-z0-9_]+', '<tmp>', value)
    if isinstance(value, list):
        return [normalize(item) for item in value]
    if isinstance(value, dict):
        return {key: normalize(item) for key, item in value.items()}
    return value


cases = {}
for case in ('fence', 'frame'):
    m2_path = root / f'parity-{case}-m2.json'
    m1_path = root / f'parity-{case}-m1.json'
    m2 = normalize(json.loads(m2_path.read_text(encoding='utf-8')))
    m1 = normalize(json.loads(m1_path.read_text(encoding='utf-8')))
    cases[case] = {
        'normalized_equal': m2 == m1,
        'm2_sha256': sha(m2_path),
        'm1_sha256': sha(m1_path),
        'normalized_m2_sha256': hashlib.sha256(
            json.dumps(m2, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
    }
summary = {
    'schema': 'fence-m2-default-off-parity/1',
    'm1_candidate2_dll_sha256': sha(root.parent / 'tmp/m1-candidate2/perfsage_vnext.dll'),
    'fence_snapshot_dll_sha256': sha(root / 'artifacts/perfsage_vnext.dll'),
    'cases': cases,
    'note': 'Business fields frame_decision/explanation_coverage/details/findings/decisions/'
            'window_calculations; only per-run temp directory strings normalized to <tmp>.',
}
(root / 'parity-summary.json').write_text(
    json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps(summary, indent=2))
