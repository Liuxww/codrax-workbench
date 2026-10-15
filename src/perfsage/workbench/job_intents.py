"""Durable control notifications in the same transaction as the jobs authority."""
import hashlib
import time

from .storage import encode


def enqueue(db,job_id,revision,action):
    if action not in ('start','cancel'):raise ValueError('unsupported control intent')
    message='intent-'+hashlib.sha256(encode([job_id,revision,action]).encode()).hexdigest()
    db.execute('INSERT OR IGNORE INTO job_intents(message_id,job_id,revision,action,created) VALUES(?,?,?,?,?)',
        (message,job_id,revision,action,time.time()))
    return message


def acknowledge(db,message_id):
    db.execute('UPDATE job_intents SET delivered=1 WHERE message_id=?',(message_id,))


def pending(db,action,limit=32):
    if type(limit) is not int or not 1<=limit<=256:raise ValueError('intent page must be 1..256')
    return [dict(row) for row in db.execute('SELECT * FROM job_intents WHERE action=? AND delivered=0 '
        'ORDER BY last_attempt,created,message_id LIMIT ?',(action,limit)).fetchall()]


def claim_start(db,job_id,revision):
    db.execute("UPDATE job_intents SET delivered=1 WHERE job_id=? AND revision=? AND action='start'",
        (job_id,revision))


class ControlIntentDelivery:
    def __init__(self,db_factory,send_cancel):
        self.db_factory=db_factory;self.send_cancel=send_cancel

    def deliver_cancellations(self,limit=32):
        with self.db_factory() as db:intents=pending(db,'cancel',limit)
        delivered=0
        for intent in intents:
            with self.db_factory() as db:
                row=db.execute('SELECT * FROM jobs WHERE id=?',(intent['job_id'],)).fetchone()
            obsolete=not row or row['control_revision']!=intent['revision'] or not row['cancel_requested']
            try:
                accepted=obsolete or self.send_cancel(dict(row)) is True
            except Exception:
                import logging
                logging.getLogger(__name__).exception('control cancellation delivery deferred for %s',intent['job_id'])
                accepted=False
            if accepted:
                with self.db_factory(write=True) as db:acknowledge(db,intent['message_id'])
                delivered+=1
            else:
                # Failed transports rotate behind untouched intents, so one
                # locked engine cannot starve another task's cancellation.
                with self.db_factory(write=True) as db:
                    db.execute('UPDATE job_intents SET last_attempt=? WHERE message_id=?',
                        (time.time(),intent['message_id']))
        return delivered
