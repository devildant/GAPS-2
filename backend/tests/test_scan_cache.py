import sqlite3
import tempfile
from contextlib import closing

import requests
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from app.services import config_store, inventory_progress, scan_cache
from app.services.tmdb_service import TmdbService, TmdbMovieLookupError, TmdbMetadataError
from app.services.tvdb_service import TvdbService
from app.services.recommendation_cache import RecommendationCache


class ScanCacheTests(TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder)
        self.enterContext(patch.multiple(config_store, _DATA_DIR=folder, _cache={},
                                         _CONFIG_FILE=str(self.root / 'config.enc'),
                                         _KEY_FILE=str(self.root / '.config.key'), _fernet=None))
        self.tm = TmdbService('https://test.invalid', 'image/')
        self.tv = TvdbService('https://test.invalid')
        self.addCleanup(self.tm._session.close)
        self.addCleanup(self.tm._movie_db.db.close)
        self.addCleanup(self.tv._session.close)
        self.addCleanup(self.tv._disk.close)

    def preferences(self, days, language='en'):
        config_store.put('preferences', dict(scanCacheDays=days, language=language))
        self.tm.reload_preferences()
        self.tv.reload_preferences()

    def test_inventory_pages_are_scoped_and_cancel_prevents_handoff(self):
        tracker = self.tm._tv_scan
        generation = tracker.reserve_inventory(['TV', 'Archive'])
        self.assertIsNone(tracker.reserve_inventory(['TV']))
        with inventory_progress.reserve(tracker, generation):
            with inventory_progress.library('TV', 1, 2, 'tv'):
                inventory_progress.page(25, None)
                self.assertEqual(tracker.snapshot['processed'], 25)
                self.assertEqual(tracker.snapshot['total'], 0)
                self.assertNotEqual(self.tm._scan.snapshot['status'], 'scanning')
            with inventory_progress.library('Archive', 2, 2, 'tv'):
                inventory_progress.page(5, 12)
                inventory_progress.page(4, 12)
                self.assertEqual(tracker.snapshot['processed'], 9)
                self.assertEqual(tracker.snapshot['total'], 12)
                self.assertEqual(tracker.snapshot['library_index'], 2)
                self.assertTrue(tracker.cancel())
                with self.assertRaises(inventory_progress.Cancelled):
                    tracker.begin(total=9, total_owned=9, libraries=['TV'])
        tracker.release_inventory(generation)
        self.assertEqual(tracker.snapshot['status'], 'cancelled')
        self.assertIsNotNone(tracker.reserve_inventory(['TV']))

    def recommendations(self, ids, owned=(), libraries=('TV',)):
        return self.tm.find_tv_recommendation_gaps(
            [dict(tmdbId=i, name=f'Seed {i}', libraries=list(libraries)) for i in ids], set(owned))

    def test_recommendations_recompute_ownership_after_valid_empty_and_cross_library_hits(self):
        payload = dict(results=[dict(id=20, name='Suggested', first_air_date='2020-01-01')])
        with patch.object(self.tm, '_request_scan_metadata', return_value=payload) as fetch:
            self.assertEqual(len(self.recommendations([1], [20]).gaps), 0)
            rows = self.recommendations([1], libraries=['Archive']).gaps
            self.assertEqual([(r['tmdbId'], r['owned'], r['libraries']) for r in rows], [(20, False, ['Archive'])])
            self.assertEqual(fetch.call_count, 1)
            fetch.return_value = dict(results=[])
            self.assertEqual(len(self.recommendations([2]).gaps), 0)
            self.assertEqual(self.recommendations([1, 2]).checked_count, 2)
            self.assertEqual(fetch.call_count, 2)
            self.preferences(7, 'fr')
            self.recommendations([1])
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(fetch.call_args.args[1]['language'], 'fr')
            self.preferences(7)
            self.assertEqual(len(self.recommendations([1]).gaps), 1)
            self.preferences(0)
            self.assertEqual(len(self.recommendations([1]).gaps), 0)
            self.preferences(7)
            self.assertEqual(len(self.recommendations([1]).gaps), 1)
            self.assertEqual(fetch.call_count, 4)

    def test_invalid_or_failed_recommendations_never_replace_a_valid_answer(self):
        with patch.object(self.tm, '_request_scan_metadata', return_value=dict(results=[])) as fetch:
            self.recommendations([1])
            fetch.return_value = dict(results=[{'id': -1}])
            self.assertTrue(self.recommendations([2]).error)
            fetch.side_effect = TmdbMetadataError('timeout', 500)
            self.assertTrue(self.recommendations([2]).error)
            with scan_cache.session(fresh=True):
                self.assertTrue(self.recommendations([1]).error)
            self.assertFalse(self.recommendations([1]).error)
            self.assertEqual(fetch.call_count, 4)

    def test_error_responses_are_retried_with_limits_and_never_reused(self):
        for status in (401, 403, 429, 500, 'timeout'):
            with self.subTest(status=status), patch.object(self.tm._session, 'get') as get, \
                    patch.object(self.tm, '_wait_for_metadata_rate_limit'), patch('time.sleep'):
                if status == 'timeout':
                    get.side_effect = requests.Timeout()
                else:
                    get.return_value = Mock(status_code=status, headers={'Retry-After': '1'})
                self.assertTrue(self.recommendations([1]).error)
                self.assertEqual(get.call_count, 1 if status in (401, 403) else 2)
        with patch.object(self.tm, '_request_scan_metadata') as get:
            for body in (dict(success=False, results=[]), dict(page=2, results=[]), dict(total_pages=-1, results=[]),
                         dict(results=[dict(id=2, name='Invalid', genre_ids=[{}])])):
                get.return_value = body
                self.assertTrue(self.recommendations([1]).error)
            get.return_value = dict(results=[])
            self.assertFalse(self.recommendations([1]).error)
            self.assertFalse(self.recommendations([1]).error)
            self.assertEqual(get.call_count, 5)

    def test_refresh_never_overwrites_a_newer_result_or_locks_during_fetch(self):
        first = scan_cache.Policy(86400, 'en', time.time() - 10)
        latest = scan_cache.Policy(86400, 'en', time.time(), True)
        with RecommendationCache(first) as older, RecommendationCache(latest) as refresh:
            older.write([(1, [])])
            self.assertEqual(older.read([1]), {1: []})
            self.assertEqual(refresh.read([1]), {})
            self.assertFalse(older.db.in_transaction)
            refresh.write([(1, [dict(tmdbId=2, releaseDate='', name='New')])])
            older.write([(1, [])])
            self.assertEqual(older.read([1])[1][0]['name'], 'New')
            older.db.execute("UPDATE recommendations SET payload='{'")
            older.db.commit()
            self.assertEqual(older.read([1]), {})
        with patch.object(self.tm, '_request_scan_metadata', return_value=dict(results=[])) as fetch:
            self.recommendations([1])
            self.recommendations([1])
            fetch.assert_called_once()

    def test_locked_corrupt_and_unwritable_cache_allow_uncached_scans(self):
        path = Path(config_store.cache_path('tmdb_tv_recommendations.sqlite3'))
        path.write_bytes(b'bad sqlite')
        with patch.object(self.tm, '_request_scan_metadata', return_value=dict(results=[])) as fetch:
            self.assertFalse(self.recommendations([1]).error)
            self.assertTrue(list(path.parent.glob('*.damaged')))
            with closing(sqlite3.connect(path)) as locked:
                locked.execute('BEGIN EXCLUSIVE')
                self.assertFalse(self.recommendations([1]).error)
                locked.rollback()
            for code in (28, 30):
                with patch.object(config_store, 'cache_path', side_effect=OSError(code, 'simulated')):
                    self.assertFalse(self.recommendations([1]).error)
            self.assertFalse(self.recommendations([1]).error)
            self.assertEqual(fetch.call_count, 4)

    def test_buffered_batches_have_no_open_writer_and_flush_on_exit(self):
        with scan_cache.session() as policy, RecommendationCache(policy) as cache:
            cache.write(((i, []) for i in range(513)), buffer=True)
            self.assertFalse(cache.db.in_transaction)
            self.assertEqual(len(cache.pending), 1)
            with RecommendationCache(policy) as other:
                other.write([(999, [])])
                self.assertEqual(other.read([511, 512]), {511: []})
        with scan_cache.session() as policy, RecommendationCache(policy) as cache:
            self.assertEqual(cache.read([511, 512, 999]), {511: [], 512: [], 999: []})

    def test_full_database_rolls_back_batch_and_keeps_prior_valid_results(self):
        with scan_cache.session() as policy, RecommendationCache(policy) as cache:
            cache.write([(1, [])])
            pages = cache.db.execute('PRAGMA page_count').fetchone()[0]
            cache.db.execute(f'PRAGMA max_page_count={pages}')
            cache.write([(2, []), (3, [dict(tmdbId=2, releaseDate='', name='x' * 65536)])])
            self.assertIsNone(cache.db)
        with scan_cache.session() as policy, RecommendationCache(policy) as cache:
            self.assertEqual(cache.read([1, 2, 3]), {1: []})

    def test_expiry_in_buffers_on_disk_and_snapshot_in_network_threads(self):
        stamp = time.time() - 2 * 86400
        self.tm._movie_collection_cache[1] = 4
        self.tm._mc_cache_ts[1] = stamp
        self.tm._collection_cache[4] = dict(name='A', parts=[])
        self.tm._coll_cache_ts[4] = stamp
        self.tv._series_cache[1] = dict(firstAired='', lists=[])
        self.tv._series_ts[1] = stamp
        with scan_cache.session():
            self.preferences(1)
            with ThreadPoolExecutor(max_workers=1, **scan_cache.workers()) as pool:
                self.assertEqual(pool.submit(self.tm._memberships, [1]).result(), {1: 4})
                self.assertIn(1, pool.submit(self.tv._scan_hits, 'series', [1]).result())
        for memory in (True, False):
            with self.subTest(memory=memory), scan_cache.session():
                self.assertFalse(self.tm._memberships([1]))
                self.assertFalse(self.tm._scan_collections([4]))
                self.assertFalse(self.tv._scan_hits('series', [1]))
            if memory:
                self.tm._flush_collections()
                self.tv._flush_cache(evict=True)
        self.preferences(30)
        self.assertIn(4, self.tm._scan_collections([4]))
        self.assertIn(1, self.tv._scan_hits('series', [1]))

    def test_disabled_or_failed_refresh_preserves_valid_entries(self):
        self.tm._movie_db.save({1: 4}, {}, {}, {})
        self.tv._remember('series', 1, dict(firstAired='', lists=[]), self.tv._epoch)
        with scan_cache.session(fresh=True):
            with patch.object(self.tm, '_movie_lookup', return_value={}):
                with self.assertRaises(TmdbMovieLookupError):
                    self.tm._get_collection_id('mock', 1)
            self.assertIsNone(self.tv._cached('series', 1))
        self.preferences(0)
        with scan_cache.session():
            with patch.object(self.tm, '_movie_lookup', return_value=dict(belongs_to_collection=None)):
                self.assertIsNone(self.tm._get_collection_id('mock', 1))
            self.tv._remember('series', 1, dict(firstAired='new'), self.tv._epoch)
            self.assertFalse(self.tm._memberships([1]))
        self.preferences(7)
        self.assertEqual(self.tm._get_collection_id('mock', 1), 4)
        self.assertEqual(self.tv._cached('series', 1)['firstAired'], '')

    def test_language_change_does_not_store_old_scan_in_new_language(self):
        with scan_cache.session():
            self.preferences(7, 'fr')
            with patch.object(self.tm, '_movie_lookup', return_value=dict(name='English', parts=[])) as fetch:
                self.tm._get_collection('mock', 1)
                self.assertEqual(fetch.call_args.kwargs['language'], 'en')
            self.tv._remember('series', 1, dict(name='English'), self.tv._epoch)
        self.assertFalse(self.tm._scan_collections([1]))
        self.assertIsNone(self.tv._cached('series', 1))
