"""Vérifie le contrat de chaque méthode HTTP sur une configuration vierge."""

import json
import re
import sys
from pathlib import Path

from offline import loopback_only, real_app


def probe():
    loopback_only()
    app = real_app()
    client = app.test_client()
    result = {}
    for rule in sorted(app.url_map.iter_rules(), key=lambda x: x.rule):
        if not rule.rule.startswith("/api/"):
            continue
        path = re.sub("<int:[^>]+>", "1", rule.rule)
        path = re.sub("<[^>]+>", "sample", path)
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            key = method + " " + rule.rule
            response = client.open(path, method=method, **({} if method == "GET" else dict(json={})))
            body = response.get_json(silent=True)
            result[key] = [
                response.status_code,
                response.mimetype,
                sorted(body) if isinstance(body, dict) else type(body).__name__,
            ]
    return result


if __name__ == "__main__":
    data = probe()
    if "--inventory" in sys.argv:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        expected = json.loads(Path(__file__).with_name("api.json").read_text())
        diff = [k for k in sorted(data.keys() | expected.keys()) if data.get(k) != expected.get(k)]
        for k in diff:
            print("DIFF", k, expected.get(k), "->", data.get(k))
        print(len(data), "contrats Flask sur configuration vierge.", len(diff), "différences.")
        sys.exit(int(bool(diff)))
