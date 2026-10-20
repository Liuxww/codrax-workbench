import random
from concurrent.futures import ThreadPoolExecutor
from perfsage.native_text import LiteralReplacements
from perfsage.vnext.reconciliation import _sanitize_export,WINDOWS_PATH


def reference(text,rules):
    for pattern,token in rules:text=text.replace(pattern,token)
    return text


def test_ordered_replacements_include_overlaps_duplicates_and_generated_matches():
    rules=[('ab','x'),('x','ba'),('ba','b'),('a','z'),('a','again')]
    values=['ababa','ab','aaa','not matched','中文 ab 中文','\ud800ab','\x00ab']
    with LiteralReplacements(rules) as index:
        assert index.apply(values)==[reference(text,rules) for text in values]


def test_random_unicode_replacements_are_exact_and_shared_index_is_thread_safe():
    rng=random.Random(9713);alphabet='ab:/\\中Ω'
    for _ in range(100):
        rules=[(''.join(rng.choice(alphabet) for _ in range(rng.randrange(1,6))),
                ''.join(rng.choice(alphabet) for _ in range(rng.randrange(4)))) for i in range(15)]
        texts=[''.join(rng.choice(alphabet) for _ in range(80)) for i in range(10)]
        with LiteralReplacements(rules) as index:
            expected=[reference(text,rules) for text in texts]
            assert index.apply(texts)==expected
            with ThreadPoolExecutor(max_workers=2) as pool:
                assert all(value==expected for value in pool.map(lambda _:index.apply(texts),range(4)))


def test_empty_pattern_keeps_original_python_semantics():
    rules=[('','x'),('xx','y')]
    with LiteralReplacements(rules) as index:
        assert index.apply(['','ab'])==[reference(text,rules) for text in ('','ab')]


def test_optional_reference_backend_preserves_the_same_literals(monkeypatch):
    from perfsage import interval_ops
    monkeypatch.setattr(interval_ops,'native_library',lambda:None)
    rules=[('a/b','c'),('c','done')]
    with LiteralReplacements(rules) as index:
        assert index.handle is None and index.apply(['a/b a/b','nothing'])==['done done','nothing']


def test_owned_index_closes_once_and_survives_input_failure(monkeypatch):
    import pytest
    import perfsage.native_text as module
    bind=module._bind;freed=[]
    def record(library,name,signature):
        function=bind(library,name,signature)
        if name not in ('perfsage_text_replacements_free','perfsage_text_replacements_result_free'):return function
        def release(*args):freed.append(name);return function(*args)
        return release
    monkeypatch.setattr(module,'_bind',record)
    with LiteralReplacements([('a','b')]) as index:
        if index.handle is None:pytest.skip('native replacement index unavailable')
        with pytest.raises(TypeError):index.apply([object()])
        assert index.apply(['a'])==['b']
    index.close()
    assert freed.count('perfsage_text_replacements_free')==1
    assert freed.count('perfsage_text_replacements_result_free')==1


def test_result_buffers_are_released_when_projection_fails(monkeypatch):
    import pytest
    import perfsage.native_text as module
    bind=module._bind;freed=[]
    with LiteralReplacements([('a','b')]) as index:
        if index.handle is None:pytest.skip('native replacement index unavailable')
        def record(library,name,signature):
            function=bind(library,name,signature)
            if name=='perfsage_text_replacements_view':return lambda *a:2
            if name=='perfsage_text_replacements_result_free':
                def release(*args):freed.append(True);return function(*args)
                return release
            return function
        monkeypatch.setattr(module,'_bind',record)
        with pytest.raises(RuntimeError,match='invalid literal replacement result'):index.apply(['a'])
    assert freed==[True]


def test_export_clones_and_preserves_path_alias_priority_and_generic_redaction():
    paths={'F:\\data\\one.sys':'source-a','F:\\data':'directory','/data/中文.sys':'source-b'}
    rules=[]
    for path,identity in sorted(paths.items(),key=lambda item:-len(item[0])):
        rules.extend(((path,'source:'+identity),(path.replace('\\','/'),'source:'+identity)))
    texts=['F:\\data\\one.sys and F:/data/one.sys','/data/中文.sys',
           'unknown C:\\private\\trace.sys','decode task']*300
    data={'local_path':'secret','rows':[{'source_path':'secret','message':s,'n':i} for i,s in enumerate(texts)]}
    expected={'rows':[{'message':WINDOWS_PATH.sub('[redacted-local-path]',reference(s,rules)),'n':i} for i,s in enumerate(texts)]}
    assert _sanitize_export(data,paths)==expected
    assert data['local_path']=='secret' and data['rows'][0]['source_path']=='secret'
