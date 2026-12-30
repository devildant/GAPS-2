"""Shared movies in two libraries, cold/warm pilot. Run identically against the baseline and candidate."""
import hashlib
import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import requests
from memory import Meter, real_app
from app.services import config_store as store


def measure(n, source):
    app = real_app()
    media = getattr(app, source + '_service')
    libs = [dict(id='1', title='Films', type='movie'), dict(id='2', title='Films animés', type='movie')]
    active = media._active_server = dict(server='LAB', serverUrl='http://lab.invalid', libraries=libs)
    media._api_key = 'fiction'
    media.connection_snapshot = lambda: SimpleNamespace(base_url=active['serverUrl'], api_key='fiction', items_url='mock')
    media.fetch_libraries = lambda **kw: (libs, None)
    audio = app.audio_analysis_service
    pid = audio.save(source, active, dict(name='LAB', kind='movie', libraries=[lib['title'] for lib in libs],
                                             preferred='fr', required=['en'], minimum=1, multilingual=True))['id']
    client = app.test_client()
    path = '/api/audio-analysis/' + pid + '?source=' + source

    def feed(url, *, params, **kw):
        assert url == 'mock' and not kw['allow_redirects']
        start, limit = int(params['StartIndex']), int(params['Limit'])
        assert limit in (500, 1000)
        assert kw['headers'] == media.connection_headers('fiction')
        calls.append(limit)
        total = n
        if params['IncludeItemTypes'] == 'BoxSet':
            if meter.phase != 'collections':
                meter.mark('collections')
            total, page = 2, [dict(Id=g, Name='Commun') for g in ('box','other')]
        else:
            parent = params['ParentId']
            total, offset = {'1':(n//2, 0), '2':(n//2, n*4//10),
                             'box':(n*9//10, 0), 'other':(n//10, n*4//10)}[parent]
            page = []
            for i in range(start+offset, min(start+limit, total)+offset):
                row = dict(Id=str(i))
                if parent in ('1','2'):
                    languages = ('fra','eng') if (i+175)%3 == 0 else ('eng',)
                    row.update(Name=f'Film {i} ({parent})', MediaSources=[
                        dict(MediaStreams=[dict(Type='Audio', Language=x)]) for x in languages])
                page.append(row)
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(dict(Items=page, TotalRecordCount=total)).encode()
        return response

    original = store.put
    def write(key, value):
        if key.startswith('audio_scan_result_') or key == 'audio_scan_profiles':
            meter.mark('publish')
        return original(key, value)

    with patch.object(requests,'get',feed), patch.object(store,'put',write):
        for hot in (False, True):
            calls = []
            meter = Meter(app.lab_dir.name)
            meter.mark('inventory_classify')
            audio.start(source, active, pid, scheduled=True)
            meter.mark('summary')
            summary = client.get(path + '&summary=true')
            assert summary.status_code == 200 and 'result' not in summary.json
            failed = n == 100000
            assert summary.json['lastRun']['status'] == ('failed' if failed else 'completed'), summary.json
            assert summary.json['errorKey'] == ('audio.error.resultLimit' if failed else None)
            meter.mark('http')
            response = client.get(path)
            stats = meter.finish()
            assert response.status_code == 200
            result = response.json['result']
            assert (result is None) == failed
            digest = hashlib.sha256()
            if result:
                del result['completedAt']
                assert len(result['rows']) == n and not result['collectionWarning']
                for i, row in enumerate(result.pop('rows')):
                    lib = int(i >= n//2)
                    identity = i - lib * (n//10)
                    groups = ['box', 'other'] if n*4//10 <= identity < n//2 else ['box']
                    assert row['id'] == str(identity) and row['title'] == f'Film {identity} ({lib+1})'
                    assert row['collections'] == [dict(id=g,name='Commun') for g in groups]
                    assert row['status']=='issues' and row['library']==libs[lib]['title']
                    digest.update(json.dumps(row,sort_keys=True).encode())
                digest.update(json.dumps(result,sort_keys=True).encode())
            print(json.dumps(dict(source=source, n=n, hot=hot, phases=stats, calls=len(calls), batch=max(calls),
                                  sha=digest.hexdigest(), http=len(response.data))), flush=True)
            del response, result


if __name__ == '__main__':
    if len(sys.argv)>1:
        measure(int(sys.argv[1]), sys.argv[2])
    else:
        for n in (10000, 40000, 100000):
            for source in ('jellyfin', 'emby'):
                for _ in range(3):
                    subprocess.run([sys.executable, __file__, str(n), source], check=True, timeout=180)
