"""Rejeu local des cas signalés dans #168, #169, #171, #173 et #174."""

import json
import sys
import tempfile
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests
from app.services import config_store as cs
from app.services.notification_service import NotificationService
from app.services.schedule_service import HISTORY_KEY, ScheduleService
from app.services.tmdb_service import TmdbService
from app.services.tv_completeness import (
    RESULTS_KEY,
    TvCompletenessService,
    server_scope,
)
from offline import loopback_only
from test_tvdb_scan_failures import TvdbScanFailureTests, response

issues = set()


def note(number):
    issues.add(number)


def episodes(target, mode, code, mixed):
    libs = ["Séries", "Séries animées"]
    media = Mock()
    active = {"server": "sample", "token": "dummy"}
    media.get_active_server.return_value = active

    def load(lib, **kwargs):
        i = libs.index(lib) + 1
        return [dict(name=f"Série {i}", tmdbId=i, serverId=str(i), year=2020, libraries=[lib])], None

    media.get_shows.side_effect = load
    media.get_library_episodes.side_effect = lambda lib: ({str(libs.index(lib) + 1): {(1, 1)}}, None)
    scope = server_scope("plex", active, media)
    cfg = {
        "preferences": {"language": "fr"},
        "tmdb_api_key": "fixture",
        "notifications": {"email": {"enabled": True}},
    }
    failed = []

    def fetch(url, **kwargs):
        bad = (
            phase == "failure"
            and (not mixed or "/2/" in url or url.endswith("/2"))
            and (target == "season") == ("/season/" in url)
        )
        if bad:
            failed.append(url)
            if code == "timeout":
                raise requests.Timeout()
        r = requests.Response()
        r.status_code = code if bad else 200
        r.url = url
        r._content = json.dumps(
            {
                "name": "Série",
                "seasons": [{"season_number": 1}],
                "episodes": [
                    {"episode_number": 1 if phase == "complete" else 2, "air_date": "2020-01-01"}
                ],
            }
        ).encode()
        return r

    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(cs, "get", side_effect=cfg.get),
        patch.object(cs, "put", side_effect=cfg.__setitem__),
        patch.object(cs, "data_dir", return_value=tmp),
    ):
        tm = TmdbService("https://tmdb.invalid", "https://images.invalid")
        tm._session.get = Mock(side_effect=fetch)
        ep = TvCompletenessService(tm)
        nt = NotificationService()
        nt._send_email = Mock(return_value=(True, "ok"))
        sc = ScheduleService()
        sc._app = SimpleNamespace(
            tmdb_service=tm, plex_service=media, tv_completeness_service=ep, notification_service=nt
        )
        phase = "first"
        ep.run_scheduled("plex", media, active, libs)
        prior = deepcopy(cfg[RESULTS_KEY][scope])
        assert len(prior["shows"]) == 2
        phase = "failure"
        if mode == "scheduled":
            sc._run_episode_scan(libs, "plex")
            status = cfg[HISTORY_KEY][0]["status"]
        else:
            with patch("app.services.tv_completeness.threading.Thread") as thread:
                ep.start("plex", media, active, libs)
                args = thread.call_args.kwargs
            args["target"](*args["args"])
            status = "error" if ep.status(scope)["error"] else "done"
        assert failed, (target, mode, code)
        result = cfg[RESULTS_KEY][scope]
        print("episodes",target,mode,code,mixed,status,result==prior,nt._send_email.call_count)
        if mode=='scheduled':
            entry=cfg[HISTORY_KEY][0]
            if mixed:
                assert entry['checkedCount']==entry['uncheckedCount']==1
            else:
                assert status=='error' and nt._send_email.call_count==0
        if mixed:
            assert result["checkedCount"] == result["uncheckedCount"] == len(result["shows"]) == 1
            if mode == "scheduled":
                assert nt._send_email.call_count == 1
                assert "could not be checked" in str(nt._send_email.call_args)
                if status == "success":
                    note(174)
                else:
                    assert status == "partial"
        elif code == 404 and (result != prior or status == "success"):
            note(173)
        else:
            assert result == prior and status not in ("success", "done")
        phase = "complete"
        ep.run_scheduled("plex", media, active, libs)
        good = cfg[RESULTS_KEY][scope]
        assert good["checkedCount"] == 2 and not good["shows"] and not good["uncheckedCount"]
        tm._session.close()


def tvdb(mode, code):
    t = TvdbScanFailureTests()
    t.setUp()
    try:
        notifications = Mock()
        sc = ScheduleService()
        sc._app = SimpleNamespace(
            tvdb_service=t.service,
            tmdb_service=Mock(),
            plex_service=Mock(),
            notification_service=notifications,
        )
        inventory = {s["libraries"][0]: {"shows": [s], "tvdbIds": [s["tvdbId"]]} for s in t.shows}
        t.responses["/series/2/extended"] = requests.Timeout() if code == "timeout" else response(code)
        with patch(
            "app.services.schedule_service.load_scan_library_cache", return_value=(inventory, None)
        ):
            for step in range(3):
                if step == 2:
                    t.responses["/series/2/extended"] = response(
                        200, {"name": "Second show", "lists": []}
                    )
                if mode == "manual":
                    progress = t.run_manual()
                    status = progress["status"]
                    if step<2:
                        assert status=="done" and "1 of 2 shows checked" in progress["scan_warning"]
                        assert t.saved['scan_history'][0]['status']=='partial'
                    else:
                        assert not progress["scan_warning"]
                else:
                    sc._run_tv_scan(t.libraries, "plex")
                    status = t.saved[HISTORY_KEY][0]["status"]
                ids = {g["tvdbId"] for g in t.saved["last_tv_scan_tvdb"]["gaps"] if not g.get("owned")}
                if step == 2:
                    assert status in ("success", "done") and ids == {3, 4}
                elif status == "error" and ids == {99}:
                    assert not notifications.notify_scan_results.called
                    note(171)
                else:
                    assert status==("done" if mode=="manual" else "partial") and ids=={3,4}
                    assert t.saved["last_tv_scan_tvdb"]["last_verified"]==t.prior
                    if mode=='scheduled':
                        assert notifications.notify_scan_results.call_args.kwargs['unchecked_items']==1
                print('tvdb',mode,code,step,status,ids)
    finally:
        t.doCleanups()


if __name__ == "__main__":
    loopback_only()
    count = 0
    for mode in ("manual", "scheduled"):
        for code in (404, 429, 503, "timeout"):
            tvdb(mode, code)
            count += 1
            for kind in ("series", "season"):
                episodes(kind, mode, code, True)
                count += 1
                if code in (404, 503):
                    episodes(kind, mode, code, False)
                    count += 1
    print(count, "scénarios de scan exécutés. Écarts", sorted(issues))
    sys.exit(2 if issues else 0)
