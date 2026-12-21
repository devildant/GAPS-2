"""Aperçu optionnel sur la boucle locale. Python standard et Docker Compose uniquement."""

import base64
import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1:14277"
ORIGIN = "http://" + HOST
CMD = [
    "docker",
    "compose",
    "--env-file",
    "gaps-lab/lab.env",
    "-p",
    "gaps2-lab",
    "-f",
    "gaps-lab/compose.yaml",
    "run",
    "--rm",
    "-T",
    "lab",
    "bridge",
]
lock = threading.Lock()
views = {
    "movies": "/recommended",
    "tmdb": "/recommended?type=tv&latest=1",
    "tvdb": "/recommended?type=tv&latest=1",
    "episodes": "/tv-completeness",
    "audio-tv": "/audio-languages",
    "audio-movies": "/audio-languages",
    "dashboard": "/",
    "actors": "/actors",
    "similar": "/similar",
    "about": "/about",
    "logs": "/logs",
    "scan-history": "/scan-history",
}
for part in "tmdb imdb tvdb plex jellyfin emby schedule notifications radarr sonarr user-preferences updates".split():
    views["settings/" + part] = "/settings/" + part


class Proxy(BaseHTTPRequestHandler):
    def send(self, status, mime, data):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; script-src-attr 'unsafe-hashes' 'sha256-MhtPZXr7+LpJUY5qtMutB+qWfQtMaPccfe7QXtCcEYc='; connect-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-ancestors 'none'; form-action 'none'; object-src 'none'; base-uri 'self'",
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def serve(self):
        if (
            self.headers.get("Host") != HOST
            or self.headers.get("Origin", ORIGIN) != ORIGIN
            or self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none")
            or (self.command != "GET" and self.headers.get("Origin") != ORIGIN)
        ):
            return self.send_error(403)
        if self.path == "/__lab":
            html = "<meta charset=utf-8><title>GAPS Lab</title><style>body{background:#121c29;color:#fff;font:18px system-ui;margin:3em}a{color:#7ed9f4;display:block;padding:.25em}</style><h1>GAPS Lab</h1><p>Données fictives · Un scénario à la fois · Aucun identifiant réel</p>"
            html += "".join(f'<a href="/__load?view={key}">{key}</a>' for key in views)
            return self.send(200, "text/html; charset=utf-8", html.encode())
        if self.path.startswith("/__load?"):
            name = parse_qs(urlsplit(self.path).query).get("view", [""])[0]
            if name not in views:
                return self.send_error(404)
            self.server.name = name
            self.send_response(303)
            self.send_header("Location", views[name])
            self.end_headers()
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= 262144:
                return self.send_error(413)
            line = json.dumps(
                [
                    self.server.name,
                    self.command,
                    self.path,
                    base64.b64encode(self.rfile.read(size)).decode(),
                ]
            )
            with lock:
                proc.stdin.write(line + "\n")
                proc.stdin.flush()
                status, mime, payload = json.loads(proc.stdout.readline())
            self.send(status, mime, base64.b64decode(payload))
        except (OSError, ValueError):
            self.send_error(502, "Simulation indisponible")

    do_GET = do_POST = do_DELETE = do_PATCH = do_PUT = serve


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 14277), Proxy) as server:
        server.name = "movies"
        with subprocess.Popen(
            CMD, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
        ) as proc:
            try:
                print(ORIGIN + "/__lab", flush=True)
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                proc.stdin.close()
                try:
                    proc.wait(12)
                except subprocess.TimeoutExpired:
                    proc.terminate()
