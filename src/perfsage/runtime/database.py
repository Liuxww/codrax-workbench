"""Metadata transactions; neither adapter stores Trace columns or performs IO."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3


class SQLiteDatabase:
    dialect='sqlite'
    def __init__(self,path):
        self.path=Path(path).resolve();self.path.parent.mkdir(parents=True,exist_ok=True)

    @contextmanager
    def transaction(self,write=False):
        db=sqlite3.connect(str(self.path),timeout=30)
        db.row_factory=sqlite3.Row
        try:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA busy_timeout=30000')
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield db
            db.commit()
        except BaseException:
            db.rollback();raise
        finally:db.close()

    @property
    def row_lock(self):return ''


class _PostgresConnection:
    def __init__(self,connection):self.connection=connection
    def execute(self,sql,parameters=()):
        # Statements belong to this adapter/repository; values are always bound.
        return self.connection.execute(sql.replace('?','%s'),parameters)

    def executemany(self,sql,parameters):
        with self.connection.cursor() as cursor:
            cursor.executemany(sql.replace('?','%s'),parameters)


class PostgreSQLDatabase:
    dialect='postgresql'
    row_lock=' FOR UPDATE'
    def __init__(self,connection_factory):self.connection_factory=connection_factory

    @classmethod
    def from_dsn(cls,dsn):
        import psycopg
        from psycopg.rows import dict_row
        return cls(lambda:psycopg.connect(dsn,row_factory=dict_row))

    @contextmanager
    def transaction(self,write=False):
        with self.connection_factory() as connection:
            with connection.transaction():
                if not write:connection.execute('SET TRANSACTION READ ONLY')
                yield _PostgresConnection(connection)
