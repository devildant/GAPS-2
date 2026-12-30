"""Characterize concurrent scans on the isolated 000f27e lab image."""
import json
import subprocess
import sys
from threading import Event, Thread, current_thread, get_ident
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests
from memory import Meter, real_app
from app.services import config_store as store
from app.services.media_servers import scan_scope, server_scope

BASE = '/api/recommendations/scan'
TV = '/api/tvdb/scan'
SOURCE = '?source=jellyfin'
PROGRESS = '/progress' + SOURCE
FILMS = BASE + PROGRESS
SERIES = TV + PROGRESS + '&provider=tmdb'
EPISODES = '/api/tv-completeness' + SOURCE


def run(case, n, multi=None, variant=None):
    variant_source, _, audio_kind = (variant or '').partition('-')
    tv = audio_kind == 'tv'
    app = real_app()
    client = app.test_client()
    tmdb, media = app.tmdb_service, app.jellyfin_service
    audio, episodes = app.audio_analysis_service, app.tv_completeness_service
    scheduler = app.schedule_service
    notifications = app.notification_service = Mock()
    tmdb._api_key = media._api_key = 'fake'
    libs = [dict(id='1', title='Films', type='movie')]
    if tv:
        libs = [dict(id='1', title='TV', type='show')]
    if multi:
        libs.append(dict(id='2', title='Anime', type='movie'))
    active = media._active_server = dict(server='LAB', serverUrl='http://lab.invalid', libraries=libs)
    scope = server_scope('jellyfin', active, media)
    media.connection_snapshot = lambda: SimpleNamespace(base_url=active['serverUrl'], api_key='fake', items_url='mock')
    media.fetch_libraries = lambda **kw: (libs, None)
    source = variant_source or multi or 'jellyfin'
    if source == 'emby':
        emby = app.emby_service
        emby._active_server, emby._api_key = active, 'fake'
        emby.connection_snapshot, emby.fetch_libraries = media.connection_snapshot, media.fetch_libraries
    def pause():
        ids['audio'] = get_ident()
        arrived['audio'].set()
        assert release['audio'].wait(180)

    if source == 'plex':
        from series import plex
        app.plex_service.get_active_server = lambda: active
        def stop_page(kind):
            if kind in ('movie','episode') and 'audio' not in ids:
                pause()
        plex(app.plex_service, n, dict(pages=0,reload=0), stop_page)
    audio_query = '?source=' + source
    pid = audio.save(source, active, dict(name='LAB', kind=audio_kind or 'movie', libraries=[x['title'] for x in libs],
                                             preferred='fr', required=['en'], minimum=1, multilingual=True))['id']
    audio_path = '/api/audio-analysis/' + pid
    race = case.startswith('race')
    four = case in ('four', 'cancel', 'limit')
    jobs = ['movie', 'scheduled'] if race else ['movie', 'tv']
    if four:
        jobs += ['episodes', 'audio']
    count = n // 10
    size = n if case == 'limit' else min(n, 40000)
    scheduler._load_config = lambda: dict(movie=dict(libraries=['Other'], source='jellyfin'),
                                          episodes=dict(libraries=['TV'], source='jellyfin'))

    def movies(name, refresh):
        assert refresh and name in ('Films', 'Other')
        rows = [dict(name=f'Film {i}', tmdbId=i, year=2000) for i in range(1, n+1)]
        data = dict(movies=rows, tmdbIds=set(range(1, n+1)))
        media._movies_cache[name] = data
        return data, None

    def shows(name, refresh):
        assert refresh and name == 'TV'
        rows = [dict(name=f'Show {i:06}', tmdbId=i, serverId=str(i), year=2000) for i in range(1, count+1)]
        data = dict(shows=rows, tmdbIds=set(range(1, count+1)))
        media._shows_cache[name] = data
        return data, None

    def lookup(key, path, **kw):
        i = int(path.split('/')[-1])
        if path.startswith('/movie/'):
            return dict(belongs_to_collection=dict(id=(i-1)//10+1))
        assert path.startswith('/collection/')
        return dict(name=f'Group {i:06}', parts=[
            dict(id=n+j, title=f'Gap {j}', release_date='2000-01-01', vote_average=9, vote_count=5000)
            for j in range((i-1)*10+1, i*10+1)])

    def feed(url, *, params, **kw):
        assert url == 'mock' and not kw['allow_redirects']
        start = int(params['StartIndex'])
        limit = int(params['Limit'])
        assert limit in (500, 1000)
        total = size
        if tv:
            shows = params['IncludeItemTypes']=='Series'
            total = size//10 if shows else size
            page = [dict(Id=str(i), ProductionYear=2011) if shows else
                    dict(Id=str(i), Name='Episode', SeriesId=str(i//10), SeriesName='Show', ParentIndexNumber=0,
                         IndexNumber=i%10+1, MediaStreams=[dict(Type='Audio',Language='eng')])
                    for i in range(start,min(start+limit,total))]
        elif params['IncludeItemTypes'] == 'BoxSet':
            total, page = 1, [dict(Id='box', Name='Commun')]
        else:
            parent = params['ParentId']
            assert parent in (('1', '2', 'box') if multi else ('1', 'box'))
            if multi and parent != 'box':
                total = size // 2
            offset = size*4//10 if parent == '2' else 0
            page = []
            for i in range(start+offset, min(start+limit, total)+offset):
                row = dict(Id=str(i))
                if parent != 'box':
                    languages = ('fra','eng') if (i+175)%3 == 0 else ('eng',)
                    row.update(Name=f'Film {i}', MediaSources=[
                        dict(MediaStreams=[dict(Type='Audio', Language=x)]) for x in languages])
                page.append(row)
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(dict(Items=page, TotalRecordCount=total)).encode()
        return response

    media.get_movie_inventory, media.get_show_inventory = movies, shows
    media.get_shows = lambda name, fresh: (shows(name, fresh)[0]['shows'], None)
    media.get_library_episodes = lambda name: ({str(i): {(1,1)} for i in range(1, count+1)}, None)
    tmdb._movie_lookup = lookup
    tmdb._collect_recommendations = lambda key, i, *a, **kw: [
        dict(tmdbId=n+i, name=f'Rec {i}', owned=False, year='2000', releaseDate='2000-01-01')]
    tmdb.get_tv_scan_metadata = lambda i: dict(name=f'Show {i:06}', posterUrl=None, seasons=[1])
    tmdb.get_tv_season_episodes = lambda i, s: [
        dict(episode_number=j, name=f'Ep {j}', air_date='2000-01-01') for j in range(1,11)]

    def checkpoint(obj, attr, label):
        original = getattr(obj, attr)

        def wrapped(*a, **kw):
            job = 'scheduled' if label == 'movie' and current_thread().name == 'planned' else label
            result = original(*a, **kw)
            ids[job] = get_ident()
            arrived[job].set()
            assert release[job].wait(180), job
            return result
        setattr(obj, attr, wrapped)

    def track(obj, attr, label):
        original = getattr(obj, attr)

        def wrapped(*a, **kw):
            try:
                return original(*a, **kw)
            finally:
                done[label].set()
        setattr(obj, attr, wrapped)

    checkpoint(tmdb, 'find_collection_gaps', 'movie')
    checkpoint(tmdb, 'find_tv_recommendation_gaps', 'tv')
    checkpoint(episodes, '_scan', 'episodes')
    # Pause an actual provider page before the size guard can reject the large profile.
    def paged(*a, **kw):
        response = feed(*a, **kw)
        end = int(kw['params']['StartIndex']) + int(kw['params']['Limit'])
        target = (size // 2, '2') if multi else (min(size, 40000), '1')
        if (end, kw['params'].get('ParentId')) == target and kw['params']['IncludeItemTypes']!='Series':
            pause()
        return response

    track(tmdb, '_run_scan', 'movie')
    track(tmdb, '_run_tv_scan', 'tv')
    track(audio, '_drain', 'audio')
    track(scheduler, '_run_movie_scan_job', 'scheduled')
    track(scheduler, '_run_episode_scan_job', 'episodes')

    def read(url):
        response = client.get(url)
        assert response.status_code == 200, url
        return response.json

    def check_gaps(url, expected, library):
        data = read(url)
        assert data['status'] == 'done' and len(data['gaps']) == expected
        assert all(g['tmdbId'] == n+i and g['libraries'] == [library] for i,g in enumerate(data['gaps'],1))
        return data['completed_at']

    with patch.object(requests,'get',paged):
        for hot in (False,True):
            ids = {}
            arrived, release, done = [{j: Event() for j in jobs} for _ in range(3)]
            notifications.reset_mock()
            cancel = case == 'cancel' and hot
            meter = Meter(app.lab_dir.name)
            meter.mark('compute')
            try:
                assert client.post(BASE, json=dict(source='jellyfin',libraryName='Films')).status_code == 200
                if race:
                    Thread(target=scheduler._run_movie_scan_job, name='planned', daemon=True).start()
                else:
                    res = client.post(TV, json=dict(source='jellyfin',libraryName='TV',provider='tmdb'))
                    assert res.status_code == 200, res.json
                if four:
                    Thread(target=scheduler._run_episode_scan_job, daemon=True).start()
                    assert client.post(audio_path + '/scan' + audio_query).status_code == 202
                for j in jobs:
                    assert arrived[j].wait(120), j
                assert len(set(ids.values())) == len(jobs) and not any(e.is_set() for e in done.values())
                meter.mark('live_read')
                assert read(FILMS+'&summary=true')['status'] == 'scanning'
                if not race:
                    assert read(SERIES+'&summary=true')['status'] == 'scanning'
                if four:
                    assert read(audio_path+audio_query+'&summary=true')['progress']
                urls = [FILMS+'&completed=true']
                if not race:
                    urls.append(SERIES+'&completed=true')
                if four:
                    urls.extend([EPISODES, audio_path+audio_query])
                sizes = {}
                for url in urls:
                    r = client.get(url)
                    assert r.status_code == 200
                    sizes[url] = len(r.data)
                    if url == EPISODES:
                        assert r.json['scanning']
                    if hot and url.startswith(FILMS):
                        assert r.json['completed_at'] == previous
                    del r
                if cancel:
                    assert client.post(BASE+'/cancel'+SOURCE).json['cancelled']
                meter.mark('finish')
                if race:
                    first = 'scheduled' if case == 'race_manual_last' else 'movie'
                    release[first].set()
                    assert done[first].wait(120)
            finally:
                for e in release.values():
                    e.set()
            for j in jobs:
                assert done[j].wait(180), j
            phases = meter.finish()
            winner = 'Other' if case == 'race_planned_last' else 'Films'
            stamp = check_gaps(FILMS+'&completed=true', n, winner)
            if hot:
                assert (stamp == previous) == cancel
            previous = stamp
            if cancel:
                assert read(FILMS)['status'] == 'cancelled'
            if not race:
                check_gaps(SERIES+'&completed=true', count, 'TV')
            if four:
                result = read(EPISODES)
                assert not result['scanning'] and not result['error']
                rows = result['result']['shows']
                assert len(rows)==count and all(x['tmdbId']==i and x['missingEpisodeCount']==9
                                                for i,x in enumerate(rows,1))
                del result, rows
                status = read(audio_path+audio_query)
                if case == 'limit':
                    assert status['errorKey']=='audio.error.resultLimit' and not status['result']
                else:
                    rows = status['result']['rows']
                    assert status['lastRun']['status']=='completed' and len(rows)==size
                    for i, row in enumerate(rows):
                        second = bool(multi) and i >= size // 2
                        assert row['id'] == str(i - (size//10 if second else 0))
                        if tv:
                            assert row['library']=='TV' and row['year']==2011 and row['season']==0
                            assert row['seriesId']==str(i//10+int(source=='plex')) and row['episode']==i%10+1
                            assert not row['collections']
                            continue
                        assert row['library'] == ('Anime' if second else 'Films')
                        if source=='plex':
                            assert row['collections'][0]['id']=='lab '+str(i%2)
                            continue
                        assert row['collections'] == [dict(id='box',name='Commun')]
                    del rows
                del status
                notifications.email_tv_completeness.assert_called_once_with(count,0,'TV')
            if race:
                notifications.notify_scan_results.assert_called_once_with(n,count,'Other',media_type='movie')
            assert len(notifications.mock_calls) == int(four or race)
            token = scan_scope.set(scope)
            try:
                history = store.get('scan_history')
                planned = scheduler._load_history()
                assert store.get('last_scan')['libraries'] == [winner]
                assert store.get('last_scan')['completed_at'] == previous
            finally:
                scan_scope.reset(token)
            rounds = 1+int(hot)
            assert len(planned)==rounds*int(four or race)
            assert all(x['status']=='success' and x['missing']==(n if race else count) for x in planned)
            assert len(history)==2*rounds-int(cancel)
            assert sum(x['trigger']=='scheduled' for x in history)==rounds*int(race)
            assert all(x['status']=='success' and x['missing']==len(x['gaps'])==
                       (n if x['mediaType']=='movie' else count) for x in history)
            print(json.dumps(dict(case=variant or multi or case,n=n,hot=hot,phases=phases,threads=len(ids),bytes=sizes,
                                  cancelled=cancel,winner=winner,notifications=len(notifications.mock_calls),
                                  history=len(history),planned=len(planned))),flush=True)
            del history, planned


if __name__ == '__main__':
    if sys.argv[1:] == ['series']:
        for variant in ('plex-tv','plex-movie','emby-tv','jellyfin-tv'):
            for _ in range(3):
                subprocess.run([sys.executable,__file__,'four','10000','',variant],check=True,timeout=420)
    elif sys.argv[1:] == ['multi']:
        for source in ('jellyfin', 'emby'):
            for _ in range(3):
                subprocess.run([sys.executable, __file__, 'four', '10000', source], check=True, timeout=420)
    elif sys.argv[1:] == ['limit-only']:
        for _ in range(3):
            subprocess.run([sys.executable, __file__, 'limit', '100000'], check=True, timeout=420)
    elif len(sys.argv)>1:
        run(sys.argv[1],int(sys.argv[2]), *sys.argv[3:])
    else:
        for case, n in [('pair',10000),('four',10000),('cancel',10000),('race_manual_last',10000),
                        ('race_planned_last',10000),('pair',100000),('four',100000),('limit',100000)]:
            for _ in range(3):
                subprocess.run([sys.executable,__file__,case,str(n)],check=True,timeout=420)
