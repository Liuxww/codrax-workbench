import json

from perfsage.vnext import engine


def _config_layout(tmp_path, monkeypatch):
    module = tmp_path / 'src' / 'perfsage' / 'vnext' / 'engine.py'
    module.parent.mkdir(parents=True)
    monkeypatch.setattr(engine, '__file__', str(module))
    packaged = module.with_name('default_config.json')
    packaged.write_text(json.dumps({'thresholds': {
        'low_priority_threshold': None, 'low_priority_min_duration_ms': 1.0}}),
        encoding='utf-8')
    repository = tmp_path / 'config' / 'vnext' / 'default.json'
    repository.parent.mkdir(parents=True)
    return repository


def test_source_checkout_reads_editable_defaults(tmp_path, monkeypatch):
    repository = _config_layout(tmp_path, monkeypatch)
    repository.write_text(json.dumps({'thresholds': {'low_priority_threshold': 50}}),
                          encoding='utf-8')
    assert engine._configuration()['thresholds']['low_priority_threshold'] == 50
    repository.write_text(json.dumps({'thresholds': {'low_priority_threshold': 60}}),
                          encoding='utf-8')
    assert engine._configuration()['thresholds']['low_priority_threshold'] == 60
    assert engine._configuration()['thresholds']['low_priority_min_duration_ms'] == 1.0


def test_recursive_overrides_keep_unmodified_nested_defaults(tmp_path, monkeypatch):
    repository=_config_layout(tmp_path,monkeypatch)
    packaged=tmp_path/'src/perfsage/vnext/default_config.json'
    packaged.write_text(json.dumps({'present_fence':{'adapter':{'event_names':['original'],
        'display_field':'display_id'}}}),encoding='utf-8')
    repository.write_text(json.dumps({'present_fence':{'adapter':{'event_names':['custom']}}}),encoding='utf-8')
    override=tmp_path/'override.json'
    override.write_text(json.dumps({'present_fence':{'period_tolerance':0.2}}),encoding='utf-8')
    assert engine._configuration(override)['present_fence']=={
        'period_tolerance':0.2,'adapter':{'event_names':['custom'],'display_field':'display_id'}}


def test_installed_package_uses_bundled_defaults(tmp_path, monkeypatch):
    _config_layout(tmp_path, monkeypatch)
    assert engine._configuration()['thresholds'] == {
        'low_priority_threshold': None, 'low_priority_min_duration_ms': 1.0}


def test_explicit_config_overrides_repository_defaults(tmp_path, monkeypatch):
    repository = _config_layout(tmp_path, monkeypatch)
    repository.write_text(json.dumps({'thresholds': {
        'low_priority_threshold': 50, 'low_priority_min_duration_ms': 2.0}}),
        encoding='utf-8')
    override = tmp_path / 'override.json'
    override.write_text(json.dumps({'thresholds': {'low_priority_threshold': 60}}),
                        encoding='utf-8')
    assert engine._configuration(override)['thresholds'] == {
        'low_priority_threshold': 60, 'low_priority_min_duration_ms': 2.0}
