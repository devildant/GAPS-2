from copy import deepcopy
import collections_demo as covers

titles="""Dune|Dune : Deuxième partie:2024|Dune:2021
Spider-Man|Spider-Man : Across the Spider-Verse:2023|Spider-Man : No Way Home:2021|Spider-Man : Into the Spider-Verse:2018|Spider-Man : Homecoming:2017
Toy Story|Toy Story:1995|Toy Story 2:1999
Tomb Raider|Tomb Raider:2018|Lara Croft : Tomb Raider:2001
Tron|Tron:1982|Tron : L’Héritage:2010
X-Men|X-Men:2000|X-Men 2:2003"""
singles="""Spotlight:2015|Stand by Me:1986|Stardust:2007|Starman:1984|Stoker:2013|Strange Days:1995|Sunshine:2007|Sur mes lèvres:2001|Syriana:2005|Taxi Driver:1976|Tenet:2020|The Artist:2011|The Big Short:2015|The Big Lebowski:1998|The Fall:2006|The Father:2020|The Fountain:2006|The Game:1997|The Grand Budapest Hotel:2014|The Hours:2002|The Lobster:2015|The Martian:2015|The Menu:2022|The Prestige:2006|The Revenant:2015|The Social Network:2010|The Truman Show:1998|Titanic:1997|Tomorrowland:2015|Traffic:2000|True Grit:2010|Un prophète:2009|Unbreakable:2000|Under the Skin:2013|Us:2019|V pour Vendetta:2005|Vanilla Sky:2001|Vice:2018|Victoria:2015|Volver:2006|WALL-E:2008|Watchmen:2009|Whiplash:2014|Wild:2014|Wind River:2017|Witness:1985|Wonder:2017|Yesterday:2019|Zodiac:2007|Zootopie:2016"""

def prepare(app,profile,stamp):
    old=covers.series
    covers.series=titles+'\n'+'\n'.join(part.rsplit(':',1)[0]+'|'+part for part in singles.split('|'))
    movies,_=covers.populate(app)
    covers.series=old
    states={}
    for key,lang in [('sample','fr'),('original','en')]:
        rules={'collection/Tron':'Tron','item/5':movies[4]['name'],'item/6':movies[5]['name'],'item/old':'Voyage oublié','collection/X-Men':'X-Men'} if lang=='fr' else {'collection/Dune':'Dune'}
        settings=dict(profile,id=key,name='Films · '+('Français requis' if lang=='fr' else 'VO anglaise requise'),required=[lang],preferred=lang,exclusions=rules)
        def audio(codes):
            unknown='unspecified' if not codes else None
            missing=[lang] if codes and lang not in codes else []
            return dict(languages=codes,missing=missing,missingPreferred=bool(missing),belowMinimum=False,unknown=unknown,status='undetermined' if unknown else 'issues' if missing else 'compliant')
        rows=[]
        for m in movies:
            i=m['tmdbId']
            group=m['collectionName'].split(' — ')[0]
            codes=[[],['fr','en'],['en'],['fr','en'],['en','es'],['fr','en'],['fr'],['en']][(i-1)%8]
            row=dict(id=str(i),title=m['name'],year=int(m['year']),posterUrl=m['posterUrl'],webUrl='/__lab#film-'+str(i),
                     library='Films animés' if i in (3,5,7,8) or m['name'] in ('WALL-E','Zootopie') else 'Films',
                     seriesId=None,seriesTitle=None,season=None,episode=None,collections=[dict(id=group,name=group)] if i<=14 else [],**audio(codes))
            if i in (2,12):
                row.update(versions=[dict(height=2160,**audio(['en'])),dict(height=1080,**audio(['fr','en']))])
            rows.append(row)
        states[key]=dict(profile=settings,result=dict(settings=deepcopy(settings),versionAware=True,rows=rows,completedAt=stamp,collectionWarning=False))
    return states
