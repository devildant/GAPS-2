import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from app.services import config_store, inventory_progress, scan_cache
from app.services.tmdb_service import TmdbService, TmdbMovieLookupError, TmdbMetadataError
from app.services.tvdb_service import TvdbService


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
