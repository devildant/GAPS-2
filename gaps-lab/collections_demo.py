"""Jeu de démonstration local. Identifiants, notes, affiches et bibliothèques fictifs."""
from html import escape
from flask import abort

# Premier film possédé, * pour les exclusions ; un groupe par collection.
series = """Alien|Alien, le huitième passager:1979|Aliens, le retour:1986|Alien 3:1992|Alien, la résurrection:1997|Prometheus:2012*|Alien: Covenant:2017|Alien: Romulus:2024
Conjuring|Conjuring : Les Dossiers Warren:2013|Conjuring 2 : Le Cas Enfield:2016|Conjuring : Sous l’emprise du Diable:2021|Conjuring : L’Heure du jugement:2025*
Dragons|Dragons:2010|Dragons 2:2014|Dragons 3 : Le Monde caché:2019
Harry Potter|Harry Potter à l’école des sorciers:2001|Harry Potter et la Chambre des secrets:2002|Harry Potter et le Prisonnier d’Azkaban:2004|Harry Potter et la Coupe de feu:2005|Harry Potter et l’Ordre du Phénix:2007|Harry Potter et le Prince de sang-mêlé:2009|Harry Potter et les Reliques de la Mort — Partie 1:2010|Harry Potter et les Reliques de la Mort — Partie 2:2011
Indiana Jones|Les Aventuriers de l’arche perdue:1981|Indiana Jones et le Temple maudit:1984|Indiana Jones et la Dernière Croisade:1989|Indiana Jones et le Royaume du crâne de cristal:2008*|Indiana Jones et le Cadran de la destinée:2023
Jurassic Park|Jurassic Park:1993|Le Monde perdu : Jurassic Park:1997|Jurassic Park III:2001|Jurassic World:2015|Jurassic World : Fallen Kingdom:2018|Jurassic World : Le Monde d’après:2022
Le Seigneur des anneaux|La Communauté de l’anneau:2001|Les Deux Tours:2002|Le Retour du roi:2003
Mad Max|Mad Max:1979|Mad Max 2 : Le Défi:1981|Mad Max : Au-delà du dôme du tonnerre:1985|Mad Max : Fury Road:2015|Furiosa : Une saga Mad Max:2024
Matrix|Matrix:1999|Matrix Reloaded:2003|Matrix Revolutions:2003|Matrix Resurrections:2021*
Mission : Impossible|Mission : Impossible:1996|Mission : Impossible 2:2000|Mission : Impossible 3:2006|Mission : Impossible — Protocole Fantôme:2011|Mission : Impossible — Rogue Nation:2015|Mission : Impossible — Fallout:2018|Mission : Impossible — Dead Reckoning:2023
Retour vers le futur|Retour vers le futur:1985|Retour vers le futur II:1989|Retour vers le futur III:1990*
Shrek|Shrek:2001|Shrek 2:2004|Shrek le troisième:2007|Shrek 4 : Il était une fin:2010
Spider-Man|Spider-Man:2002|Spider-Man 2:2004|Spider-Man 3:2007|Spider-Man: New Generation:2018|Spider-Man: Across the Spider-Verse:2023
Star Wars|Un nouvel espoir:1977|L’Empire contre-attaque:1980|Le Retour du Jedi:1983|La Menace fantôme:1999|L’Attaque des clones:2002|La Revanche des Sith:2005|Le Réveil de la Force:2015|Les Derniers Jedi:2017|L’Ascension de Skywalker:2019
Toy Story|Toy Story:1995|Toy Story 2:1999|Toy Story 3:2010|Toy Story 4:2019*"""

def populate(app):
    movies, excluded, posters = [], set(), {}
    for group_index, line in enumerate(series.splitlines()):
        group, *titles = line.split('|')
        hue = (group_index * 137 + 165) % 360
        for n, part in enumerate(titles):
            i = len(movies) + 1
            if part.endswith('*'):
                excluded.add(i)
            name, year = part.rstrip('*').rsplit(':',1)
            animated = group in ('Dragons','Shrek','Toy Story') or (group == 'Spider-Man' and n >= 3)
            movies.append(dict(tmdbId=i, name=name, year=year, collectionName=group+' — Collection',
                owned=n==0 or (group=="Alien" and n in (2,3,5)), libraries=['Films animés' if animated else 'Films'], posterUrl=f'/demo/{i}.svg',
                voteAverage=round(6+(i*7%30)/10,1),voteCount=800+i*34,genreIds=[16 if animated else 12]))
            posters[i] = f"""<svg xmlns="http://www.w3.org/2000/svg" width="160" height="240" viewBox="0 0 160 240">
<defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="hsl({hue},55%,16%)"/><stop offset="1" stop-color="hsl({hue},75%,50%)"/></linearGradient></defs>
<rect width="160" height="240" fill="url(#g)"/><circle cx="{45+n*9}" cy="98" r="44" fill="#fff3cf"/>
<path d="M0 148 L40 95 L80 150 L130 86 L160 122 V240 H0Z" fill="#102033" opacity=".8"/>
<path d="M0 125 L60 177 L113 134 L160 156 V240 H0Z" fill="#091524"/>
<g fill="white" text-anchor="middle" font-family="sans-serif"><text x="80" y="30" font-size="15" letter-spacing="3">{year}</text>
<text x="80" y="188" font-size="{min(18,226//len(group))}" font-weight="bold">{escape(group.upper())}</text>
<text x="80" y="218" font-size="15" letter-spacing="4">N° {n+1:02d}</text></g></svg>"""
    @app.get('/demo/<int:i>.svg')
    def cover(i):
        if i not in posters: abort(404)
        return app.response_class(posters[i], mimetype='image/svg+xml')
    return movies, excluded
