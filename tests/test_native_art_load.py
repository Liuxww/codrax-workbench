"""Raw ftrace through the production frame, comparison and operation kernels."""
import pytest

from perfsage import native_unit
from test_native_frame_difference import pair
from test_native_load_groups import projected
from test_native_parallel_1_sources_scopes import _config


def scan(path, platform, start=1_000_000_000, end=1_080_000_000):
    return native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='s', path=str(path), platform=platform, format='text_ftrace', side='target'),
        configuration=dict(_config(), frame_platform=platform), thread_id=100, start_ns=start, end_ns=end,
        operation_context_only=True, operation_evidence=True, operation_wait_evidence=True))


@pytest.mark.parametrize('platform', ['guest', 'aosp'])
def test_art_nested_families_partition_cpu_before_ranking(tmp_path, platform):
    def spec(duration, scale, suffix):
        def interval(a, b, name):
            return 1.002+a*scale, 1.002+b*scale, name
        return dict(platform=platform, duration=duration, work=[
            interval(0, 50, 'OpenDexFilesFromOat(/data/app/'+suffix+'.apk)'),
            interval(1, 6, 'VerifyClassLoaderContextMatch'),
            interval(7, 18, 'AppImage:Loading'),
            interval(8, 17, 'AppImage:Updating'),
            interval(19, 40, 'VerifyClass com.example.'+suffix),
            interval(20, 31, 'Lcom/app/'+suffix+';'),
            interval(21, 26, 'LX/07;'),
            interval(32, 34, 'La;'),
            interval(41, 44, 'OtherWork')])
    result, finding = pair(tmp_path, spec(.08, .001, 'Target'), spec(.04, .0005, 'Base'))
    book = finding['frame_attribution']
    groups = {r['load_family']: r for r in book['functions'] if r.get('load_family')}
    expected = dict(art_class_definition=13000, art_class_verification=8000,
                    art_dex=15000, art_app_image=11000)
    assert {k: v['running_us'] for k, v in groups.items()} == expected
    assert sum(expected.values()) + next(f['load_us'] for f in book['functions']
                                         if f['name']=='OtherWork') == 50000
    assert sum(book['totals_us'].values()) == book['duration_us']
    spans = sorted(span for r in groups.values() for span in r['execution_windows_us'])
    assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))
    assert {m['name']: m['running_us'] for m in groups['art_class_definition']['load_members']} == {
        'Lcom/app/Target;': 6000, 'LX/07;': 5000, 'La;': 2000}
    changes = {r['load_family']: r for r in finding['frame_attribution_difference']['function_changes']
               if r.get('load_family')}
    single, paired = projected(result)
    for family, us in expected.items():
        row, delta = groups[family], changes[family]
        assert 'load_parts' not in row and 'load_parts' not in delta
        assert row['calls'] == len(set(row['execution_call_indices']))
        assert sum(m['load_us'] for m in row['load_members']) == row['load_us'] == us
        assert (delta['target_us'], delta['baseline_us'], delta['delta_us']) == (us, us//2, us//2)
        assert single['高负载·'+row['load_label']] == us
        assert paired['高负载·'+row['load_label']+'负载增加'] == us//2
    art = scan(tmp_path/'target.ftrace', platform)['operation_art_observations']
    assert art['mechanism_exclusive_running_ns'] == {k: v*1000 for k, v in expected.items()}
    assert art['class_descriptor_exclusive_running_ns'] == 13_000_000
    clipped = scan(tmp_path/'target.ftrace', platform, 1_024_000_000, 1_030_000_000)
    assert clipped['operation_art_observations']['mechanism_exclusive_running_ns'] == {
        'art_class_definition': 6_000_000}


@pytest.mark.parametrize('family,names', [
    ('art_class_definition', ['L30/x$2;', 'Lkotlinx/model/Foo;', 'Lxw;', 'Lorg/a/B;',
        'ClassLinker::DefineClass', 'art::ClassLinker::LinkClass()', 'ClassLinker::LoadClass',
        'ClassLinker::LoadSuperAndInterfaces']),
    ('art_class_verification', ['VerifyClass zt', 'ClassLinker::VerifyClass',
        'ClassVerifier::VerifyClass', 'MethodVerifier::VerifyMethod']),
    ('art_dex', ['Verify dex file foo', 'Extract dex file bar', 'VdexFile::OpenAtAddress /data/base',
        'RegisterDexFile file', 'DexChecksumUpToDate', 'HasDexFiles', 'CreateContextForClassLoader',
        'createClassloaderNamespace', 'initializeJavaContextClassLoader',
        'std::unique_ptr<const DexFile> art::OatDexFile::OpenDexFile(std::string *) const']),
    ('art_app_image', ['AppImage:Updating', 'AppImage:InternString', 'AppImage:UpdateClassLoaders',
        'AppImage:UpdateCodeItemAndNterp', 'Adding image space for location /data/x']),
])
def test_art_short_calls_across_names_and_stages(tmp_path, family, names):
    work = [(1.002+i*.003, 1.004+i*.003, n) for i,n in enumerate(names)]
    work.append((1.001, 1.0045, 'measure'))
    result, f = pair(tmp_path, dict(duration=.08, work=work), dict(duration=.04))
    row, = [r for r in f['frame_attribution']['functions'] if r.get('load_family')==family]
    assert row['calls']==len(names)
    assert {m['name'] for m in row['load_members']} == set(names)
    assert sum(row['stage_load_us'].values()) == row['load_us'] == len(names)*2000
    assert projected(result)[0]['高负载·'+row['load_label']] == row['load_us']


def test_art_steps_require_their_own_runtime_parent(tmp_path):
    work = [(1.001, 1.040, 'OpenDexFilesFromOat(/data/base.apk)'),
            (1.002, 1.008, 'Status'), (1.003, 1.006, 'Open oat file /data/base.odex'),
            (1.009, 1.028, 'AppImage:Loading'), (1.010, 1.025, 'MapImageFile'),
            (1.011, 1.022, 'LZ4 decompress block'), (1.012, 1.015, 'Business'),
            (1.029, 1.035, 'Open dex file from RAM /data/base.apk'),
            (1.030, 1.033, 'Dex file open from Zip Archive /data/base.apk'),
            (1.042, 1.048, 'LZ4 decompress block'), (1.050, 1.060, 'Status')]
    _, f = pair(tmp_path, dict(duration=.08, work=work), dict(duration=.04))
    rows = {r['name']: r for r in f['frame_attribution']['functions']}
    assert rows['art_app_image']['running_us'] == 16000
    assert rows['art_dex']['running_us'] == 20000
    assert rows['Business']['running_us'] == 3000
    ordinary, = [r for r in rows.values() if r['raw_name']=='LZ4 decompress block']
    assert 'load_family' not in ordinary and ordinary['running_us'] == 6000
    assert rows['Status']['running_us'] == 10000
    assert scan(tmp_path/'target.ftrace', 'aosp')['operation_art_observations'][
        'mechanism_exclusive_running_ns'] == {'art_app_image':16_000_000, 'art_dex':20_000_000}


@pytest.mark.parametrize('platform', ['harmony', 'aosp', 'guest'])
def test_exclude_non_art_and_foreign_markers(tmp_path, platform):
    names = ['Lfoo//X;', 'Lfoo.bar;', 'Lfoo;->run()', 'VerifyClassLoaderContextMatchExtra',
             'JIT compiling void example.<clinit>()', 'FailedToOpenDexFilesFromApk',
             'ClassLinker::LoadClassMembers', 'monitor contention with owner VerifyClass A']
    if platform=='harmony':
        names.extend(['Lcom/example/A;', 'VerifyClass A', 'AppImage:Loading', 'RegisterDexFile foo'])
    work = [(1.002+i*.003, 1.004+i*.003, n) for i,n in enumerate(names)]
    points = [(1.04, 'print: B|210|Lcom/foreign/X;'), (1.05, 'print: E')]
    _, f = pair(tmp_path, dict(platform=platform, duration=.08, work=work, points=points),
                dict(platform=platform, duration=.04))
    assert not any(row.get('load_family','').startswith('art_') for row in f['frame_attribution']['functions'])
    assert not scan(tmp_path/'target.ftrace',platform).get('operation_art_observations',{}).get(
        'mechanism_exclusive_running_ns')
