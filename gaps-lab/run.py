"""Le bilan distingue régression, anomalie fonctionnelle et contrôle réussi."""

import os
import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
py = sys.executable
mode = sys.argv[1]
if mode == 'series-overlap':
    os.execv(py, [py, 'gaps-lab/overlap.py', 'series'])
if mode == 'films':
    os.execv(py, [py, 'gaps-lab/films.py'])
if mode == 'series':
    os.execv(py, [py, 'gaps-lab/series.py'])
if mode == 'multi-overlap':
    os.execv(py, [py, 'gaps-lab/overlap.py', 'multi'])
if mode == 'multi':
    os.execv(py, [py, 'gaps-lab/multi.py'])
if mode == 'pilot':
    os.execv(py, [py, 'gaps-lab/pilot.py'])
if mode == 'overlap-limit':
    os.execv(py, [py, 'gaps-lab/overlap.py', 'limit-only'])
if mode == 'overlap':
    os.execv(py, [py, 'gaps-lab/overlap.py'])
if mode == 'memory':
    os.execv(py, [py, 'gaps-lab/memory.py'])
if mode == "bridge":
    os.execv(py, [py, "gaps-lab/bridge.py"])
if mode == "report":
    os.execv(py, [py, "gaps-lab/browser.py", "--html"])
groups = [
    ("inventory", ".", [py, "gaps-lab/inventory.py"]),
    ("api", ".", [py, "gaps-lab/contracts.py"]),
    (
        "back",
        "backend",
        [
            py,
            "-m",
            "coverage",
            "run",
            "--branch",
            "--source=app",
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests",
        ],
    ),
    ("back", "backend", [py, "-m", "coverage", "report", "--precision=2", "--fail-under=73.61"]),
    ("scans", ".", [py, "gaps-lab/scans.py"]),
    ("scans", ".", [py, "gaps-lab/smtp.py"]),
    (
        "front",
        "frontend",
        ["npm", "test", "--", "--watch=false", "--browsers=ChromeHeadless", "--code-coverage"],
    ),
    ("ui", ".", [py, "gaps-lab/browser.py"]),
]
codes = []
for group, where, cmd in groups:
    if mode not in ("all", group):
        continue
    print("\n>>>", group, *cmd[1:], flush=True)
    try:
        log = subprocess.run(
            cmd,
            cwd=root / where,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            timeout=900,
        )
        code = log.returncode
        data = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", log.stdout)
        if group == "front" and not code:
            for label, floor in {
                "Statements": 77.00,
                "Branches": 67.13,
                "Functions": 68.50,
                "Lines": 78.52,
            }.items():
                m = re.search(label + r"\s*:\s*([0-9.]+)%", data)
                if not m or float(m[1]) < floor:
                    print("Seuil Angular manquant ou en baisse", label, floor)
                    code = 1
            if not (m := re.search(r"TOTAL: ([0-9]+) SUCCESS", data)) or int(m[1]) < 392:
                code = 1
        if (
            group == "back"
            and "discover" in cmd
            and (not (m := re.search(r"Ran ([1-9]\d*) tests", data)) or int(m[1]) < 350)
        ):
            code = 1
        print(data if group not in ("front", "back") or code else data[-760:])
        codes.append(
            2
            if code == 2
            and cmd[1] in ("gaps-lab/scans.py", "gaps-lab/browser.py")
            and ("BILAN INTERFACE" in data or "scénarios de scan exécutés" in data)
            else int(code != 0)
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print("Échec", group, type(exc).__name__)
        codes.append(1)
result = 1 if not codes or 1 in codes else max(codes)
print(
    [
        "Tests exécutés sans écart détecté",
        "Échec ou couverture en baisse",
        "Écarts fonctionnels présents",
    ][result]
)
sys.exit(result)
