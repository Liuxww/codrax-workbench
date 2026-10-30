"""Assemble a copyable runtime directory from the host-built SDK."""
import argparse
import ctypes
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys


def assemble(root, output):
    root, output = Path(root).resolve(), Path(output).resolve()
    if output.exists():
        raise FileExistsError('output already exists; use a new directory: ' + str(output))
    if output == root or root.is_relative_to(output) or output.is_relative_to(root / 'src'):
        raise ValueError('output must not contain the source or be inside src')
    name = 'codrax_matching.dll' if sys.platform == 'win32' else 'codrax_matching.dylib' if sys.platform == 'darwin' else 'codrax_matching.so'
    library = root / 'lib' / name
    receipt = library.with_suffix(library.suffix + '.build.json')
    metadata = json.loads(receipt.read_text('utf-8'))
    if hashlib.sha256(library.read_bytes()).hexdigest() != metadata['artifact_sha256']:
        raise ValueError('native library digest mismatch')
    loaded = ctypes.CDLL(str(library))
    for symbol in ('perfsage_analysis_unit_abi', 'perfsage_sys_text_export_abi'):
        abi = getattr(loaded, symbol)
        abi.argtypes = (); abi.restype = ctypes.c_int
        if abi() != 1:
            raise RuntimeError('native ABI mismatch: ' + symbol)
    dependencies = {}
    for name in ('openpyxl', 'et_xmlfile'):
        spec = importlib.util.find_spec(name)
        if spec is None or not spec.submodule_search_locations:
            raise ImportError('runtime dependency missing: ' + name)
        dependencies[name] = Path(next(iter(spec.submodule_search_locations)))
    ignore = shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo', '*.egg-info')
    try:
        shutil.copytree(root / 'src', output / 'src', ignore=ignore)
        for name, source in dependencies.items():
            shutil.copytree(source, output / 'src' / name, ignore=ignore)
            # Retain installed distribution metadata, including dependency licenses.
            from importlib.metadata import distribution
            dist = distribution(name)
            for file in dist.files or ():
                if file.parts and file.parts[0].endswith('.dist-info'):
                    target = output / 'src' / file
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(dist.locate_file(file), target)
        (output / 'lib').mkdir()
        for source in (library, receipt):
            shutil.copyfile(source, output / 'lib' / source.name)
        notices = root / 'native' / 'boost' / 'LICENSE_1_0.txt'
        if notices.is_file():
            (output / 'licenses').mkdir()
            shutil.copyfile(notices, output / 'licenses' / 'boost-LICENSE_1_0.txt')
        shutil.copytree(root / 'local_tools', output / 'local_tools', ignore=ignore)
        for name in ('run.py', 'check_install.py', 'RUNTIME.md'):
            shutil.copyfile(root / name, output / ('README.md' if name == 'RUNTIME.md' else name))
        manifest = {f.relative_to(output).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
                    for f in sorted(output.rglob('*')) if f.is_file()}
        (output / 'source-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    except BaseException:
        if output.is_dir():
            shutil.rmtree(output)
        raise
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    print(assemble(Path(__file__).resolve().parent, args.output))
