"""Read-only audit of recorded RS transaction/vsync/present fence identities."""
import argparse
import sqlite3


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('database')
    args = parser.parse_args()
    db = sqlite3.connect('file:' + args.database + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    rows = db.execute("select id,ts,dur,callid,parent_id,name from callstack where name like '%vsyncId:3762%' or name like '%[15255,6]%'").fetchall()
    for row in rows:
        print(dict(row))
        if 'MarshRSTransactionData' in row['name'] or 'ProcessCommandUni' in row['name']:
            parent_id = row['parent_id']
            seen = set()
            while parent_id is not None and parent_id not in seen:
                seen.add(parent_id)
                parent = db.execute('select id,ts,dur,callid,parent_id,name from callstack where id=?', (parent_id,)).fetchone()
                if parent is None:
                    break
                if 'ReceiveVsync' in parent['name']:
                    print('  OWNER CALLBACK:', dict(parent))
                parent_id = parent['parent_id']
        if 'CommitLayers' not in row['name']:
            continue
        children = db.execute('select id,ts,dur,callid,parent_id,name from callstack where callid=? and ts>=? and ts<? order by ts', (row['callid'], row['ts'], row['ts']+row['dur'])).fetchall()
        for child in children:
            if any(token in child['name'] for token in ('Fence', 'Commit', 'Present', 'Repaint')):
                print('  COMMIT:', dict(child))
                if child['name'].startswith('H:PresentFence_'):
                    for wait in db.execute('select id,ts,dur,callid,parent_id,name from callstack where name like ? order by ts', ('%Waiting for '+child['name'][2:]+'%',)):
                        print('  WAIT:', dict(wait))
    db.close()


if __name__ == '__main__':
    main()
