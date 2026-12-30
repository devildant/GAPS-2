"""Entrée réservée au conteneur. Aucune option ne donne accès à un autre projet."""

import os
import shutil
import socket
import sys
from pathlib import Path

allowed = {"all", "api", "ui", "report", "front", "back", "scans", "inventory", "bridge", "memory", "overlap", "pilot", "overlap-limit", "multi", "multi-overlap", "series", "series-overlap", "films"}
if not (len(sys.argv) == 2 and sys.argv[1] in allowed):
    sys.exit("Modes : " + ", ".join(sorted(allowed)))
if (
    os.geteuid() == 0
    or Path("/var/run/docker.sock").exists()
    or set(n for _, n in socket.if_nameindex()) != {"lo"}
):
    sys.exit("Isolation du laboratoire absente. Exécution refusée.")
if any(
    os.environ.get(k)
    for k in ("GAPS2_CONFIG_KEY", "GAPS2_CONFIG_KEY_FILE", "GAPS_HTTP_PASSWORD", "GAPS_UPDATES_DIR")
):
    sys.exit("Configuration externe refusée.")
for k in list(os.environ):
    if k.lower().endswith("_proxy"):
        del os.environ[k]
Path("/tmp/lab-home").mkdir(exist_ok=True)
# Le tmpfs peut être monté noexec. Garder Angular et ses binaires dans l'image.
os.chdir(shutil.copytree("/opt/lab", "/tmp/work", symlinks=True, ignore=shutil.ignore_patterns("node_modules")))
Path("frontend/node_modules").symlink_to("/opt/lab/frontend/node_modules", target_is_directory=True)
os.execv(sys.executable, [sys.executable, "gaps-lab/run.py", sys.argv[1]])
