"""Check portable source integrity and the host-built native boundary."""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path, PurePosixPath
import platform
import sys

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-only', action='store_true')
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        parser.error('Python >=3.10 is required')
    manifest = json.loads((ROOT / 'source-manifest.json').read_text('utf-8'))
    for name, expected in manifest.items():
        if '\\' in name:
            raise ValueError('non-portable manifest path: ' + name)
        path = (ROOT / Path(*PurePosixPath(name).parts)).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file():
            raise ValueError('source missing or outside package: ' + name)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('source digest mismatch: ' + name)
    output = dict(source_files=len(manifest), source_integrity='passed',
                  platform=platform.system(), machine=platform.machine(), python=platform.python_version())
    if not args.source_only:
        if sys.platform != 'linux':
            raise RuntimeError('native installation check must run on Linux')
        import openpyxl
        path = ROOT / 'lib/codrax_matching.so'
        receipt = json.loads(path.with_suffix('.so.build.json').read_text('utf-8'))
        if hashlib.sha256(path.read_bytes()).hexdigest() != receipt['artifact_sha256']:
            raise ValueError('native artifact does not match its build receipt')
        library = ctypes.CDLL(str(path))
        abi = library.perfsage_analysis_unit_abi
        abi.argtypes = ()
        abi.restype = ctypes.c_int
        if abi() != 1:
            raise RuntimeError('native ABI mismatch')
        for symbol in ('perfsage_execute_analysis_unit', 'perfsage_analysis_unit_result_free'):
            getattr(library, symbol)
        text_abi = library.perfsage_sys_text_export_abi
        text_abi.argtypes = (); text_abi.restype = ctypes.c_int
        if text_abi() != 1:
            raise RuntimeError('native SYS text export ABI mismatch')
        getattr(library, 'perfsage_sys_export_text')
        output.update(native_load='passed', native_abi=1, sys_text_export_abi=1, openpyxl=openpyxl.__version__,
                      operation_adapter_present=(ROOT / 'local_tools/scope_catalog.py').is_file())
    print(json.dumps(output, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, ImportError, AttributeError) as error:
        sys.exit('installation check failed: ' + str(error))
