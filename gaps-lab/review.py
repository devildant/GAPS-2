"""Rapport autonome, sans dépendance distante ni chargement de code depuis les captures."""

import base64
import json
from pathlib import Path


def render(images, issues, errors, tests):
    data = dict(
        tests=tests,
        issues=sorted(issues, key=str),
        errors=errors,
        images={label: base64.b64encode(raw).decode() for label, raw in images},
    )
    payload = json.dumps(data, ensure_ascii=True).replace("<", r"\u003c")
    return (
        Path(__file__).with_suffix(".html").read_text(encoding="utf-8").replace("__LAB_JSON__", payload)
    )
