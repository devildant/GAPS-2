"""Audio TV and Plex reference. Synthetic XML traverses the installed PlexAPI."""
import hashlib
import json
import subprocess
import sys
from types import SimpleNamespace as NS
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

import requests
from plexapi.library import MovieSection, ShowSection
from memory import Meter, real_app


def plex(media, n, calls, mark):
    def query(url, headers=None, **kw):
        if url.startswith('/library/metadata/'):
            i = int(url.split('?')[0].split('/')[3])
            typ, start, stop, total = mode[0], i, i+1, 1
            calls['reload'] += 1
        else:
            typ = {'1':'movie','2':'show','4':'episode','18':'collection'}[parse_qs(urlsplit(url).query)['type'][0]]
            start = int(headers['X-Plex-Container-Start'])
            limit = int(headers['X-Plex-Container-Size'])
            total = dict(show=n//10, collection=2).get(typ, n)
            stop = min(start+limit,total)
            mode[0] = typ if typ in ('episode','movie') else mode[0]
            calls['pages'] += 1
            mark(typ)
        root = ET.Element('MediaContainer', size=str(stop-start), offset=str(start), totalSize=str(total))
        for i in range(start,stop):
            key = str(i+1) if typ=='show' else str(i)
            attrs = dict(type=typ, ratingKey=key, key='/library/metadata/'+key, title='Lab '+key,
                         year='2011', thumb='/thumb/'+key)
            if typ in ('show','collection'):
                ET.SubElement(root, 'Directory', **attrs)
                continue
            if typ == 'episode':
                attrs.update(grandparentRatingKey=str(i//10+1), grandparentTitle='Show '+str(i//10),
                             grandparentThumb='/art', parentRatingKey='90', parentIndex='0', index=str(i%10+1))
            item = ET.SubElement(root, 'Video', **attrs)
            if typ == 'movie':
                ET.SubElement(item,'Collection',tag='Lab '+str(i%2))
            for lang in (['eng','fra'] if i%3==0 else ['eng']):
                part = ET.SubElement(ET.SubElement(item,'Media', height='720'),'Part')
                ET.SubElement(part,'Stream',streamType='2',languageCode=lang)
        return ET.fromstring(ET.tostring(root))
    mode = ['movie']
    server = NS(query=query, _baseurl='http://lab.invalid', _token='fiction', machineIdentifier='local')
    def section(name):
        cls = MovieSection if name=='Films' else ShowSection
        return cls(server, ET.Element('Directory',key='1',type='movie' if name=='Films' else 'show',title=name))
    server.library = NS(section=section)
    media._get_server = lambda name: server


def measure(source, kind, n):
    app = real_app()
    media = getattr(app,source+'_service')
    title = 'Films' if kind=='movie' else 'TV'
    libs = [dict(id='1',title=title,type='movie' if kind=='movie' else 'show')]
    active = dict(server='LAB',serverUrl='http://lab.invalid',libraries=libs)
    media.get_active_server = lambda: active
    media._api_key = 'fiction'
    media.connection_snapshot = lambda: NS(base_url=active['serverUrl'],api_key='fiction',items_url='mock')
    media.fetch_libraries = lambda **kw: (libs,None)
    audio = app.audio_analysis_service
    pid = audio.save(source,active,dict(name='LAB',kind=kind,libraries=[title],preferred='fr',
                                       required=['en'],minimum=1,multilingual=True))['id']
    client = app.test_client()
    path = '/api/audio-analysis/'+pid+'?source='+source
    def mark(name):
        if meter.phase != name:
            meter.mark(name)
    def feed(url, *, params, **kw):
        assert url=='mock' and not kw['allow_redirects']
        start, limit = int(params['StartIndex']), int(params['Limit'])
        typ = params['IncludeItemTypes']
        assert typ in ('Series','Episode')
        mark(typ)
        calls['pages'] += 1
        total = n//10 if typ=='Series' else n
        page = []
        for i in range(start,min(start+limit,total)):
            row = dict(Id=str(i),Name='Lab '+str(i),ProductionYear=2011)
            if typ=='Episode':
                row.update(SeriesId=str(i//10),SeriesName='Show '+str(i//10),SeasonId='90',
                           ParentIndexNumber=0,IndexNumber=i%10+1, MediaSources=[
                    dict(MediaStreams=[dict(Type='Audio',Language=x)]) for x in (['eng','fra'] if i%3==0 else ['eng'])])
            page.append(row)
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(dict(Items=page,TotalRecordCount=total)).encode()
        return response

    for hot in (False,True):
        calls = dict(pages=0,reload=0)
        if source=='plex':
            plex(media,n,calls,mark)
        meter = Meter(app.lab_dir.name)
        with patch.object(requests,'get',feed):
            audio.start(source,active,pid,scheduled=True)
        meter.mark('summary')
        summary = client.get(path+'&summary=true').json
        assert 'result' not in summary and summary['lastRun']['status']=='completed', summary
        meter.mark('http')
        response = client.get(path)
        stats = meter.finish()
        result = response.json['result']
        del result['completedAt']
        rows = result.pop('rows')
        assert len(rows)==n and not result['collectionWarning']
        digest = hashlib.sha256(json.dumps(result,sort_keys=True).encode())
        for i,row in enumerate(rows):
            assert row['id']==str(i) and row['year']==2011 and row['status']=='issues', row
            if kind=='tv':
                assert row['seriesId']==str(i//10+int(source=='plex')) and row['season']==0 and row['episode']==i%10+1, row
            else:
                assert row['collections'][0]['id']=='lab '+str(i%2) and row['collections'][0]['posterUrl']
            digest.update(json.dumps(row,sort_keys=True).encode())
        print(json.dumps(dict(source=source,kind=kind,n=n,hot=hot,phases=stats,calls=calls,
                              sha=digest.hexdigest(),http=len(response.data))),flush=True)
        del rows,response,result


if __name__=='__main__':
    if len(sys.argv)>1:
        measure(sys.argv[1],sys.argv[2],int(sys.argv[3]))
    else:
        for source,kind in [('plex','movie'),('plex','tv'),('jellyfin','tv'),('emby','tv')]:
            for n in (1000,10000):
                for _ in range(3):
                    subprocess.run([sys.executable,__file__,source,kind,str(n)],check=True,timeout=300)
