"""Single-library cold/warm pilot. Run identically against the baseline and candidate."""
import hashlib
import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import requests
from memory import Meter, real_app
from app.services import config_store as store


def measure(n):
    app = real_app()
    media = app.jellyfin_service
    libs = [dict(id='1', title='Films', type='movie')]
    active = media._active_server = dict(server='LAB', serverUrl='http://lab.invalid', libraries=libs)
    media._api_key = 'fiction'
    media.connection_snapshot = lambda: SimpleNamespace(base_url=active['serverUrl'], api_key='fiction', items_url='mock')
    media.fetch_libraries = lambda **kw: (libs, None)
    audio = app.audio_analysis_service
    pid = audio.save('jellyfin', active, dict(name='LAB', kind='movie', libraries=['Films'],
                                             preferred='fr', required=['en'], minimum=1, multilingual=True))['id']
    client = app.test_client()
    path = '/api/audio-analysis/' + pid + '?source=jellyfin'

    def feed(url, *, params, **kw):
        assert url == 'mock' and not kw['allow_redirects']
        start, limit = int(params['StartIndex']), int(params['Limit'])
        assert limit in (500, 1000)
        calls.append(limit)
        total = n
        if params['IncludeItemTypes'] == 'BoxSet':
            if meter.phase != 'collections':
                meter.mark('collections')
            total, page = 1, [dict(Id='box', Name='Commun')]
        else:
            assert params['ParentId'] in ('1', 'box')
            page = []
            for i in range(start, min(start+limit, n)):
                row = dict(Id=str(i))
                if params['ParentId'] == '1':
                    languages = ('fra','eng') if (i+175)%3 == 0 else ('eng',)
                    row.update(Name=f'Film {i}', MediaSources=[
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
            audio.start('jellyfin', active, pid, scheduled=True)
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
                    assert row['id'] == str(i) and row['collections'] == [dict(id='box',name='Commun')]
                    assert row['status']=='issues' and row['library']=='Films'
                    digest.update(json.dumps(row,sort_keys=True).encode())
                digest.update(json.dumps(result,sort_keys=True).encode())
            print(json.dumps(dict(n=n, hot=hot, phases=stats, calls=len(calls), batch=max(calls),
                                  sha=digest.hexdigest(), http=len(response.data))), flush=True)
            del response, result


if __name__ == '__main__':
    if len(sys.argv)>1:
        measure(int(sys.argv[1]))
    else:
        for n in (10000, 40000, 100000):
            for _ in range(3):
                subprocess.run([sys.executable, __file__, str(n)], check=True, timeout=180)
