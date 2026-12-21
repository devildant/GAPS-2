"""Contrôle structurel des routes et liaisons. Une ligne ne prouve pas une interaction."""

import difflib
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from fixtures import PAGES, ROOT

base = ROOT / "frontend/src/app"
routes = (base / "app-routing.module.ts").read_text()
pages = {urlsplit(p).path for p in PAGES.values()}
master = Path(__file__).with_name("angular.txt")


def inventory():
    entries = []
    settings = False
    routed = set()
    for line in routes.splitlines():
        m = re.search(r"path:\s*'([^']*)'", line)
        if not m:
            continue
        path = m[1]
        if "children:" in line:
            settings = True
            continue
        if "redirectTo:" in line:
            entries.append("redirect " + line.strip())
            continue
        routed.add(("/settings/" if settings else "/") + path)
    if routed != pages:
        raise SystemExit("Routes sans parcours ou obsolètes " + str(sorted(routed ^ pages)))
    for path in sorted(routed):
        entries.append("route " + path)
    components = list(base.rglob("*.component.ts"))
    bindings = 0
    for file in sorted(components):
        ts = file.read_text()
        template = file.with_suffix(".html")
        root = str(file.relative_to(base))
        entries.append("component " + root)
        markup = template.read_text() if template.exists() else ts
        markup = re.sub(r"<!--.*?-->", "", markup, flags=re.S)
        matches = re.findall(
            r"""(?<![\w-])(\([\w.:-]+\)|\[\([\w.:-]+\)\]|\[?routerLink\]?)\s*=\s*"([^"]+)" """.strip(),
            markup,
        )
        for (event, body), count in sorted(Counter(matches).items()):
            entries.append(f"{root} x{count} {event} {' '.join(body.split())}")
            bindings += count
    print(
        len(routed),
        "routes",
        len(components),
        "composants",
        bindings,
        "liaisons détectées",
        file=sys.stderr,
    )
    return "\n".join(entries) + "\n"


text = inventory()
if "--inventory" in sys.argv:
    print(text, end="")
elif master.read_text() != text:
    print("Contrat Angular modifié. Ajouter et exécuter les tests correspondants avant validation.")
    print(
        "".join(difflib.unified_diff(master.read_text().splitlines(True), text.splitlines(True)))[:2200]
    )
    sys.exit(1)
