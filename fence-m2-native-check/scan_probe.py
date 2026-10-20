import hashlib, sqlite3, sys, tempfile
from pathlib import Path

sys.path.insert(0, 'tests')
sys.path.insert(0, 'src')

from perfsage.vnext.native_preview_projection import project_previews
from test_native_presentation import database as frame_timeline_database
from test_native_presentation_ledger_m2 import analyze, analyze_database, ledger_of

tmp = Path(tempfile.mkdtemp(prefix='perfsage-scan-'))
path = frame_timeline_database(tmp / 'perfetto.db')
with sqlite3.connect(path) as db:
    db.executemany(
        'INSERT INTO actual_frame_timeline_slice VALUES(?,?,?,?,?,?,?,?,?,?,?)',
        [(200 + index, 0 if index < 150 else 1200000000, 10000000, 1, 1000 + index,
          99, 'bulk-%d' % index, 'On-time Present', 1, 'Valid Prediction', 'None')
         for index in range(300)])
    db.execute('UPDATE expected_frame_timeline_slice SET ts=900000000,dur=200000000 WHERE id=50')
windows, _ = analyze_database(tmp, path=path)
ledger = ledger_of(windows[0])
print('FT scan', ledger['scan']['frame_timeline'], 'rows', len(ledger['frame_timeline']))
window, _ = analyze(tmp / 'commit', 1060, 1080, ledger_mode='diagnose', extra_cycles=200)
ledger = ledger_of(window)
print('commit scan', ledger['scan']['commit'], 'commits', len(ledger['commits']))

from test_native_parallel_1_sources_scopes import FACT_TRACE, _execute, _source

adapter = dict(event_names=['fence_signal'], display_field='display_id', layer_field='layer_id',
               sequence_field='active_sequence', slot_field='slot_index',
               refresh_hz_field='refresh_hz', virtual_field='virtual_display',
               assume_continuous=False)
source = _source('direct', FACT_TRACE, platform='all', present_fence_adapter=adapter)
row = dict(row=2, source_id='direct', kind='fence-gap', start_ms=0, end_ms=100000,
           platform='aosp', thread_id=100, refresh_hz=60, application_name='com.example.app')
analysis = _execute(tmp / 'signals', [source], kind='fence-gap', rows=[row],
                    ledger_mode='diagnose', present_adapter=adapter)
ledger = ledger_of(project_previews(analysis['analysis']['window_calculations'][0]))
print('signal scan', ledger['scan']['present_signals'], 'signals', len(ledger['display_signals']))
