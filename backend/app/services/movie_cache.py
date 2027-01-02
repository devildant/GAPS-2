"""Rebuildable TMDB cache, serialized by TmdbService._cache_lock."""
import json
import logging
import os
import sqlite3
import time
import weakref
from itertools import chain

from app.services import movie_store, scan_cache

logger = logging.getLogger(__name__)


class MovieCache:
    def __init__(self, path, language, ttl):
        self.db = None
        self.ttl = ttl
        self.epoch = 0
        try:
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
            self.db = sqlite3.connect(path, timeout=0.25, check_same_thread=False)
            self._close = weakref.finalize(self, self.db.close)
            version = self.db.execute('PRAGMA user_version').fetchone()[0]
            if version not in (0, 1):
                raise sqlite3.DatabaseError('Unknown movie cache schema')
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS locale (language TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS membership (movie INTEGER PRIMARY KEY, group_id INTEGER, at REAL);
                CREATE TABLE IF NOT EXISTS groups_cache (id INTEGER PRIMARY KEY, name TEXT, at REAL);
                CREATE TABLE IF NOT EXISTS parts (group_id INTEGER, pos INTEGER, movie INTEGER, payload TEXT,
                                                  PRIMARY KEY(group_id, pos));
                CREATE INDEX IF NOT EXISTS part_movie ON parts(movie);
                CREATE INDEX IF NOT EXISTS membership_age ON membership(at);
                CREATE INDEX IF NOT EXISTS collection_age ON groups_cache(at);
                PRAGMA user_version=1;
            """)
            previous = self.db.execute('SELECT language FROM locale').fetchone()
            if previous != (language,):
                self.clear(language)
            self.prune()
        except (sqlite3.Error, OSError):
            self.disable()

    def prune(self):
        ttl = scan_cache.retention(self.ttl)
        if not self.db or not ttl:
            return
        try:
            cutoff = time.time() - ttl
            with self.db:
                self.db.execute('DELETE FROM membership WHERE movie IN '
                                '(SELECT movie FROM membership WHERE at<? LIMIT 256)', (cutoff,))
                groups = self.db.execute('SELECT id FROM groups_cache WHERE at<? LIMIT 64', (cutoff,)).fetchall()
                self.db.executemany('DELETE FROM parts WHERE group_id=?', groups)
                self.db.executemany('DELETE FROM groups_cache WHERE id=?', groups)
        except sqlite3.Error:
            self.disable()

    def disable(self):
        logger.warning('TMDB collection cache unavailable. Continuing without disk cache.')
        if self.db:
            self._close()
            self.db = None

    def clear(self, language):
        self.epoch += 1
        if self.db:
            try:
                with self.db:
                    for table in ('locale', 'membership', 'groups_cache', 'parts'):
                        self.db.execute(f'DELETE FROM {table}')
                    self.db.execute('INSERT INTO locale VALUES (?)', (language,))
            except sqlite3.Error:
                self.disable()

    def memberships(self, ids):
        if not self.db or not ids:
            return {}
        try:
            marks = ','.join('?' for _ in ids)
            return dict(self.db.execute(
                f'SELECT movie, group_id FROM membership WHERE movie IN ({marks}) AND at>=?',
                (*ids, scan_cache.cutoff(self.ttl))))
        except sqlite3.Error:
            self.disable()
            return {}

    def small_collections(self, ids):
        """One bounded lookup per scan batch. None requests the paged path."""
        if not self.db or not ids:
            return {}
        marks = ','.join('?' for _ in ids)
        try:
            rows = self.db.execute(f"""
                SELECT g.id,CASE WHEN length(CAST(g.name AS BLOB))<=1024 THEN g.name END,p.pos,
                       CASE WHEN length(CAST(p.payload AS BLOB))<=2048 THEN p.payload END
                FROM groups_cache g LEFT JOIN parts p ON p.group_id=g.id
                WHERE g.id IN ({marks}) AND g.at>=?
                ORDER BY g.id,p.pos LIMIT ?
            """, (*ids, scan_cache.cutoff(self.ttl), movie_store.BATCH + 1)).fetchall()
            if len(rows) > movie_store.BATCH:
                return None
            groups = {}
            for key, name, pos, payload in rows:
                if name is None:
                    return None
                if key not in groups:
                    groups[key] = dict(name=name, parts=[])
                if pos is not None:
                    if payload is None:
                        return None
                    groups[key]['parts'].append(payload)
            for group in groups.values():
                group['parts'] = json.loads('[' + ','.join(group['parts']) + ']')
            return groups
        except (sqlite3.Error, ValueError):
            self.disable()
            return {}

    def collection(self, key, *, paged=False):
        if self.db:
            try:
                row = self.db.execute('SELECT name FROM groups_cache WHERE id=? AND at>=?',
                                      (key, scan_cache.cutoff(self.ttl))).fetchone()
                if row:
                    parts = self.db.execute('SELECT payload FROM parts WHERE group_id=? ORDER BY pos', (key,))
                    if paged:
                        # Snapshot large hits before releasing the cache lock. A clear
                        # or refresh in another scan must not mix two generations.
                        head = parts.fetchmany(movie_store.BATCH + 1)
                        if len(head) > movie_store.BATCH:
                            records = movie_store.Rows.from_encoded(chain(head, parts))
                            return dict(name=row[0], parts=records)
                        parts = head
                    return dict(name=row[0], parts=[json.loads(part) for part, in parts])
            except (sqlite3.Error, ValueError):
                self.disable()
        return None

    def parts(self, ids):
        if not self.db or not ids:
            return {}
        try:
            marks = ','.join('?' for _ in ids)
            rows = self.db.execute(f"""
                SELECT p.movie, p.payload FROM parts p JOIN groups_cache g ON p.group_id=g.id
                WHERE p.movie IN ({marks}) AND g.at>=? ORDER BY p.rowid
            """, (*ids, scan_cache.cutoff(self.ttl)))
            result = {}
            for key, payload in rows:
                if key not in result:
                    result[key] = json.loads(payload)
            return result
        except (sqlite3.Error, ValueError):
            self.disable()
            return {}

    def save(self, movies, collections, movie_ts, group_ts):
        if not self.db:
            return
        now = time.time()
        try:
            with self.db:
                self.db.executemany(
                    'INSERT INTO membership VALUES (?,?,?) ON CONFLICT(movie) DO UPDATE SET '
                    'group_id=excluded.group_id, at=excluded.at WHERE excluded.at>=membership.at',
                    ((key, group, movie_ts.get(key, now)) for key, group in movies.items()))
                encode = json.JSONEncoder(separators=(',', ':')).encode
                for batch in movie_store.batches(collections.items(), 64):
                    keys = tuple(key for key, _ in batch)
                    marks = ','.join('?' for _ in keys)
                    saved = dict(self.db.execute(f'SELECT id,at FROM groups_cache WHERE id IN ({marks})', keys))
                    batch = [(key, data) for key, data in batch if group_ts.get(key, now) >= saved.get(key, 0)]
                    if not batch:
                        continue
                    movie_store.insert_batches(self.db, 'INSERT OR REPLACE INTO groups_cache', (
                        (key, data.get('name', 'Unknown Collection'), group_ts.get(key, now))
                        for key, data in batch), 64)
                    marks = ','.join('?' for _ in batch)
                    self.db.execute(f'DELETE FROM parts WHERE group_id IN ({marks})',
                                    tuple(key for key, _ in batch))
                    movie_store.insert_payloads(self.db, 'INSERT INTO parts', (
                        (key, i, part.get('id'), encode(part))
                        for key, data in batch for i, part in enumerate(data['parts'])
                    ))
        except (sqlite3.Error, ValueError, AttributeError, OverflowError):
            self.disable()
