"""Substitution and lifetime boundaries of the remaining maintenance stages."""
from types import SimpleNamespace
import sys

import pytest

from perfsage.vnext import engine
from perfsage.vnext.run_pipeline import DeepQueryPlan
from perfsage import provider_loading










def test_file_provider_keeps_lazy_sibling_imports_and_registers_before_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'path', list(sys.path))
    # Ensure pytest restores both the previous file registration and test sibling.
    monkeypatch.setitem(sys.modules, '_perfsage_user_provider', None)
    monkeypatch.setitem(sys.modules, 'perfsage_contract_sibling', None)
    sys.modules.pop('perfsage_contract_sibling')
    (tmp_path / 'perfsage_contract_sibling.py').write_text('value = 42\n', encoding='utf-8')
    path = tmp_path / 'adapter.py'
    path.write_text(
        'import sys\nassert sys.modules[__name__] is not None\n'
        'class Provider:\n'
        '    def query(self):\n'
        '        from perfsage_contract_sibling import value\n'
        '        return value\n'
        'def create_provider(): return Provider()\n', encoding='utf-8')
    module = provider_loading.load_provider_file(path, lambda error: pytest.fail(error))
    provider = provider_loading.create_provider(module, lambda error: pytest.fail(error))
    assert sys.path[0] == str(tmp_path.resolve())
    assert sys.modules['_perfsage_user_provider'] is module
    assert provider.query() == 42


def test_failed_file_execution_preserves_existing_import_lifetime(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'path', list(sys.path))
    monkeypatch.setitem(sys.modules, '_perfsage_user_provider', None)
    path = tmp_path / 'failure.py'
    path.write_text('marker = 1\nraise RuntimeError("provider execution failed")\n', encoding='utf-8')
    with pytest.raises(RuntimeError, match='provider execution failed'):
        provider_loading.load_provider_file(path, lambda error: pytest.fail(error))
    assert sys.path[0] == str(tmp_path.resolve())
    assert sys.modules['_perfsage_user_provider'].marker == 1
