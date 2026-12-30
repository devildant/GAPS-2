"""Two overlapping libraries through the real inventory adapters and movie routes."""
import hashlib
import json
import subprocess
import sys
import threading
from types import SimpleNamespace as NS
from unittest.mock import patch
from xml.etree import ElementTree as ET

import requests
from plexapi.library import MovieSection
from memory import real_app, Meter


def run(source, n):
    app = real_app()
    tmdb, media = app.tmdb_service, getattr(app, source + '_service')
    tmdb._api_key = media._api_key = 'fiction'
    names = ['Films', 'Archives']
    libs = [dict(title=name, id=str(j), type='movie') for j, name in enumerate(names)]
    active = media._active_server = dict(server='LAB', serverUrl='http://lab.invalid', libraries=libs)
    media.get_active_server = lambda: active
    media.connection_snapshot = lambda: NS(items_url='mock', api_key='fiction', base_url=active['serverUrl'])
    media.fetch_libraries = lambda **kw: (libs, None)
    client = app.test_client()
    done = threading.Event()
    original = tmdb._run_scan

    def worker(*a, **kw):
        try:
            original(*a, **kw)
        finally:
            done.set()

    tmdb._run_scan = worker
    def mark_before(obj, name, phase):
        old = getattr(obj, name)
        def marked(*a, **kw):
            meter.mark(phase)
            return old(*a, **kw)
        setattr(obj, name, marked)

    mark_before(tmdb, 'start_scan', 'start_scan')
    mark_before(tmdb, 'find_collection_gaps', 'compute')
    mark_before(tmdb, 'persist_last_scan', 'persist')
    from app.services import scan_history
    mark_before(scan_history, 'record', 'history')

    def page(lib, start, limit):
        calls['pages'] += 1
        total = n*6//10
        offset = lib*n*4//10
        return total, range(offset+start+1, offset+min(start+limit,total)+1)

    def get(url, *, params, **kw):
        assert url=='mock' and not kw['allow_redirects']
        total, ids = page(int(params['ParentId']), int(params['StartIndex']), int(params['Limit']))
        items = [dict(Id=str(i), Name=f'Film {i}', ProductionYear=2000, Overview='text '*50,
                      ProviderIds=dict(Tmdb=str(i))) for i in ids]
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(dict(Items=items,TotalRecordCount=total)).encode()
        return response

    def query(url, headers=None, **kw):
        start = int(headers['X-Plex-Container-Start'])
        total, ids = page(int(url.split('/')[3])-1, start, int(headers['X-Plex-Container-Size']))
        root = ET.Element('MediaContainer', offset=str(start), size=str(len(ids)),totalSize=str(total))
        for i in ids:
            row = ET.SubElement(root, 'Video', type='movie', title=f'Film {i}', year='2000',ratingKey=str(i),
                                key='/library/metadata/'+str(i), thumb='/thumb',summary='text '*50)
            ET.SubElement(row,'Guid',id='tmdb://'+str(i))
        return ET.fromstring(ET.tostring(root))
    server = NS(query=query, _baseurl='http://lab.invalid', _token='fiction')
    server.library = NS(section=lambda name: MovieSection(server,ET.Element('Directory',key=str(names.index(name)+1),
                                                                            title=name,type='movie')))
    media._get_server = lambda _: server

    def lookup(key,path,**kw):
        with lock:
            calls['tmdb'] += 1
        i = int(path.split('/')[-1])
        if path.startswith('/movie/'):
            return dict(belongs_to_collection=dict(id=(i-1)//10+1))
        assert path.startswith('/collection/')
        return dict(name=f'Group {i:06}',parts=[
            dict(id=n+j,title=f'Gap {j}',release_date='2000-01-01',poster_path='/lab', overview='bio '*30)
            for j in range((i-1)*10+1,i*10+1)])
    tmdb._movie_lookup = lookup
    lock = threading.Lock()
    base = '/api/recommendations'
    for hot in (False,True):
        calls = dict(tmdb=0,pages=0)
        done.clear()
        meter = Meter(app.lab_dir.name)
        meter.mark('inventory')
        with patch.object(requests,'get',get):
            res = client.post(base+'/scan',json=dict(source=source,libraryNames=names))
            assert res.status_code==200 and res.json['total']==n, res.json
            assert done.wait(300)
        meter.mark('summary')
        path = base+'/scan/progress?completed=true&source='+source
        summary = client.get(path+'&summary=true').json
        assert 'gaps' not in summary and summary['status']=='done', summary
        meter.mark('similar')
        with patch.object(tmdb._session,'get',return_value=NS(status_code=200,json=lambda:dict(total_pages=1,
                results=[dict(id=i,title='Film '+str(i),release_date='2000-01-01') for i in (n, n+1, n)]))):
            similar = client.get(base+'/similar',query_string=dict(source=source,libraryNames=names,movieId=1)).json
            assert [(r['tmdbId'],r['owned']) for r in similar['gaps']]==[(n,True),(n+1,False)], similar
        meter.mark('http')
        response = client.get(path)
        meter.mark('history_get')
        entry = client.get('/api/scan-history?source='+source).json['lastMovie']
        stats = meter.finish()
        assert entry['missing']==n and calls['tmdb']==(0 if hot else n+n//10), calls
        rows = response.json['gaps']
        assert len(rows)==n
        digest = hashlib.sha256()
        for i, row in enumerate(rows,1):
            expected = names[:1] if i<=n*4//10 else names[1:] if i>n*6//10 else sorted(names)
            assert row['tmdbId']==n+i and row['libraries']==expected and not row['owned']
            digest.update(json.dumps(row,sort_keys=True).encode())
        print(json.dumps(dict(source=source,n=n,hot=hot,phases=stats,calls=calls,sha=digest.hexdigest(),
                              http=len(response.data))),flush=True)
        del rows,response


if __name__=='__main__':
    if len(sys.argv)>1:
        run(sys.argv[1],int(sys.argv[2]))
    else:
        for source in ('jellyfin','emby','plex'):
            for _ in range(3):
                subprocess.run([sys.executable,__file__,source,'10000'],check=True,timeout=400)
