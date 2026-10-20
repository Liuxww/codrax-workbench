"""Task-local smoke runner: link/run selected native smoke tests against the
same verified production objects the full build uses.

The production source list, compile flags and per-file sha256 are taken from the
previous verified build manifest (tmp/m2-candidate/perfsage_vnext.dll.build.json),
not retyped here. Objects are resolved through NativeBuild's dependency-hash
cache with reuse=True, so a cache hit is byte identity with the full build.

This never edits ACLs, owners or security settings and never writes into tmp/:
outputs stay in fence-m2-native-check/.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["PYTHONPATH"] = str(ROOT / "tmp" / "testdeps") + os.pathsep + str(ROOT / "src")

from perfsage.vnext.native_build_cache import NativeBuild
from perfsage.vnext.build_native import _windows_build_environment

MANIFEST = ROOT / "tmp" / "m2-candidate" / "perfsage_vnext.dll.build.json"
CACHE = ROOT / "accessor-build" / "native-objects"
OUTPUT = ROOT / "fence-m2-native-check"
NATIVE = ROOT / "native"


def main(names):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    sources = [Path(path) for path in manifest["sources"] if path.endswith(".cpp")]
    mismatched = [path.name for path in sources
                  if path.is_file() and __import__("hashlib").sha256(path.read_bytes()).hexdigest()
                  != manifest["sources"][str(path.resolve())]]
    print("production_sources=%d mismatched=%s" % (len(sources), mismatched), flush=True)
    compiler = Path(manifest["compiler"])
    flags = [part for part in manifest["flags"] if part != "-shared"]
    env = _windows_build_environment(dict(os.environ))
    if compiler.is_file():
        env["PATH"] = str(compiler.resolve().parent) + os.pathsep + env.get("PATH", "")
    builder = NativeBuild(CACHE, compiler, env, jobs=8, reuse=True, is_msvc=False)
    tool = str(builder.compiler)
    try:
        production = builder.objects(sources, flags)
        print("production_objects cache_hits=%d compiled=%d"
              % (builder.stats["cache_hits"], builder.stats["compiled"]), flush=True)
        test_flags = [tool, "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
                      "-UNDEBUG", "-I" + str(NATIVE)]
        test_sources = [ROOT / name if name.endswith(".cpp") else ROOT / "tests" / (name + ".cpp")
                        for name in names]
        test_objects = builder.objects(test_sources, test_flags)
        status = 0
        for name, test_object in zip(names, test_objects):
            target = OUTPUT / (Path(name).stem + ".exe")
            builder.run([tool, str(test_object)] + [str(item) for item in production]
                        + ["-o", str(target)])
            import subprocess
            code = subprocess.run([str(target)], cwd=str(ROOT)).returncode
            print("SMOKE %s exit=%d" % (name, code), flush=True)
            if code:
                status = code
                break
        return status
    finally:
        builder.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
