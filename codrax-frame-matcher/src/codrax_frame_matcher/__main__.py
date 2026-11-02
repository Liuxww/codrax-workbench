import argparse
import json
from pathlib import Path
import sys

from .api import match_versions
from .workbook import read_janks


def main():
    if len(sys.argv)>1 and sys.argv[1]=='export-text':
        from .trace_text import main as export_main
        return export_main(sys.argv[2:])
    parser = argparse.ArgumentParser(description='codrax independent version frame matching')
    parser.add_argument('--input-excel', required=True, type=Path)
    parser.add_argument('--baseline-root', required=True, type=Path)
    parser.add_argument('--target-root', type=Path, required=True, help='selected shared version root containing Traces and named StepInfo files')
    parser.add_argument('--workers', type=int, default=1, help='maximum concurrent case/execution groups (1..64)')
    parser.add_argument('--work-dir', type=Path, help='parent for private temporary files; cleaned after return')
    parser.add_argument('--library-path', type=Path)
    parser.add_argument('--tool-dir', type=Path)
    parser.add_argument('--config-path', type=Path, help='existing analysis configuration JSON; objects merge with defaults')
    parser.add_argument('--frame-platform', choices=('auto', 'aosp', 'harmony'), default='auto')
    parser.add_argument('--tool-timeout-seconds', type=float, default=120)
    args = parser.parse_args()
    try:
        options = vars(args).copy()
        input_excel = options.pop('input_excel')
        frames = read_janks(input_excel, args.target_root)
        result = match_versions(target_frames=frames, **options)
    except (ValueError, OSError, RuntimeError) as error:
        parser.exit(2, 'frame matching failed: %s\n' % error)
    print(json.dumps({json.dumps(key, ensure_ascii=False, separators=(',', ':')): value
                      for key, value in result.items()}, ensure_ascii=False))


if __name__ == '__main__':
    main()
