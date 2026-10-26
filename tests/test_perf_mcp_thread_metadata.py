"""Exercise the actual adapter SQL with Node's read-only SQLite implementation."""
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess

import pytest


def run_lookup(tmp_path,tid,*,missing_table=False,outside=False):
    node=shutil.which('node') or r'G:\codrax_test\mcp\runtime\node.exe'
    if not Path(node).is_file():pytest.skip('Node runtime unavailable')
    database=tmp_path/'source.db'
    with sqlite3.connect(database) as connection:
        connection.execute('CREATE TABLE process(id INTEGER,pid INTEGER,name TEXT)')
        if not missing_table:
            connection.execute('CREATE TABLE thread(id INTEGER,tid INTEGER,name TEXT,ipid INTEGER,start_ts INTEGER,end_ts INTEGER)')
            connection.execute('INSERT INTO process VALUES(1,15255,?)',('\twei.hmos.photos',))
            connection.execute('INSERT INTO thread VALUES(1,15255,?,1,9007199254740993,9007199254741993)',('\twei.hmos.photos',))
    original=hashlib.sha256(database.read_bytes()).hexdigest()
    source=(Path(__file__).parents[1]/'scripts/perf_mcp_stdio.mjs').read_text('utf-8')
    guard=source[source.index('function requireCachedDatabase('):source.index('async function prepareTrace(')]
    lookup=source[source.index('function threadIdentity('):source.index('for (const definition')]
    program='const path=require("node:path"); const {DatabaseSync}=require("node:sqlite");\n'
    program+='const cacheRoot='+json.dumps(str(tmp_path/'elsewhere' if outside else tmp_path))+';\n'+guard+lookup
    program+='try { console.log(JSON.stringify(threadIdentity('+json.dumps(str(database))+','+str(tid)+'),(_k,v)=>typeof v==="bigint"?v.toString():v)); } catch(e) { console.log(JSON.stringify({error:e.message})); }'
    result=subprocess.run([node,'-e',program],cwd=tmp_path,text=True,encoding='utf-8',capture_output=True,check=True)
    assert hashlib.sha256(database.read_bytes()).hexdigest()==original
    return json.loads(result.stdout)


def test_metadata_uses_os_tid_and_keeps_exact_nanoseconds_and_names(tmp_path):
    result=run_lookup(tmp_path,15255)
    assert result['status']=='ready' and not result['truncated']
    assert result['matches']==[dict(thread_row_id='1',os_tid='15255',thread_name='wei.hmos.photos',
        process_id='15255',process_name='wei.hmos.photos',start_ts='9007199254740993',end_ts='9007199254741993')]


def test_missing_thread_is_a_successful_empty_match(tmp_path):
    assert run_lookup(tmp_path,1234)['matches']==[]


def test_missing_table_is_not_misreported_as_thread_absence(tmp_path):
    assert 'no such table' in run_lookup(tmp_path,15255,missing_table=True)['error']


def test_metadata_rejects_database_outside_conversion_cache(tmp_path):
    assert 'Use the sqlite_path' in run_lookup(tmp_path,15255,outside=True)['error']
