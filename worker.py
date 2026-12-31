#!/usr/bin/env python3
"""Continuous, read-only monitor using a persistent mounted file or PostgreSQL."""
import datetime as dt
import json
import os
import signal
import time
from pathlib import Path
import monitor

STOP=False

def stop(*_):
    global STOP; STOP=True

def interval():
    try:return max(60,min(3600,int(os.environ.get('POLL_SECONDS','120'))))
    except ValueError:return 120

def local_seed():
    seed=Path(os.environ.get('SEED_FILE','seen.json'))
    if seed.exists():return json.loads(seed.read_text())
    return {}

class Database:
    def __init__(self,url):
        import psycopg
        from psycopg.types.json import Jsonb
        self.Jsonb=Jsonb
        self.conn=psycopg.connect(url,connect_timeout=10,autocommit=True)
        if not self.conn.execute('SELECT pg_try_advisory_lock(89004721)').fetchone()[0]:
            self.conn.close();raise RuntimeError('another worker already holds the database lock')
        self.conn.execute('CREATE TABLE IF NOT EXISTS stock_monitor_state (id integer PRIMARY KEY CHECK(id=1), data jsonb NOT NULL)')
    def restore(self):
        row=self.conn.execute('SELECT data FROM stock_monitor_state WHERE id=1').fetchone()
        return row[0] if row else local_seed()
    def save(self,state):
        self.conn.execute('INSERT INTO stock_monitor_state(id,data) VALUES(1,%s) ON CONFLICT(id) DO UPDATE SET data=EXCLUDED.data',(self.Jsonb(state),))
    def close(self):self.conn.close()

def configure_persistence():
    url=os.environ.get('DATABASE_URL')
    directory=os.environ.get('PERSISTENT_STATE_DIR')
    if url:
        db=Database(url)
        path=Path('/tmp/stock-state.json');path.write_text(json.dumps(db.restore()))
        monitor.STATE=path
        disk_save=monitor.atomic_save
        def save(state):
            if monitor.DRY_RUN:return
            db.save(state);disk_save(state)
        monitor.atomic_save=save
        return db
    if directory:
        path=Path(directory)/'seen.json';path.parent.mkdir(parents=True,exist_ok=True)
        if not path.exists():path.write_text(json.dumps(local_seed()))
        monitor.STATE=path;return None
    if monitor.DRY_RUN:return None
    raise RuntimeError('Set DATABASE_URL or a genuinely persistent PERSISTENT_STATE_DIR before deploying')

def run_cycle():
    # A failure on all sources must not kill a long-running process or erase old state.
    try:monitor.main();return True
    except SystemExit as e:print(f'Cycle incomplete: {e}',flush=True);return False

def main():
    signal.signal(signal.SIGINT,stop);signal.signal(signal.SIGTERM,stop)
    db=configure_persistence();cycles=0;max_cycles=max(0,int(os.environ.get('MAX_CYCLES','0')))
    print(f'Worker started; target cycle interval {interval()} seconds, no auto-checkout.',flush=True)
    try:
        while not STOP:
            start=time.monotonic()
            # Only the first run may send a configured test alert. Clear test-only after that.
            ok=run_cycle();cycles+=1
            os.environ.pop('TEST',None);os.environ.pop('TEST_ONLY',None)
            print(f'Cycle {cycles}: {"completed" if ok else "incomplete"}, {time.monotonic()-start:.1f}s, {dt.datetime.now(dt.timezone.utc).isoformat()}',flush=True)
            if max_cycles and cycles>=max_cycles:break
            until=start+interval();until=max(until,time.monotonic()+5)
            while not STOP and time.monotonic()<until:time.sleep(min(1,max(0,until-time.monotonic())))
    finally:
        if db:db.close()

if __name__=='__main__':
    try:main()
    except Exception as exc:
        # Exception message may contain database credentials; only show class, not details.
        print(f'Worker failed ({type(exc).__name__}); check secret configuration, storage and provider logs.',flush=True);raise SystemExit(1)
