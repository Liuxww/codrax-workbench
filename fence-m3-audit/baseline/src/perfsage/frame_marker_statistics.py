"""Frame-presence learning, independent of matching and raw Trace storage."""
from collections import Counter, defaultdict
import hashlib
import json
import math
import sqlite3
from pathlib import Path
import os


def default_statistics_path():
    return os.environ.get('PERFSAGE_FRAME_MARKER_STATS', str(Path(__file__).resolve().parents[2] / 'runtime' / 'frame-marker-statistics.sqlite'))


def population(frames):
    groups = defaultdict(dict)
    for frame in frames:
        app = str(frame.get('app_name') or frame.get('process_name') or '')
        for role, field in (('main', '_behavior_profile'), ('render', '_render_behavior_profile')):
            if field not in frame:
                continue
            names = sorted(set(frame[field]))
            identity = (frame.get('trace_path_id'), frame.get('thread_id'), frame.get('_vnext_start_ns', frame['kernel_time']))
            groups[(app, role)][identity] = names
    return groups


class FrameMarkerStatistics:
    def __init__(self, path):
        self.path = Path(path)

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(self.path), timeout=30)
        con.execute('CREATE TABLE IF NOT EXISTS batches (digest TEXT PRIMARY KEY)')
        con.execute('CREATE TABLE IF NOT EXISTS counts (app TEXT, role TEXT, name TEXT, n INTEGER, PRIMARY KEY(app,role,name))')
        return con

    def snapshot(self, frames):
        result = {}
        with self.connect() as con:
            for app, role in population(frames):
                result[(app, role)] = dict(con.execute('SELECT name,n FROM counts WHERE app=? AND role=?', (app, role)))
        return result

    def observe(self, frames):
        # Hash compact facts, not paths/task IDs: retries do not teach twice.
        prepared = []
        for (app, role), rows in population(frames).items():
            values = sorted(rows.values())
            digest = hashlib.sha256(json.dumps([app, role, values], ensure_ascii=False).encode('utf-8')).hexdigest()
            counts = Counter(name for names in values for name in names)
            counts[''] = len(values)
            prepared.append((digest, app, role, counts))
        with self.connect() as con:
            for digest, app, role, counts in prepared:
                if not con.execute('INSERT OR IGNORE INTO batches VALUES (?)', (digest,)).rowcount:
                    continue
                con.executemany('INSERT INTO counts VALUES (?,?,?,?) ON CONFLICT(app,role,name) DO UPDATE SET n=n+excluded.n',
                                [(app, role, name, n) for name, n in counts.items()])

    def snapshot_applications(self, applications=None):
        """Read learned counts without creating a database or taking a write lock."""
        if applications is None:return self.snapshot_for_matching()[0]
        if not self.path.is_file():return {}
        result={}
        try:
            with sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=5) as con:
                for app in sorted(set(applications)):
                    for role in ('main','render'):
                        result[(app,role)]=dict(con.execute('SELECT name,n FROM counts WHERE app=? AND role=?',(app,role)))
        except sqlite3.Error:
            return {}
        return result

    def snapshot_for_matching(self):
        """Read counts and observed batches from one consistent SQLite snapshot."""
        if not self.path.is_file():return {},[]
        try:
            with sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=5) as con:
                con.execute('BEGIN')
                result={}
                for app,role,name,count in con.execute('SELECT app,role,name,n FROM counts ORDER BY app,role,name'):
                    result.setdefault((app,role),{})[name]=count
                batches=[row[0] for row in con.execute('SELECT digest FROM batches ORDER BY digest')]
                return result,batches
        except sqlite3.Error:return {},[]


def rarity_weights(frames, history):
    result = {}
    for key, rows in population(frames).items():
        local = Counter(name for names in rows.values() for name in names)
        old = history.get(key, {})
        n, hn = len(rows), old.get('', 0)
        weights = {}
        for name, count in local.items():
            prevalence = count / max(1, n)
            # History becomes authoritative only after enough independent frames.
            historical = old.get(name, 0) / max(1, hn)
            p = max(prevalence, historical if hn >= 32 else 0)
            weights[name] = 0 if n >= 8 and p >= .8 or hn >= 32 and historical >= .8 else min(1, math.log((n+1)/(count+1))/math.log(max(2,n+1)) + .15)
        result[key] = weights
    return result
