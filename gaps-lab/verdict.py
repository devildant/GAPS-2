"""Ne jamais déduire une réussite du seul fait qu'un rapport HTML existe."""
import json
import re
import sys
from pathlib import Path


def validate(folder, suite, ui, allow_history):
    if suite not in (0, 2) or ui not in (0, 2):
        raise SystemExit("Échec du laboratoire ou de la génération du rapport.")
    log = (folder / "tests.log").read_text()
    html = (folder / "recette.html").read_text()
    match = re.search(r'<script type="application/json" id="payload">([^<]+)</script>', html)
    if not match or not re.search(r"^\d+ scénarios de scan exécutés\. Écarts \[\]$", log, re.M):
        raise SystemExit("Rapport incomplet ou écart de scan.")
    data = json.loads(match[1])
    if data["errors"] or data["tests"] < 34 or len(data["images"]) < 75:
        raise SystemExit("Recette incomplète ou erreur technique.")
    observed = set(map(str, data["issues"]))
    first = set(re.findall(r"^ECART (\S+)", log, re.M))
    if first != observed or (suite, ui) != ((2, 2) if observed else (0, 0)):
        raise SystemExit("Résultats incohérents entre les deux exécutions.")
    if observed:
        print("Écarts de recette", sorted(observed))
        if not allow_history or observed - {"historique-fr", "historique-mobile"}:
            raise SystemExit("Écarts bloquants. Consulter l’artefact recette-170.")
        print("::warning::Écarts historiques explicitement acceptés pour cette image de test.")


if __name__ == "__main__":
    validate(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4] == "true")
