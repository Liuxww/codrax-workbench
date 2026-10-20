"""Execute the prepared G02-VERSION-CASES native chain.

This is the only entry that calls native code, and only with an explicit,
source-bound candidate supplied by the lead after the product tree is frozen::

    python tests/g02_external_version/run_chain.py \
        --candidate outputs/.../perfsage-<id>.dll \
        --build outputs/.../perfsage-<id>.dll.build.json \
        --output outputs/external-cooperation/G02-VERSION-CASES/chain-<id>

Without ``--candidate`` the run is reported as ``prepared_not_run`` and exits
with code 2.  Exit code 0 means every prepared group passed for that candidate;
1 means at least one group failed (the receipt keeps the failure evidence).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for entry in (str(HERE), str(ROOT / 'src')):
    if entry not in sys.path:
        sys.path.insert(0, entry)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path)
    parser.add_argument('--build', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)

    import guard
    freeze = guard.verify_freeze()
    drift = guard.source_drift(freeze)
    if not args.candidate:
        print(json.dumps({'status': 'prepared_not_run',
                          'reason': 'no explicit source-bound candidate supplied',
                          'suite_identity': guard.SUITE_IDENTITY,
                          'cases': len(json.loads((HERE / 'cases.json').read_text(encoding='utf-8'))['cases']),
                          'source_drift': drift,
                          'command': 'run_chain.py --candidate <fresh dll> --build <same .build.json> '
                                     '--output <new directory>'}, ensure_ascii=False))
        return 2
    os.environ['PERFSAGE_NATIVE_LIBRARY'] = str(Path(args.candidate).resolve())
    os.environ.pop('PERFSAGE_DISABLE_NATIVE', None)
    candidate = guard.bind_candidate(args.candidate, args.build, freeze)
    import native_chain
    receipt = native_chain.check(candidate, args.output)
    print(json.dumps({'status': 'executed', 'passed': receipt['passed'],
                      'failed': receipt['failed'], 'receipt': str(args.output / 'chain-receipt.json')},
                     ensure_ascii=False))
    return 0 if receipt['failed'] == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
