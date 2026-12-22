from html import escape
from flask import abort

shows = """Breaking Bad|Breaking Bad:2008|Better Call Saul:2015
JAG / NCIS|NCIS:2003|NCIS : Tony & Ziva:2025|NCIS : Origins:2024|NCIS : Sydney:2023*|NCIS : Hawaiʻi:2021*|NCIS : Los Angeles:2009*
New York, police judiciaire|New York, police judiciaire:1990|New York, unité spéciale:1999|New York, section criminelle:2001|New York, cour de justice:2005|Law & Order: Organized Crime:2021
Power|Power:2014|Power Book II: Ghost:2020|Power Book III: Raising Kanan:2021|Power Book IV: Force:2022
Scooby-Doo|Scooby-Doo, où es-tu ?:1969|Quoi d’neuf Scooby-Doo ?:2002|Scooby-Doo : Mystères associés:2010|Trop cool, Scooby-Doo !:2015|Scooby-Doo et Compagnie:2019
Star Trek|Star Trek:1966|Star Trek : La Nouvelle Génération:1987|Star Trek: Deep Space Nine:1993|Star Trek: Voyager:1995|Star Trek: Enterprise:2001|Star Trek: Discovery:2017|Star Trek: Picard:2020|Star Trek: Strange New Worlds:2022|Star Trek: Lower Decks:2020|Star Trek: Prodigy:2021
Star Wars|The Mandalorian:2019|Ahsoka:2023|Le Livre de Boba Fett:2021|Obi-Wan Kenobi:2022|Andor:2022|Skeleton Crew:2024|The Acolyte:2024
Stargate|Stargate SG-1:1997|Stargate Atlantis:2004|Stargate Universe:2009|Stargate Origins:2018
The Walking Dead|The Walking Dead:2010|Fear the Walking Dead:2015|The Walking Dead: World Beyond:2020|Tales of the Walking Dead:2022|The Walking Dead: Dead City:2023|The Walking Dead: Daryl Dixon:2023|The Walking Dead: The Ones Who Live:2024
Transformers|Transformers:1984|Beast Wars:1996|Transformers: Armada:2002|Transformers: Energon:2004|Transformers: Cybertron:2005|Transformers: Animated:2007|Transformers: Prime:2010|Transformers: Rescue Bots:2012|Transformers: Robots in Disguise:2015|Transformers: Cyberverse:2018|Transformers: EarthSpark:2022
Vampire Diaries|Vampire Diaries:2009|The Originals:2013|Legacies:2018
Yellowstone|Yellowstone:2018|1883:2021|1923:2022"""

def populate(app, provider):
    rows, ignored, posters, ids = [], set(), {}, {}
    for j,line in enumerate(shows.splitlines()):
        group,*parts = line.split('|')
        source=parts[0].rsplit(':',1)[0]
        if provider=='tmdb' and group=='Stargate':
            parts.append('Star Trek: Discovery:2017')
        for n,part in enumerate(parts):
            title,year=part.rstrip('*').rsplit(':',1)
            i=ids.setdefault(title,len(ids)+1)
            animated=group in ('Transformers','Scooby-Doo') or title.endswith(('Lower Decks','Prodigy'))
            row=dict(name=title,year=year,owned=n==0,libraries=['Séries animées' if animated else 'Séries'],posterUrl=f'/series/{i}.svg')
            if provider=='tmdb':
                row.update(tmdbId=i,recommendationSource=source)
            else:
                row.update(tvdbId=1000+i,franchiseName=group+' - Franchise')
            if part.endswith('*'): ignored.add(i if provider=='tmdb' else 1000+i)
            rows.append(row)
            h=(j*63+110+n*7)%360
            posters.setdefault(i,f"""<svg xmlns="http://www.w3.org/2000/svg" width="160" height="240">
<defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="hsl({h},55%,16%)"/><stop offset="1" stop-color="hsl({h},85%,65%)"/></linearGradient></defs>
<rect width="160" height="240" fill="url(#g)"/><circle cx="{40+i%8*10}" cy="95" r="44" fill="#ffebbc"/>
<path d="M0 126h22V84h14v60h10V98h22v24h19V65h18v71h13V93h25v46h17v101H0Z" fill="#10182d"/>
<g fill="white" text-anchor="middle" font-family="sans-serif"><text x="80" y="31" font-size="16" letter-spacing="3">{year}</text>
<text x="80" y="186" font-size="{min(20,225//len(group))}" font-weight="bold">{escape(group.upper())}</text>
<text x="80" y="216" font-size="14" letter-spacing="3">TV · {n+1:02d}</text></g></svg>""")
    @app.get('/series/<int:i>.svg')
    def cover(i):
        if i not in posters: abort(404)
        return app.response_class(posters[i], mimetype='image/svg+xml')
    return rows, ignored
