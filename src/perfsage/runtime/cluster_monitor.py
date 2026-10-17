"""Read-only cluster projection and node-side heartbeat; never a task authority."""
import json
import logging
from threading import Event,Thread
import time


class ClusterMonitor:
    def __init__(self,repository,*,stale_seconds=45):
        self.repository=repository;self.stale_seconds=stale_seconds

    def snapshot(self,after='',limit=50):
        if not isinstance(after,str) or len(after)>256 or type(limit) is not int or not 1<=limit<=100:raise ValueError('invalid node page')
        now=self.repository.clock();cutoff=now-self.stale_seconds
        with self.repository.database.transaction() as db:
            summary=dict(db.execute('SELECT COUNT(*) AS total,COALESCE(SUM(n.workers),0) AS workers_total,'
                "COALESCE(SUM(CASE WHEN n.state='healthy' AND h.last_seen>=? THEN 1 ELSE 0 END),0) AS online,"
                "COALESCE(SUM(CASE WHEN n.state='quarantined' THEN 1 ELSE 0 END),0) AS quarantined "
                'FROM runtime_node n LEFT JOIN runtime_node_heartbeat h ON h.node_id=n.node_id',(cutoff,)).fetchone())
            nodes=db.execute('SELECT n.*,h.last_seen,h.metrics,COALESCE(g.workers_reserved,0) AS workers_reserved,'
                'COALESCE(g.memory_reserved,0) AS memory_reserved,COALESCE(g.storage_reserved,0) AS storage_reserved,'
                'COALESCE(g.hold_count,0) AS hold_count FROM runtime_node n LEFT JOIN runtime_node_heartbeat h ON h.node_id=n.node_id '
                'LEFT JOIN (SELECT node_id,SUM(workers) AS workers_reserved,SUM(memory_bytes) AS memory_reserved,'
                "SUM(storage_bytes) AS storage_reserved,COUNT(*) AS hold_count FROM runtime_grant WHERE state!='released' GROUP BY node_id) g "
                'ON g.node_id=n.node_id WHERE n.node_id>? ORDER BY n.node_id LIMIT ?',(after,limit+1)).fetchall()
            ids=[row['node_id'] for row in nodes[:limit]];work={identity:[] for identity in ids}
            if ids:
                rows=db.execute('SELECT * FROM (SELECT u.node_id,u.unit_id,u.task_id,u.descriptor,u.expires_at,g.workers,g.state,'
                    'ROW_NUMBER() OVER(PARTITION BY u.node_id ORDER BY u.unit_id) AS position FROM runtime_unit u '
                    "JOIN runtime_grant g ON g.grant_ref=u.grant_ref WHERE g.state!='released' AND u.node_id IN ("+
                    ','.join('?' for _ in ids)+')) ranked WHERE position<=8',tuple(ids)).fetchall()
                for row in rows:
                    work[row['node_id']].append(dict(unit_id=row['unit_id'],task_id=row['task_id'],
                        stage=json.loads(row['descriptor'])['stage'],workers=row['workers'],
                        lease_expired=row['expires_at'] is not None and row['expires_at']<=now))
        items=[]
        for row in nodes[:limit]:
            status=('quarantined' if row['state']=='quarantined' else 'unknown' if row['last_seen'] is None
                else 'offline' if row['last_seen']<cutoff else 'busy' if row['workers_reserved'] else 'idle')
            items.append(dict(node_id=row['node_id'],status=status,last_seen=row['last_seen'],
                workers_total=row['workers'],workers_reserved=row['workers_reserved'],memory_reserved=row['memory_reserved'],
                storage_reserved=row['storage_reserved'],hold_count=row['hold_count'],work=work[row['node_id']],
                metrics=json.loads(row['metrics']) if row['metrics'] else {}))
        return dict(configured=True,checked_at=now,summary=summary,items=items,next_cursor=items[-1]['node_id'] if len(nodes)>limit else None)

    def performance(self):
        now=self.repository.clock()
        with self.repository.database.transaction() as db:
            rows=db.execute('SELECT stage,COUNT(*) AS completed,AVG(CASE WHEN started_at IS NOT NULL AND finished_at>=started_at '
                'THEN finished_at-started_at ELSE NULL END) AS average_seconds FROM runtime_unit_timing '
                'WHERE finished_at>? AND finished_at<=? GROUP BY stage',(now-300,now)).fetchall()
            occupied=db.execute("SELECT COALESCE(SUM(workers),0) AS workers FROM runtime_grant WHERE state!='released'").fetchone()['workers']
            missing=db.execute('SELECT COUNT(*) AS count FROM runtime_commit c LEFT JOIN runtime_unit_timing t ON t.unit_id=c.unit_id '
                'WHERE t.finished_at IS NULL').fetchone()['count']
        return dict(window_seconds=300,workers_reserved=occupied,stages=[dict(row,per_minute=row['completed']/5) for row in rows],
            trace_per_hour=None,trace_reason='not_recorded',unrecorded_commits=missing)


class NodeHeartbeat:
    def __init__(self,repository,node_id,*,interval=10):
        if interval<=0:raise ValueError('heartbeat interval must be positive')
        self.repository=repository;self.node_id=node_id;self.interval=interval;self.stop=Event();self.thread=None

    def __enter__(self):
        def run():
            previous=None
            while not self.stop.is_set():
                try:
                    metrics={}
                    try:
                        import psutil
                        now=time.monotonic();net=psutil.net_io_counters();memory=psutil.virtual_memory()
                        cpu=psutil.cpu_percent()
                        metrics=dict(memory_used=memory.used,memory_total=memory.total,
                            cpu_percent=cpu if previous is not None else None)
                        if previous is not None and now>previous[0]:
                            metrics.update(network_rx_bps=max(0,net.bytes_recv-previous[1])/(now-previous[0]),
                                network_tx_bps=max(0,net.bytes_sent-previous[2])/(now-previous[0]))
                        previous=(now,net.bytes_recv,net.bytes_sent)
                    except Exception:previous=None
                    self.repository.heartbeat_node(self.node_id,metrics)
                except Exception:logging.getLogger(__name__).warning('node heartbeat unavailable: %s',self.node_id)
                self.stop.wait(self.interval)
        self.thread=Thread(target=run,name='cluster-node-heartbeat',daemon=True);self.thread.start();return self

    def __exit__(self,*args):
        self.stop.set();self.thread.join(timeout=5)


def from_environment():
    """Optional read-only attachment. Never initializes or migrates a database."""
    import os
    dsn=os.environ.get('PERFSAGE_CLUSTER_MONITOR_DSN')
    if not dsn:return None
    from .database import PostgreSQLDatabase
    from .repository import DurableTaskRepository
    def connection():
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(dsn,row_factory=dict_row,connect_timeout=3,
            options='-c statement_timeout=3000 -c default_transaction_read_only=on')
    return ClusterMonitor(DurableTaskRepository(PostgreSQLDatabase(connection)))
