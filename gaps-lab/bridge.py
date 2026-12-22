"""Client Flask en mémoire, transport sur stdin/stdout de Docker uniquement."""

import base64
import json
import sys
from urllib.parse import urlsplit

from fixtures import PAGES, fixture
from offline import loopback_only

if __name__ == "__main__":
    loopback_only()
    wire = sys.stdout
    sys.stdout = sys.stderr
    current = None
    for line in sys.stdin:
        result = [400, "text/plain", ""]
        try:
            name, method, path, body = json.loads(line)
            url = urlsplit(path)
            if name not in PAGES or url.netloc or url.scheme or not path.startswith("/"):
                raise ValueError()
            if current != name:
                scenario = {
                    "audio-tv": "sound-tv", "audio-movies": "sound",
                    "episodes": "episodes", "movies": "collections",
                    "tmdb": "series", "tvdb": "series",
                }.get(name)
                app = fixture(name, scenario)
                client = app.test_client()
                current = name
            if url.path == "/__lab.js":
                js = """for(const t of ['tv','movies'])localStorage.setItem('gaps-missing-'+t+'-result-view','table');
                document.addEventListener('click',e=>{const a=e.target.closest('a[href]');if(a && a.origin!==location.origin && !a.href.startsWith('blob:'))e.preventDefault()},true);"""
                result = [200, "application/javascript", base64.b64encode(js.encode()).decode()]
            else:
                r = client.open(
                    path, method=method, data=base64.b64decode(body), content_type="application/json"
                )
                payload = r.get_data()
                if r.mimetype == "text/html" and r.status_code == 200:
                    payload = payload.replace(b"</head>", b'<script src="/__lab.js"></script></head>')
                result = [r.status_code, r.content_type, base64.b64encode(payload).decode()]
                r.close()
        except Exception as exc:
            print("Erreur de simulation", type(exc).__name__, file=sys.stderr)
        print(json.dumps(result), file=wire, flush=True)
