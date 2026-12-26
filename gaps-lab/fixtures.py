"""Contrats HTTP du laboratoire. Aucun transfert vers un service distant."""

from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from app.frontend import serve_frontend
from flask import Flask, abort, jsonify, request

ROOT = Path(__file__).resolve().parents[1]
STAMP = "2026-01-02T10:00:00Z"
LAB_NOW = datetime.fromisoformat(STAMP)
PAGES = {
    "movies": "/recommended",
    "tmdb": "/recommended?type=tv&latest=1",
    "tvdb": "/recommended?type=tv&latest=1",
    "episodes": "/tv-completeness",
    "audio-movies": "/audio-languages",
    "audio-tv": "/audio-languages",
    "dashboard": "/",
}


SETTINGS = [
    "tmdb",
    "imdb",
    "tvdb",
    "plex",
    "jellyfin",
    "emby",
    "schedule",
    "notifications",
    "radarr",
    "sonarr",
    "user-preferences",
    "updates",
]
MORE = ["actors", "similar", "about", "logs", "scan-history"] + ["settings/" + k for k in SETTINGS]
PAGES.update({key: "/" + key for key in MORE})


def fixture(name, scenario=None):
    from offline import real_app

    if name not in PAGES:
        raise ValueError(name)
    app = Flask(__name__, static_folder=None)
    app.unhandled = []
    backend = real_app() if name in MORE or name=='dashboard' else None
    if name in ('dashboard','settings/schedule'):
        from types import SimpleNamespace
        from unittest.mock import Mock
        sc=backend.schedule_service
        fake=Mock()
        fake.get_active_server.return_value={'server':'mock'}
        sc._app=SimpleNamespace(plex_service=fake,tv_completeness_service=Mock(),notification_service=Mock())
        sc._app.tv_completeness_service.run_scheduled.return_value=({'incompleteCount':0,'checkedCount':1,'uncheckedCount':1},None)
        backend.plex_service.get_active_server=fake.get_active_server
        with patch("app.services.schedule_service.datetime", wraps=datetime) as clock:
            clock.now.return_value = LAB_NOW
            sc._run_for_connection(sc._run_episode_scan, ['Séries','Anime'],'plex')
        sc._app=backend
        assert backend.test_client().get('/api/schedule').get_json()['run_history'][0]['status']=='partial'
    tv = name in ("tmdb", "tvdb", "episodes", "audio-tv")
    provider = "tvdb" if name == "tvdb" else "tmdb"
    kind = "tv" if tv else "movie"
    libs = ["Séries", "Séries animées"] if tv else ["Films", "Films animés"]
    library = lambda i: libs[(i - 1) % 2]
    title = lambda i: (
        f"{i:03d} • Cinéma & aventures — " + ("Titre très long " * 6 if i % 11 == 1 else "Été")
    )
    group = lambda i: f"Saga {i:03d}" if scenario == "cards" else ("Horizon" if i % 2 else "Orbite")
    source = dict(
        server="GAPS LAB", libraries=[dict(title=s, type="show" if tv else "movie") for s in libs]
    )
    per_tab = 125 if scenario == "cards" else 51
    ids = range(1, 2 * per_tab + 1)
    ignored = set(range(per_tab + 1, 2 * per_tab + 1))
    gaps = [
        dict(
            tmdbId=i,
            tvdbId=i,
            name=title(i),
            libraries=[library(i)],
            collectionName=group(i),
            recommendationSource=group(i),
            franchiseName=group(i),
            owned=False,
            year=str(2020 - i % 20),
            posterUrl="/lab-poster.svg" if i % 3 else None,
        )
        for i in ids
    ]
    demo = name == "movies" and scenario == "collections"
    if name in ("tmdb","tvdb") and scenario=="series":
        from tv_demo import populate
        demo=True
        gaps, ignored=populate(app,provider)
        ids={row["tvdbId" if provider == "tvdb" else "tmdbId"] for row in gaps}
    elif demo:
        from collections_demo import populate
        gaps, ignored = populate(app)
        ids = range(1,len(gaps)+1)
    if scenario == "shared":
        ignored.update([1, 2, 999])
        for item in gaps:
            i = item["tmdbId"]
            item["libraries"] = libs if i == 52 else [libs[0] if i >= 52 else libs[1]]
            for key in ("franchiseName", "recommendationSource", "collectionName"):
                item[key] = "Alpha"
    if scenario == "history-fr":
        result = backend.test_client().post("/api/preferences", json={"language": "fr"})
        assert result.status_code == 200 and result.get_json()["language"] == "fr"
    profile = dict(
        id="sample",
        name="GAPS Lab",
        kind=kind,
        libraries=libs,
        preferred="fr",
        required=[],
        minimum=1,
        multilingual=False,
        schedule=None,
        exclusions={"item/" + str(i): title(i) for i in range(1, per_tab + 1)},
    )
    rows = [
        dict(
            id=str(i),
            title=title(i),
            year=2019,
            library=library(i),
            posterUrl=None,
            seriesId=f"s{i}" if tv else None,
            seriesTitle="Série " + title(i) if tv else None,
            season=1 if tv else None,
            episode=1 if tv else None,
            collections=[] if tv else [dict(id=f"m{i}", name="Saga " + str(i))],
            languages=["en"],
            missing=[],
            unknown=None,
            status="issues",
            missingPreferred=True,
            belowMinimum=False,
        )
        for i in ids
    ]
    shows = [
        dict(
            tmdbId=i,
            name=title(i),
            library=library(i),
            year=2019,
            missingEpisodeCount=1,
            affectedSeasonCount=1,
            seasons=[
                dict(
                    number=1,
                    wholeSeason=False,
                    missingCount=1,
                    episodes=[dict(number=1, name="Départ", airDate="2019-01-01", owned=False)],
                )
            ],
        )
        for i in ids
    ]

    if name=="episodes" and scenario=="episodes":
        from episodes_demo import prepare
        demo=True
        episode_status=prepare(app,libs,STAMP)

    if scenario in ("sound","sound-tv"):
        if scenario=="sound-tv": from sound_tv import prepare
        else: from audio_demo import prepare
        demo=True
        audio_states=prepare(app,profile,STAMP)

    @app.after_request
    def headers(r):
        r.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; script-src-attr 'unsafe-hashes' 'sha256-MhtPZXr7+LpJUY5qtMutB+qWfQtMaPccfe7QXtCcEYc='; img-src 'self' data: blob:; "
            "style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'none'; object-src 'none'"
        )
        r.headers["Referrer-Policy"] = "no-referrer"
        return r

    @app.get("/lab-poster.svg")
    def poster():
        return app.response_class(
            '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="150">'
            '<rect width="100" height="150" fill="#184764"/>'
            '<text x="12" y="80" fill="white">LAB</text></svg>',
            mimetype="image/svg+xml",
        )

    @app.get("/")
    @app.get("/<path:path>")
    def front(path=""):
        if path.startswith("api/"):
            abort(404)
        return serve_frontend(str(ROOT / "frontend/dist/gaps-2"), path)

    @app.route("/api/<path:key>", methods=["GET", "PUT", "POST", "DELETE", "PATCH"])
    def api(key):
        data = request.get_json(silent=True) or {}
        method = request.method
        read = method == "GET"
        if name == "settings/user-preferences" and method == "POST" and key == "preferences":
            return backend.test_client().post("/api/preferences", json=data)
        if (
            backend
            and read
            and key
            in (
                "about",
                "updates",
                "updates/releases",
                "updates/develop",
                "notifications",
                "preferences",
                "schedule",
                "imdb/status",
                "imdb/config",
                "tmdb/status",
                "radarr/config",
                "sonarr/config",
                "tvdb/config",
            )
        ):
            if key == "updates/develop":
                # Keep the real monotonic clock for cache expiration.
                import time
                with patch("app.blueprints.updates.time", wraps=time) as clock:
                    clock.time.return_value = LAB_NOW.timestamp()
                    return backend.test_client().get("/api/" + key)
            return backend.test_client().get("/api/" + key)
        if (
            name.startswith("settings/")
            and read
            and key.endswith("active-server")
            and name != "settings/schedule"
        ):
            return {}
        if name == "scan-history" and key == "scan-history":
            return dict(
                history=[
                    dict(
                        id=str(i),
                        mediaType=k,
                        timestamp=STAMP,
                        library="Film Lab",
                        libraries=["Films"],
                        missing=2,
                        totalOwned=42,
                        source="plex",
                        trigger="manual",
                        status="success",
                        server="GAPS LAB",
                    )
                    for i, k in enumerate(["movie", "tv"])
                    if request.args.get("mediaType", k) == k
                ]
            )
        if read and key in ("actors/popular", "actors/search"):
            return dict(results=[dict(id=11, name="Camille Lab", profileUrl=None, knownFor="Horizon")])
        if read and key == "actors/11/gaps":
            return dict(actor=dict(id=11, name="Camille Lab"), gaps=gaps[:3])
        if read and key in ("libraries/movies", "libraries/shows"):
            return dict(movies=gaps[:3], shows=gaps[:3])
        if read and key in ("recommendations/similar", "recommendations/similar/tv"):
            return dict(gaps=gaps[3:6])
        if method == "POST" and key == "plex/test-active":
            return dict(success=True)
        if read and key in ("radarr/config", "sonarr/config"):
            return dict(enabled=False)
        if read and key == "plex/active-server":
            return source
        if key == "preferences" and method in ("GET", "PUT", "POST", "PATCH"):
            return dict(
                tvMetadataProvider=provider,
                language="fr" if demo or scenario == "cards" else "en",
                missingFilters=dict(view="missing" if demo else "all", sortBy="default" if demo else "name", sortDirection="asc"),
            )
        if read and key == "tvdb/config":
            return dict(enabled=True, selected_enabled=True, provider=provider)
        if read and key in ("recommendations/scan/progress", "tvdb/scan/progress"):
            return dict(
                status="done",
                processed=len(gaps),
                total=len(gaps),
                current_movie="",
                collections_found=15 if demo else 2,
                provider=provider,
                gaps=gaps,
                total_owned=sum(g["owned"] for g in gaps) if demo else 2,
                libraries=libs,
                completed_at=STAMP,
                rating_filter_complete=True,
                scan_warning=None,
                error=None,
            )
        if key in ("recommendations/ignored", "tvdb/ignored") and method in ("GET", "POST", "DELETE"):
            if not read:
                part = "tvdbId" if provider == "tvdb" else "tmdbId"
                affected = set(data.get(part + "s") or [data.get(part)])
                if not affected or not affected.issubset(ids):
                    abort(400)
                (ignored.update if method == "POST" else ignored.difference_update)(affected)
            return dict(ignored=sorted(ignored))
        if (key == "tv-completeness" and read) or (
            key == "tv-completeness/exclusions" and method == "PUT"
        ):
            if scenario=="episodes": return episode_status(None if read else data)
            if not read:
                if data.get("tmdbId") not in ids or data.get("season") is not None:
                    abort(400)
                (ignored.add if data["exclude"] else ignored.discard)(data["tmdbId"])
            visible = [s for s in shows if s["tmdbId"] not in ignored]
            return dict(
                scanning=False,
                error=None,
                exclusions=[
                    dict(tmdbId=i, name=title(i), library=library(i), season=None, episode=None)
                    for i in sorted(ignored)
                ],
                result=dict(
                    shows=visible,
                    checkedCount=2 * per_tab,
                    uncheckedCount=0,
                    incompleteCount=len(visible),
                    libraries=libs,
                    completedAt=STAMP,
                    includesOwnedEpisodes=True,
                ),
            )
        if scenario in ("sound","sound-tv") and key.startswith("audio-analysis"):
            if read and key=="audio-analysis":
                return dict(profiles=[s["profile"] for s in audio_states.values()],languages=[dict(code="fr",name="French"),dict(code="en",name="English"),dict(code="es",name="Spanish")])
            state=audio_states.get(key.split("/")[1])
            if state and read: return state
            if state and method=="PUT" and key.endswith("/exclusions"):
                rules=state["profile"]["exclusions"]
                k=data["key"]
                if data["excluded"]:
                    if k.startswith("show/"):
                        rules[k]=next(m["seriesTitle"] for m in state["result"]["rows"] if m["seriesId"]==k.split("/")[1])
                    else: rules[k]=next((m["title"] for m in state["result"]["rows"] if k=="item/"+m["id"]),k.split("/",1)[1])
                else: rules.pop(k,None)
                return rules
        if read and key == "audio-analysis":
            return dict(
                profiles=[profile],
                languages=[dict(code="fr", name="French"), dict(code="en", name="English")],
            )
        if read and key == "audio-analysis/languages":
            return jsonify([])
        if read and key == "audio-analysis/sample":
            return dict(
                profile=profile,
                result=dict(
                    settings=profile,
                    versionAware=True,
                    rows=rows,
                    completedAt=STAMP,
                    collectionWarning=False,
                ),
            )
        if method == "PUT" and key == "audio-analysis/sample/exclusions":
            k = data["key"]
            if data["excluded"]:
                profile["exclusions"][k] = k
            else:
                profile["exclusions"].pop(k, None)
            return profile["exclusions"]
        if read and key == "schedule":
            return dict(
                episodes=dict(enabled=True, preset="daily", libraries=libs),
                run_history=[
                    dict(
                        timestamp=STAMP,
                        mediaType="episodes",
                        status="success",
                        missing=0,
                        total_owned=1,
                        message="1 shows could not be checked.",
                    )
                ],
            )
        if read and key == "logs":
            entries = [
                dict(timestamp=STAMP, level=k, message="LAB " + k, logger="test")
                for k in ("INFO", "ERROR")
            ]
            return dict(
                entries=[
                    e
                    for e in entries
                    if not request.args.get("level") or request.args.get("level") == e["level"]
                ]
            )
        if read and key in ("scan-history", "history"):
            return dict(history=[])
        if read and key in ("tmdb/genres", "tmdb/tv-genres", "tmdb/genres/tv"):
            return jsonify(genres=[dict(id=12,name="Aventure"),dict(id=16,name="Animation")] if demo else [])
        if read and key in (
            "jellyfin/active-server",
            "emby/active-server",
            "radarr/status",
            "sonarr/status",
            "tmdb/status",
            "imdb/status",
            "plex/status",
            "updates/status",
            "about",
            "version",
        ):
            return {}
        app.unhandled.append((method, key))
        return dict(error="Missing laboratory fixture"), 501

    return app
