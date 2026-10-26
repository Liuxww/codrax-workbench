// Identity projection only: SQLite supplies the saved-marker descendants.
// No root-cause selection, scheduling attribution or timing model lives here.
import { DatabaseSync } from 'node:sqlite';

export function boundEvents(sqlitePath, scope) {
  const database = new DatabaseSync(sqlitePath, { readOnly: true });
  try {
    const start = BigInt(scope.start_ns), end = BigInt(scope.end_ns);
    const roots = scope.event_roots;
    if (!Array.isArray(roots) || roots.length > 32 || end <= start) throw new Error('Invalid saved cause scope');
    const lookup = database.prepare('SELECT c.id,c.ts,c.dur FROM callstack c JOIN thread t ON c.callid=t.itid '
      + 'WHERE t.tid=? AND c.ts=? AND c.dur=? AND c.cookie IS NULL LIMIT 2');
    lookup.setReadBigInts(true);
    const bindings = [], unbound = [];
    for (const [index, root] of roots.entries()) {
      if (root.thread_id !== scope.thread_id) { unbound.push({ index, reason: 'cross_thread_not_bound' }); continue; }
      const rows = lookup.all(root.thread_id, BigInt(root.start_ns), BigInt(root.end_ns) - BigInt(root.start_ns));
      if (rows.length !== 1) { unbound.push({ index, reason: rows.length ? 'ambiguous' : 'not_found' }); continue; }
      if (rows[0].ts >= end || rows[0].ts + rows[0].dur <= start) { unbound.push({ index, reason: 'outside_frame' }); continue; }
      bindings.push({ index, event_id: 'e' + rows[0].id, start_ns: String(rows[0].ts), end_ns: String(rows[0].ts + rows[0].dur) });
    }
    const ids = [...new Set(bindings.map(row => BigInt(row.event_id.slice(1))))];
    let events = [], truncated = false;
    if (ids.length) {
      const statement = database.prepare('WITH RECURSIVE descendants(id) AS ('
        + 'SELECT id FROM callstack WHERE id IN (' + ids.map(() => '?').join(',') + ') UNION '
        + 'SELECT c.id FROM callstack c JOIN descendants p ON c.parent_id=p.id JOIN thread t ON c.callid=t.itid '
        + 'WHERE t.tid=? AND c.cookie IS NULL AND c.dur>0 AND c.ts<? AND c.ts+c.dur>? LIMIT 4097) '
        + 'SELECT c.id,c.parent_id,c.ts,c.dur,c.name FROM descendants d CROSS JOIN callstack c ON c.id=d.id LIMIT 49');
      statement.setReadBigInts(true);
      const rows = statement.all(...ids, scope.thread_id, end, start);
      truncated = rows.length > 48;
      events = rows.slice(0, 48).map(row => {
        const a = row.ts > start ? row.ts : start, b = row.ts + row.dur < end ? row.ts + row.dur : end;
        const name = new TextDecoder().decode(Buffer.from(row.name || '').subarray(0, 240), { stream: true });
        return { event_id: 'e' + row.id, parent_id: 'e' + row.parent_id, name,
          name_truncated: Buffer.byteLength(row.name || '') > 240,
          start_ns: String(row.ts), end_ns: String(row.ts + row.dur), wall_overlap_ns: String(b > a ? b - a : 0n) };
      });
    }
    return { schema: 'cause-event-evidence/1', scope: { cause_key: scope.cause_key, source_id: scope.source_id,
      observation_id: scope.observation_id, thread_id: scope.thread_id, start_ns: scope.start_ns, end_ns: scope.end_ns },
      bindings, unbound, events, truncated, coverage: truncated || unbound.length ? 'partial' : 'full',
      status: unbound.some(row => row.reason === 'ambiguous') ? 'conflict' : bindings.length ? 'ready' : 'insufficient',
      semantics: '只含已保存根因打点的唯一匹配及同线程同步子树；墙钟时间不是CPU时间，不表示跨线程因果，不改写原根因。' };
  } finally { database.close(); }
}
