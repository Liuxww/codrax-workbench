"""Current research inputs and build entry points must name delivered files."""
import json
from pathlib import Path


ROOT=Path(__file__).resolve().parents[1]


def test_current_research_assignments_reference_existing_local_files():
    assignments=[]
    for path in (ROOT/'docs/architecture-v1').glob('*.json'):
        value=json.loads(path.read_text(encoding='utf-8-sig'))
        if value.get('schema')!='codrax-research-assignment/1':
            continue
        assignments.append(path)
        for key in ('required_local_files','provide_files'):
            for relative in value.get(key,[]):
                assert (ROOT/relative).is_file(), (path.name,key,relative)
    assert assignments


def test_obsolete_partial_build_entry_and_object_are_not_shipped_as_sources():
    assert not (ROOT/'native/CMakeLists.txt').exists()
    assert not (ROOT/'clang_wrapper.obj').exists()
    assert (ROOT/'src/perfsage/vnext/build_native.py').is_file()
    assert (ROOT/'src/perfsage/evolution/runtime.py').is_file()
    assert (ROOT/'src/perfsage/analysis/public_lifecycle.py').is_file()
