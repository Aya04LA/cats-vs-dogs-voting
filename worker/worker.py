"""Moves votes from the Redis queue into Postgres.

A vote is first moved to a second list, saved, and only then removed. If the worker or the
database stops halfway, the vote is still in Redis and is saved after the restart. Saving a
vote twice does no harm, because each voter has one row.

Run one worker only: at startup it takes back everything in the second list.
"""
import json
import os
import re
import signal
import sys
import time

import psycopg2
import redis

QUEUE = 'votes'
PROCESSING = 'votes:processing'


def connect_redis():
    # REDIS_URL includes the password, for example on Railway
    url = os.getenv('REDIS_URL') or f"redis://{os.getenv('REDIS_HOST', 'redis')}:6379/0"
    return redis.Redis.from_url(url, socket_connect_timeout=5, socket_timeout=15)


def get_db_connection():
    database_url = os.getenv('DATABASE_URL')
    if database_url:
        return psycopg2.connect(database_url, connect_timeout=5)

    # Fallback to individual environment variables
    return psycopg2.connect(
        host=os.getenv('PGHOST', os.getenv('DB_HOST', 'db')),
        database=os.getenv('PGDATABASE', 'votes'),
        user=os.getenv('PGUSER', 'postgres'),
        password=os.getenv('PGPASSWORD', 'postgres'),
        port=int(os.getenv('PGPORT', '5432')),
        connect_timeout=5
    )


def connect_with_retry(delay=2):
    """Wait for Postgres for as long as it takes. Votes stay in Redis in the meantime."""
    while True:
        try:
            conn = get_db_connection()
            create_table(conn)
            return conn
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
            print(f"[DB] Not ready: {e}")
            time.sleep(delay)


def create_table(conn):
    with conn.cursor() as cur:
        cur.execute('''
            CREATE TABLE IF NOT EXISTS votes (
                id VARCHAR(255) PRIMARY KEY,
                vote VARCHAR(255) NOT NULL CHECK (vote IN ('a', 'b'))
            )
        ''')
    conn.commit()


def save_vote(conn, voter_id, vote):
    # Insert or update vote (one vote per voter, last choice wins)
    with conn.cursor() as cur:
        cur.execute('''
            INSERT INTO votes (id, vote)
            VALUES (%s, %s)
            ON CONFLICT (id)
            DO UPDATE SET vote = EXCLUDED.vote
        ''', (voter_id, vote))
    conn.commit()


def parse_vote(message):
    """(voter_id, vote), or None for anything that is not a valid vote."""
    try:
        data = json.loads(message)
        voter_id, vote = data['voter_id'], data['vote']
    except (ValueError, KeyError, TypeError):
        return None
    if isinstance(voter_id, str) and re.fullmatch('[0-9a-f]{16}', voter_id) and vote in ('a', 'b'):
        return voter_id, vote
    return None


def take_back_unfinished(r):
    """Return votes that were being saved to the front of the queue, in their old order."""
    while r.lmove(PROCESSING, QUEUE, 'RIGHT', 'LEFT'):
        print("Took back an unfinished vote")


def process_next_vote(r, conn):
    """Handle one vote, or wait up to 5 seconds for one. Returns the database connection to go on with."""
    message = r.blmove(QUEUE, PROCESSING, 5, 'LEFT', 'RIGHT')
    if message is None:
        return conn

    parsed = parse_vote(message)
    if parsed is None:
        print(f"Skipped an invalid message: {message[:100]!r}")
    else:
        while True:
            try:
                save_vote(conn, *parsed)
                break
            except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
                print(f"[DB] Connection lost ({e}), reconnecting...")
                conn = connect_with_retry()
        print(f"Saved a vote for {parsed[1]}")

    r.lrem(PROCESSING, 1, message)
    return conn


def main():
    # Stop at once on `docker compose stop`; an unfinished vote is taken back at the next start
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    print("Worker starting...")
    r = connect_redis()
    conn = connect_with_retry()
    print("Database ready!")

    recovered = False
    while True:
        try:
            if not recovered:
                take_back_unfinished(r)
                recovered = True
            conn = process_next_vote(r, conn)
        except redis.RedisError as e:
            print(f"[Redis] Error: {e}")
            recovered = False  # the last vote may be stuck halfway
            time.sleep(1)


if __name__ == '__main__':
    main()
