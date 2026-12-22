from copy import deepcopy
import tv_demo as covers

def prepare(app,profile,stamp):
    source=covers.shows
    covers.shows="""Breaking Bad|Breaking Bad:2008
L’Attaque des Titans|L’Attaque des Titans:2013
Stranger Things|Stranger Things:2016
"""+source.split('\n',1)[1]
    shows,_=covers.populate(app,'tmdb')
    shows=[m for m in shows if m["name"]>="Breaking Bad" and not m["name"].startswith("Fear the")]
    covers.shows=source
    states={}
    for key,lang in [('sample','fr'),('original','en')]:
        rules={'item/1-1-3':'Dérapage','item/1-1-4':'Retour aux sources','show/1/season/2':'Breaking Bad · Season 2','show/3':'Stranger Things','item/2-2-1':'Le Titan bestial','item/legacy':'X-Files · Archive'} if lang=='fr' else {'show/2':'L’Attaque des Titans'}
        settings=dict(profile,id=key,name='Séries · '+('Français requis' if lang=='fr' else 'VO anglaise requise'),required=[lang],preferred=lang,exclusions=rules)
        def audio(codes):
            unknown='unspecified' if not codes else None
            missing=[lang] if codes and lang not in codes else []
            return dict(languages=codes,missing=missing,missingPreferred=bool(missing),belowMinimum=False,unknown=unknown,status='undetermined' if unknown else 'issues' if missing else 'compliant')
        rows=[]
        for i,m in enumerate(shows[:58],1):
            parts={1:[("Premier épisode",["fr","en"]),("Épisode 2",["en"] if i%4==0 else ["fr","en"])]}
            if i==1:
                parts={1:[("Chute libre",["fr","en"]),("Le Choix",["en"]),("Dérapage",["fr","en"]),("Retour aux sources",["en"])],2:[("Traqués",["en"]),("Chasse à l’homme",["fr","en"])]}
            if i==2:
                parts={1:[("À toi qui vis 2 000 ans plus tard",["fr","ja"]),("Ce jour-là",[])],2:[("Le Titan bestial",["fr","ja"])]}
            if i==3:
                parts={1:[("La Disparition de Will Byers",["fr","en"]),("La Barjot",["en"])]}
            if i==4:
                parts={1:[("Air Force One",["fr","en"]),("Le Dernier Saut",["en","es"])],2:[("La Rançon",[])]}
            for season,eps in parts.items():
                for n,(title,codes) in enumerate(eps,1):
                    eid=f'{i}-{season}-{n}'
                    row=dict(id=eid,title=title,year=int(m['year']),posterUrl=m['posterUrl'],webUrl='/__lab#episode-'+eid,
                             library='Séries animées' if i==2 else m['libraries'][0],
                             seriesId=str(i),seriesTitle=m['name'],season=season,episode=n,collections=[],
                             seriesWebUrl=f'/__lab#serie-{i}',seasonWebUrl=f'/__lab#saison-{i}-{season}',**audio(codes))
                    if i==4 and season==1 and n==1:
                        row.update(versions=[dict(height=2160,**audio(['en'])),dict(height=1080,**audio(['fr','en']))])
                    rows.append(row)
        states[key]=dict(profile=settings,result=dict(settings=deepcopy(settings),versionAware=True,rows=rows,completedAt=stamp,collectionWarning=False))
    return states
