from flask import abort
import tv_demo

def prepare(app,libs,stamp):
    original=tv_demo.shows
    tv_demo.shows="""Breaking Bad|Breaking Bad:2008
L’Attaque des Titans|L’Attaque des Titans:2013
Stranger Things|Stranger Things:2016
"""+tv_demo.shows.replace('Breaking Bad|Breaking Bad:2008|Better Call Saul:2015','Better Call Saul|Better Call Saul:2015')
    rows,_=tv_demo.populate(app,'tmdb')
    tv_demo.shows=original
    rules={(1396,2,1),(1396,2,2),(1429,2,None),(66732,None,None)}
    catalogue={}
    for i,r in enumerate(rows[:56]):
        ident=[1396,1429,66732][i] if i<3 else 900000+i
        meta=dict(tmdbId=ident,name=r['name'],library=libs[1] if i==1 else r['libraries'][0],year=int(r['year']),posterUrl=r['posterUrl'])
        year=r['year']
        parts={1:[('Premier épisode',year+'-09-01',True),('Épisode 2',year+'-09-08',False)]}
        if i==0:
            parts={1:[('Chute libre','2008-01-20',True),('Le Choix','2008-01-27',False),('Dérapage','2008-02-10',False)],2:[('Traqués','2009-03-08',False),('Chasse à l’homme','2009-03-15',False)]}
        elif i==1:
            parts={0:[('Le Carnet d’Ilse','2013-12-09',False)],1:[('À toi qui vis 2 000 ans plus tard','2013-04-07',True),('Ce jour-là','2013-04-14',False)],2:[('Le Titan bestial','2017-04-01',False),('Retour au village','2017-04-08',False)]}
        elif i==2:
            parts={1:[('La Disparition de Will Byers','2016-07-15',False),('La Barjot','2016-07-15',False)]}
        catalogue[ident]=(meta,{s:[dict(number=n,name=t,airDate=d,owned=o) for n,(t,d,o) in enumerate(ep,1)] for s,ep in parts.items()})
    def status(change):
        if change:
            key=change['tmdbId'],change.get('season'),change.get('episode')
            if key[0] not in catalogue: abort(400)
            (rules.add if change['exclude'] else rules.discard)(key)
        excluded=[]
        for ident,s,n in rules:
            meta,seasons=catalogue[ident]
            item=dict(**meta,season=s,episode=n)
            if n:
                ep=seasons[s][n-1]
                item.update(episodeName=ep['name'],airDate=ep['airDate'])
            excluded.append(item)
        visible=[]
        for ident,(meta,seasons) in catalogue.items():
            if (ident,None,None) in rules: continue
            groups=[]
            for s,eps in seasons.items():
                if (ident,s,None) in rules: continue
                keep=[ep for ep in eps if (ident,s,ep['number']) not in rules]
                if keep: groups.append(dict(number=s,episodes=keep,missingCount=sum(not ep['owned'] for ep in keep),wholeSeason=False))
            missing=sum(g['missingCount'] for g in groups)
            if missing: visible.append(dict(**meta,seasons=groups,missingEpisodeCount=missing,affectedSeasonCount=sum(g['missingCount']>0 for g in groups)))
        return dict(scanning=False,error=None,exclusions=excluded,result=dict(shows=visible,checkedCount=len(catalogue),uncheckedCount=0,incompleteCount=len(visible),libraries=libs,completedAt=stamp,includesOwnedEpisodes=True))
    return status
