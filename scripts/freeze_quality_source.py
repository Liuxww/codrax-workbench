"""Copy public source/fixtures for a regression isolated from concurrent edits."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
DIRECTORIES = ('src', 'static', 'templates', 'tests', 'scripts', 'native', 'docs',
               'examples', 'config', 'build', 'evaluation', 'contracts', 'resources', 'data')
FILES = ('pyproject.toml', 'MANIFEST.in', 'README.md', 'AGENTS.md', 'conftest.py',
         'sample_report_data.json')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    output = Path(parser.parse_args().output).resolve()
    if output.exists():
        raise SystemExit('Use a fresh directory; an existing acceptance source is immutable.')
    output.mkdir(parents=True)
    for name in DIRECTORIES:
        if (ROOT/name).is_dir():
            shutil.copytree(ROOT/name, output/name, ignore=shutil.ignore_patterns(
                '__pycache__', '*.pyc', '*.local.json'))
    for name in FILES:
        if (ROOT/name).is_file():
            shutil.copy2(ROOT/name, output/name)
    manifest = {str(path.relative_to(output)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in output.rglob('*') if path.is_file()}
    (output/'source-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
    print(str(output))


if __name__ == '__main__':
    main()
