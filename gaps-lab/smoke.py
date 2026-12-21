"""Contrôle du conteneur applicatif. Utilise seulement sa boucle locale."""
import json
import sys
import time
from urllib.request import urlopen

for attempt in range(45):
    try:
        with urlopen("http://127.0.0.1:4277/", timeout=3) as r:
            assert r.status == 200 and b"<app-root" in r.read()
        with urlopen("http://127.0.0.1:4277/api/about", timeout=3) as r:
            meta = json.load(r)
        assert meta["installType"] == "docker" and meta["commit"] == sys.argv[1]
        print("Interface et /api/about accessibles pour", meta["commit"])
        break
    except OSError:
        if attempt == 44:
            raise
        time.sleep(1)
