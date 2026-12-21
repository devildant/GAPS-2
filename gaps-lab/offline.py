"""One disposable instance of the real Flask application for local contracts."""

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch


def loopback_only():
    def guard(event, args):
        if event == "socket.getaddrinfo":
            address = args[0]
        elif event in ("socket.connect", "socket.sendto", "socket.bind") and isinstance(args[-1], tuple):
            address = args[-1][0]
        else:
            return
        if address not in ("127.0.0.1", "::1", "localhost", None):
            raise OSError("External networking disabled in GAPS Lab")

    sys.addaudithook(guard)
    patch("requests.sessions.Session.send", new=external).start()


def real_app():
    from app import create_app
    from app.services import config_store as store
    from app.services.schedule_service import BackgroundScheduler

    folder = tempfile.TemporaryDirectory()
    root = Path(folder.name)
    store._DATA_DIR = str(root)
    store._CONFIG_FILE = str(root / "config.enc")
    store._KEY_FILE = str(root / ".config.key")
    store._cache = None
    for key in ("GAPS2_CONFIG_KEY", "GAPS2_CONFIG_KEY_FILE", "GAPS_HTTP_PASSWORD", "GAPS_UPDATES_DIR"):
        os.environ.pop(key, None)
    with patch.object(BackgroundScheduler, "start"):
        app = create_app("production")
    app.lab_dir = folder
    app.plex_service.authenticate = Mock(return_value="https://mock.invalid/oauth")
    app.plex_service.fetch_servers = Mock(return_value=([], None))
    app.plex_service.check_login = Mock(return_value=False)
    return app


def external(session, request, **kwargs):
    import json

    import requests

    root = "https://api.github.com/repos/primetime43/GAPS-2/"
    allowed = {
        root + "releases?per_page=100": [{"tag_name": "v1.0.0", "draft": False, "prerelease": False}],
        root + "commits/develop": {"sha": "a" * 40},
    }
    if request.url not in allowed or request.method != "GET":
        raise AssertionError("Appel HTTP sans doublure")
    r = requests.Response()
    r.url = request.url
    r.status_code = 200
    r._content = json.dumps(allowed[request.url]).encode()
    return r
