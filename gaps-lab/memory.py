"""Référence 000f27e. Mode memory du labo isolé uniquement."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from offline import loopback_only, real_app

SEED = 175
CG = Path('/sys/fs/cgroup')
ROOT = Path('/tmp/work')
assert Path.cwd() == ROOT and os.geteuid() != 0
loopback_only()


class Meter:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.lock = threading.Lock()
        self.start = time.monotonic()
        self.stats = {}
        self.phase = 'start'
        self.at = self.start
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.sample, daemon=True)
        self.thread.start()

    def sample(self):
        while not self.done.wait(.005):
            with self.lock:
                self.read()

    def read(self):
        rss = int(Path('/proc/self/statm').read_text().split()[1]) * os.sysconf('SC_PAGE_SIZE')
        cg = int((CG / 'memory.current').read_text())
        files = [p for p in self.folder.iterdir() if p.is_file()]
        sizes = []
        for p in files:
            try:
                sizes.append(p.stat().st_size)
            except FileNotFoundError:
                sizes.append(0)
        values = self.stats.setdefault(self.phase, [0] * 5)
        for i, size in enumerate([rss, cg, sum(sizes), sum(s for p,s in zip(files,sizes) if '.tmp' in p.name)]):
            values[i] = max(values[i], size)

    def mark(self, name):
        with self.lock:
            self.read()
            now = time.monotonic()
            self.stats[self.phase][4] += round(1000 * (now - self.at), 2)
            self.phase, self.at = name, now
            self.read()

    def finish(self):
        self.done.set()
        self.thread.join()
        self.mark('end')
        del self.stats['end']
        return self.stats


def audio(n):
    from app.services import config_store as store, audio_analysis as aa
    import requests
    app = real_app()
    media = app.jellyfin_service
    libs = [dict(title=name, id=str(j), type='movie') for j,name in enumerate(['Films','Films animés'])]
    active = dict(server='LAB', serverUrl='http://lab.invalid', libraries=libs)
    media._active_server, media._api_key = active, 'fake'
    media.connection_snapshot = lambda: SimpleNamespace(base_url=active['serverUrl'], api_key='fake', items_url='mock')
    media.fetch_libraries = lambda **kw: (libs, None)
    service = app.audio_analysis_service
    config = dict(name='LAB', kind='movie', libraries=[x['title'] for x in libs],
                  preferred='fr', required=['en'], minimum=1, multilingual=True)
    pid = service.save('jellyfin', active, config)['id']
    client = app.test_client()
    path = '/api/audio-analysis/' + pid + '?source=jellyfin'
    calls = []

    def movie(i):
        streams = [[dict(Type='Audio', Language=x)] for x in ('fra','eng')]
        if (i + SEED) % 3:
            streams = [[dict(Type='Audio', Language='eng')]]
        return dict(Id=str(i) if i % 997 else '', Name=f"Été d'août {i}",
                    MediaSources=[dict(MediaStreams=s) for s in streams])

    def get(url, *, params, **kwargs):
        assert url == 'mock' and kwargs['allow_redirects'] is False
        start, limit = int(params['StartIndex']), int(params['Limit'])
        parent = params.get('ParentId')
        calls.append((parent, start, limit))
        assert limit == (500 if hasattr(aa.ItemAudioInventory, 'episode_items') or hasattr(aa.ItemAudioInventory, 'episode_pages') else 1000)
        if limit == 500 and start == 0:
            meter.mark('inventory_classify' if parent in ('0','1') else 'collections')
        if params['IncludeItemTypes'] == 'BoxSet':
            total, page = 1, [dict(Id='box', Name='Commun')]
        else:
            assert parent in ('0','1','box')
            total = n if parent == 'box' else n // 2
            offset = n // 2 - n // 10 if parent == '1' else 0
            page = [dict(Id=str(i)) if parent == 'box' else movie(i + offset)
                    for i in range(start, min(total, start+limit))]
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(dict(Items=page, TotalRecordCount=total)).encode()
        return response

    original = getattr(aa.ItemAudioInventory, '_items', None)
    def items(self, kind, **params):
        if params.get('Fields'):
            meter.mark('inventory')
            data = original(self, kind, **params)
            meter.mark('classify')
            return data
        meter.mark('collections')
        return original(self, kind, **params)

    put, status = store.put, service.status
    def write(key, value):
        meter.mark('persist' if key == aa.result_key(pid) else 'history')
        return put(key, value)

    def read(*args, **kwargs):
        data = status(*args, **kwargs)
        if not args[-1]:
            meter.mark('json')
        return data

    with patch.object(aa.ItemAudioInventory, '_items', items, create=True), patch.object(requests,'get',get), \
         patch.object(store,'put',write), patch.object(service,'status',read):
        for hot in (False,True):
            calls.clear()
            meter = Meter(app.lab_dir.name)
            service.start('jellyfin', active, pid, scheduled=True)
            meter.mark('summary')
            summary = client.get(path + '&summary=true')
            assert summary.status_code == 200 and 'result' not in summary.json
            failed = n == 100000
            assert summary.json['lastRun']['status'] == ('failed' if failed else 'completed'), summary.json
            assert summary.json['errorKey'] == ('audio.error.resultLimit' if failed else None), summary.json
            meter.mark('read')
            response = client.get(path)
            stats = meter.finish()
            assert response.status_code == 200
            result = response.json['result']
            assert (result is None) == failed
            rows = result['rows'] if result else []
            if result:
                expected = [(lib['title'],str(i)) for j,lib in enumerate(libs)
                            for i in range(j*(n//2-n//10),j*(n//2-n//10)+n//2) if i%997]
                assert [(r['library'],r['id']) for r in rows] == expected
                assert not result['collectionWarning']
                assert all(r['collections']==[{'id':'box','name':'Commun'}] and r['status']=='issues' for r in rows)
                assert all((len(r['versions']) == 2 if (int(r['id'])+SEED)%3 == 0 else 'versions' not in r) for r in rows)
                Path(f'/tmp/audio-{n}.json').write_bytes(response.data)
                del expected
            h = hashlib.sha256()
            for row in rows:
                h.update(json.dumps(row,sort_keys=True).encode())
            digest = h.hexdigest()
            print(json.dumps(dict(kind='audio', n=n, hot=hot, phases=stats, calls=len(calls), count=len(rows),
                                  sha256=digest, http=len(response.data), summary=len(summary.data))), flush=True)
            del response, rows, result, summary


def catalog(kind, n):
    from app.services import config_store as store, scan_history
    app = real_app()
    tmdb, media = app.tmdb_service, app.jellyfin_service
    tmdb._api_key = 'fake'
    active = media._active_server = dict(server='LAB', serverUrl='http://lab.invalid')
    client = app.test_client()
    shows = n // 10
    calls = []
    done = threading.Event()

    def inventory(name, refresh):
        assert refresh and name == 'Films'
        data = dict(movies=[dict(name=f'Film {i}', tmdbId=i, year=2000) for i in range(1,n+1)],
                    tmdbIds=set(range(1,n+1)))
        media._movies_cache[name] = data
        meter.mark('merge')
        return data, None

    def lookup(key,path,**kw):
        calls.append(1)
        i = int(path.split('/')[-1])
        if path.startswith('/movie/'):
            return dict(belongs_to_collection=dict(id=(i-1)//10+1))
        assert path.startswith('/collection/')
        return dict(name=f'Group {i:06}', parts=[
            dict(id=n+j, title=f'Gap {j}', release_date='2000-01-01')
            for j in range((i-1)*10+1,i*10+1)])

    def episodes(name):
        data = {str(i):{(1,1)} for i in range(1,shows+1)}
        meter.mark('compute')
        return data, None

    def metadata(i):
        calls.append(1)
        return dict(name=f'Show {i:06}',posterUrl=None,seasons=[1])

    def season(i,s):
        calls.append(1)
        return [dict(episode_number=j, name=f'Ep {j}', air_date='2000-01-01') for j in range(1,11)]

    def mark_before(obj, attr, phase):
        old = getattr(obj,attr)
        def wrapper(*args,**kw):
            meter.mark(phase)
            return old(*args,**kw)
        setattr(obj,attr,wrapper)

    media.get_movie_inventory = inventory
    tmdb._movie_lookup = lookup
    media.get_shows = lambda name,fresh: ([dict(name=f'Show {i:06}', serverId=str(i), tmdbId=i, year=2000)
                                         for i in range(1,shows+1)],None)
    media.get_library_episodes = episodes
    tmdb.get_tv_scan_metadata, tmdb.get_tv_season_episodes = metadata, season
    mark_before(tmdb,'find_collection_gaps','compute')
    mark_before(tmdb,'_save_collection_cache','cache_and_gaps')
    mark_before(tmdb,'persist_last_scan','persist')
    mark_before(scan_history,'record','history')
    if kind == 'episodes':
        mark_before(app.json,'response','json')
    original = tmdb._run_scan
    def worker(*a,**kw):
        try:
            original(*a,**kw)
        finally:
            done.set()
    tmdb._run_scan = worker
    if kind=='episodes':
        mark_before(store,'put','persist')
    for hot in (False,True):
        done.clear()
        calls.clear()
        meter = Meter(app.lab_dir.name)
        meter.mark('inventory')
        if kind=='episodes':
            result,error = app.tv_completeness_service.run_scheduled('jellyfin',media,active,['TV'])
            assert not error and result['checkedCount']==shows
            del result
            meter.mark('read')
            response = client.get('/api/tv-completeness?source=jellyfin')
        else:
            start = client.post('/api/recommendations/scan',json=dict(source='jellyfin',libraryName='Films'))
            assert start.status_code==200 and start.json['total']==n, start.json
            assert done.wait(180)
            meter.mark('read_json')
            response = client.get('/api/recommendations/scan/progress?source=jellyfin')
            meter.mark('completed_summary')
            summary = client.get('/api/recommendations/scan/progress?source=jellyfin&completed=true&summary=true')
            assert 'gaps' not in summary.json and summary.json['status']=='done'
            meter.mark('history_get')
            history = client.get('/api/scan-history?source=jellyfin')
            assert history.json['lastMovie']['missing']==n, history.json.keys()
        stats = meter.finish()
        assert response.status_code==200
        if kind=='episodes':
            rows = response.json['result']['shows']
            assert len(rows)==shows and all(r['tmdbId']==i and r['missingEpisodeCount']==9
                                           for i,r in enumerate(rows,1))
            assert len(calls)==2*shows
        else:
            rows = response.json['gaps']
            assert len(rows)==n and all(r['tmdbId']==n+i and r['libraries']==['Films'] for i,r in enumerate(rows,1))
            assert len(calls)==(0 if hot else n+shows)
        h = hashlib.sha256()
        for row in rows:
            h.update(json.dumps(row,sort_keys=True).encode())
        print(json.dumps(dict(kind=kind,n=n,hot=hot,phases=stats,calls=len(calls),count=len(rows),
                              sha256=h.hexdigest(),http=len(response.data))),flush=True)
        del rows,response


def browser():
    from browser import visit, sync_playwright
    with sync_playwright() as pw:
        engine = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
        for n in (1000,10000):
            payload = json.loads(Path(f'/tmp/audio-{n}.json').read_bytes())
            payload['profile']['id'] = 'sample'
            for _ in range(3):
                with visit(engine,'audio-movies') as p:
                    cdp = p.context.new_cdp_session(p)
                    cdp.send('Performance.enable')
                    p.route('**/api/audio-analysis/sample*',lambda route: route.fulfill(json=payload))
                    for hot in (False,True):
                        t = time.monotonic()
                        with p.expect_response('**/api/audio-analysis/sample*'):
                            p.reload()
                        p.locator('.audio-group-toggle,.audio-group-card').first.wait_for(timeout=30000)
                        p.wait_for_function("() => document.body.innerText.includes('Commun')",timeout=30000)
                        elapsed = time.monotonic()-t
                        heap = next(m['value'] for m in cdp.send('Performance.getMetrics')['metrics']
                                    if m['name']=='JSHeapUsedSize')
                        print(json.dumps(dict(kind='browser',n=n,hot=hot,ms=round(elapsed*1000),heap=heap)),flush=True)
        engine.close()


def guards():
    import requests
    from app.services.jellyfin_service import JellyfinService
    from app.services.emby_service import EmbyService
    conn = SimpleNamespace(items_url='mock',api_key='fake')
    for cls in (JellyfinService,EmbyService):
        service = cls()
        def fetch(pages, cap=None):
            starts = []
            def get(url,params,**kw):
                assert url=='mock'
                starts.append(int(params['StartIndex']))
                ids,total,code = next(pages)
                return SimpleNamespace(status_code=code,json=lambda:dict(Items=ids,TotalRecordCount=total))
            with patch.object(requests,'get',get):
                return service._fetch_all_items(conn,{},5,max_items=cap),starts
        assert fetch(iter([([1],2,200),([2],2,200)])) == (([1,2],None),[0,1])
        assert fetch(iter([([1],2,200),([],2,200)])) == (([1],None),[0,1])
        assert fetch(iter([([1],2,200),([1],2,200)])) == (([1,1],None),[0,1])
        for code in (401,403,429,503):
            assert fetch(iter([([1],2,200),([],2,code)])) == ((None,code),[0,1])
        try:
            fetch(iter([([0]*1000,100001,200)]*100 + [([1],100001,200)]),100000)
        except ValueError as exc:
            assert 'limit' in str(exc)
        else:
            raise AssertionError('cap')
        print(json.dumps(dict(kind='guards',provider=cls.__name__,cases=8)),flush=True)


if __name__ == '__main__':
    if len(sys.argv)>1:
        kind, n = sys.argv[1], int(sys.argv[2])
        if kind == 'audio':
            audio(n)
        else:
            catalog(kind,n)
    else:
        guards()
        for kind in ('audio','episodes','movie'):
            for n in (1000,10000,100000):
                for _ in range(3):
                    subprocess.run([sys.executable,__file__,kind,str(n)],check=True)
        browser()
