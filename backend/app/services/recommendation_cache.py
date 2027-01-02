"""One connection per TV scan. Never hold a cursor or transaction over network I/O."""

import json
import os
import sqlite3
import time

from app.services import config_store, storage_errors

FORMAT = 1


class RecommendationCache:
    def __init__(self, policy):
        self.policy = policy
        self.pending = []
        self.pending_bytes = 0
        self.db = None

    def __enter__(self):
        if not self.policy.ttl:
            return self
        try:
            path = config_store.cache_path('tmdb_tv_recommendations.sqlite3')
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
            self.db = sqlite3.connect(path, timeout=0.25)
            self.db.execute('PRAGMA cache_size=-512')
            if self.db.execute('PRAGMA user_version').fetchone()[0] not in (0, 1):
                raise sqlite3.DatabaseError('Unknown recommendation cache schema')
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS recommendations (
                    id INTEGER, language TEXT, format INTEGER, at REAL NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(id,language,format)) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS expiry ON recommendations(at);
            """)
            if not self.db.execute('PRAGMA user_version').fetchone()[0]:
                self.db.execute('PRAGMA user_version=1')
            self.prune()
        except (sqlite3.Error, OSError) as exc:
            self.disable('open', exc)
        return self

    def __exit__(self, *_):
        self.flush()
        if self.db:
            self.db.close()
            self.db = None

    def disable(self, operation, exc):
        storage_errors.report('tv_recommendations_' + operation, exc, 'sqlite')
        self.pending.clear()
        if self.db:
            self.db.close()
            self.db = None

    def prune(self):
        cutoff = self.policy.started - self.policy.ttl
        if self.db.execute('SELECT 1 FROM recommendations WHERE at<? LIMIT 1', (cutoff,)).fetchone():
            with self.db:
                self.db.execute("""
                    DELETE FROM recommendations WHERE (id,language,format) IN (
                        SELECT id,language,format FROM recommendations WHERE at<? LIMIT 256
                    )
                """, (cutoff,))

    def read(self, ids):
        if not self.db or self.policy.fresh or not ids:
            return {}
        marks = ','.join('?' for _ in ids)
        hits = {}
        try:
            for key, payload in self.db.execute(
                f'SELECT id,payload FROM recommendations WHERE id IN ({marks}) AND language=? AND format=? AND at>=?',
                (*ids, self.policy.language, FORMAT, time.time() - self.policy.ttl),
            ):
                try:
                    items = json.loads(payload)
                except (ValueError, RecursionError):
                    continue
                if isinstance(items, list) and all(
                    isinstance(row, dict) and type(row.get('tmdbId')) is int and row['tmdbId'] > 0
                    and isinstance(row.get('name'), str) and row['name'].strip()
                    and isinstance(row.get('releaseDate'), str) and isinstance(row.get('genreIds', []), list)
                    for row in items
                ):
                    hits[key] = items
        except (sqlite3.Error, OverflowError) as exc:
            self.disable('read', exc)
        return hits

    def write(self, records, *, buffer=False):
        if not self.db:
            return
        try:
            # Group small network batches without keeping a write lock between
            # requests. Bound both the encoded bytes and the number of records.
            for key, items in records:
                payload = json.dumps(items, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
                self.pending.append((key, self.policy.language, FORMAT, self.policy.started, payload))
                self.pending_bytes += len(payload.encode('utf-8'))
                if len(self.pending) >= 512 or self.pending_bytes >= 512 * 1024:
                    self.flush()
                    if not self.db:
                        return
            if not buffer:
                self.flush()
        except (ValueError, TypeError, RecursionError, OverflowError) as exc:
            self.disable('encode', exc)

    def flush(self):
        if not self.db or not self.pending:
            return
        try:
            self.pending.sort(key=lambda row: row[0])
            with self.db:
                self.db.executemany("""
                    INSERT INTO recommendations VALUES (?,?,?,?,?)
                    ON CONFLICT(id,language,format) DO UPDATE SET at=excluded.at,payload=excluded.payload
                    WHERE excluded.at >= recommendations.at
                """, self.pending)
            self.pending.clear()
            self.pending_bytes = 0
        except (sqlite3.Error, ValueError, TypeError, OverflowError, OSError) as exc:
            self.disable('write', exc)
