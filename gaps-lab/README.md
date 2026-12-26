# GAPS-2 · Laboratoire local

Ce complément s'applique à la racine d'une copie de GAPS-2 contenant déjà `frontend/` et `backend/`. La version de référence est [develop au commit 696ba270](https://github.com/primetime43/GAPS-2/tree/696ba2703f6d590c12ed21aef4afca6d459fe7a2). Le kit contient les consignes et les tests. Les sources de GAPS-2 restent celles de ton fork.

## Installation

1. Conserver intégralement le fichier `AGENTS.md` de GAPS-2. Les consignes complémentaires sont dans `gaps-lab/CONSIGNES-FORK.md`. Les mentionner dans le prompt.
2. Sur la branche dédiée `fork/qa` uniquement, ajouter le dossier `gaps-lab/` et le seul fichier `.github/workflows/fork-170.yml` sans remplacer le dossier existant. Le workflow manuel récupère le code de `feat/issue-170`. Pour les commandes locales, copier temporairement le dossier `gaps-lab/` dans une copie jetable du code candidat. Ne pas l’ajouter à la PR.
3. Depuis cette racine, utiliser un moteur Docker pour conteneurs Linux avec Compose v2 et BuildKit. Le mode automatisé ne requiert aucune installation locale de Node, Python ou Chromium.

## Exécuter les contrôles

```sh
docker compose --env-file gaps-lab/lab.env -p gaps2-lab -f gaps-lab/compose.yaml config -q
docker compose --env-file gaps-lab/lab.env -p gaps2-lab -f gaps-lab/compose.yaml build lab
docker compose --env-file gaps-lab/lab.env -p gaps2-lab -f gaps-lab/compose.yaml run --rm -T lab all
```

La commande de construction copie le code dans l’image et génère le bundle Angular de production. La relancer avant chaque nouvelle série de tests après modification du projet. Les téléchargements de paquets et d'images nécessitent Internet pendant la construction. Le build Angular dans l’image et les tests sont configurés hors réseau.

Pour cibler un groupe, remplacer le dernier mot `all` par `inventory`, `api`, `back`, `front`, `scans` ou `ui`. Un retour 1 signale un échec. Un retour 2 signale des écarts fonctionnels conservés dans le bilan. Les deux bloquent une validation automatique. Le code de référence renvoie 2. Lire le détail avant toute décision. Un retour 0 ne vaut que pour les scénarios exécutés.

## Référence visuelle et contrat de test

Le contrôle Chromium attend que la feuille de style de production soit active. La politique de sécurité du laboratoire autorise le gestionnaire Angular de chargement CSS par son empreinte. Si ce gestionnaire change, vérifier le HTML construit avant de modifier cette empreinte dans `fixtures.py` et `preview.py`. Un défaut de chargement doit bloquer les captures.

La suite d’interface inclut trois restaurations collectives filtrées sur deux pages et le contrôle de l’historique planifié en français. Le bilan distingue la largeur du document et le défilement interne du tableau. Pour la liste des écarts connus, lire [la recette](RECETTE.md).

### Contrôles de l’issue 170

Les commandes `ui`, `all` et `report` exercent aussi les confirmations et la pagination sur Films, Séries TMDB, Séries TheTVDB, Épisodes, Audio films et Audio séries.

- Les tests ouvrent les confirmations au clavier en français, vérifient le focus sur « Annuler », puis ferment avec Échap ou un clic extérieur. Ils contrôlent le retour du focus et l’absence de requête de modification des exclusions. Audio films vérifie aussi la jaquette d’une collection filtrée à un seul film.
- Le scénario `cards` utilise 125 groupes par onglet. Il vérifie le passage de 60 à 120 puis 125 cartes, le bouton « Afficher plus », l’absence de doublons et la synchronisation des deux sélecteurs du tableau.
- Différence observée après un passage de la page 2 du tableau aux cartes puis au tableau : Films et Séries reviennent à la page 1. Épisodes et Audio conservent la page 2. Le test signale la page obtenue dans le journal. Si cette différence est harmonisée, mettre à jour l’attente dans `card_pagination`.

## Comparer deux versions

```sh
docker compose --env-file gaps-lab/lab.env -p gaps2-lab -f gaps-lab/compose.yaml run --rm -T lab report > gaps-lab/report-before.html
```

Sur Windows PowerShell, pour maîtriser l'encodage du fichier, utiliser cette variante.

```powershell
docker compose --env-file gaps-lab/lab.env -p gaps2-lab -f gaps-lab/compose.yaml run --rm -T lab report | Out-File -Encoding utf8 -FilePath gaps-lab/report-before.html
```

Après modification, reconstruire, relancer les tests et générer `report-after.html`. Ouvrir ce fichier dans un navigateur. Sélectionner « Comparer avec un ancien rapport » et charger le premier HTML. Les captures ayant le même nom apparaissent côte à côte. Aucune capture ne quitte le navigateur. Le comparateur vérifie l’égalité des images JPEG, sans interpréter les différences de rendu. Comparer aussi les anciens et nouveaux journaux.

Le rapport visuel contient uniquement les contrôles Chromium. Les tests de services, de contrats API et les simulations de scans apparaissent dans le bilan de `all`. Une capture représente la fenêtre visible à un instant donné.

## Explorer les écrans sans brancher de service

Cette option nécessite un interpréteur Python 3 déjà disponible sur l'hôte. Elle utilise sa bibliothèque standard pour relayer les requêtes vers Docker par l'entrée et la sortie standard. Elle est indépendante des tests automatiques.

```sh
python gaps-lab/preview.py
```

Ouvrir [le menu local](http://127.0.0.1:14277/__lab) et choisir un scénario. Revenir au menu pour changer de jeu de données. Utiliser un seul onglet et une fenêtre privée pour isoler les préférences locales. Arrêter avec Ctrl+C. Le port 14277 écoute uniquement sur la boucle locale du poste pendant cet aperçu. Aucun port Docker n'est publié. L’aperçu ne doit recevoir que des données factices.

L’aperçu sert à explorer les données simulées. Les actions sans simulation renvoient une erreur explicite. Le menu sélectionne un jeu de données à la fois. Ainsi, passer des films aux séries nécessite de sélectionner le scénario approprié dans le menu. Les notes de version distantes sont bloquées dans cet aperçu. Le test Chromium les remplace par des versions fictives.

## Limites d’isolation

- Le service de test est autonome, sans réseau externe à l’exécution, sans volume hôte, sans socket Docker et sans fichier de configuration utilisateur transmis. Le processus s’exécute sous UID/GID 1000 avec les capacités Linux retirées et un système de fichiers racine en lecture seule. La copie de travail est sous `/tmp` en mémoire. Les rapports redirigés explicitement sur le poste restent dans le projet.
- Le contexte de construction est filtré par `Dockerfile.dockerignore`. Utiliser une copie de travail sans secret intégré aux sources. La construction nécessite une image et des dépendances de confiance. Les versions des paquets système peuvent varier.
- Chromium utilise `--no-sandbox` dans le laboratoire isolé. Tester uniquement le bundle du projet et les données de démonstration. Ne pas utiliser ce navigateur pour visiter des sites.
- Les services Flask, les contrats et la logique de scan sont testés séparément. Les vues de résultats fonctionnent avec une API de simulation. Plusieurs écrans de réglages sollicitent de vraies routes Flask sur configuration temporaire. Le test SMTP dialogue avec un récepteur local, sans transfert. Aucun fournisseur réel ni serveur multimédia n'est requis.
- Les tests d’intégration qui pilotent un autre moteur Docker et les audits utilisant des registres externes ne font pas partie de cette recette isolée. Aucun accès à une instance de production. Aucun déploiement.

## Étendre les tests

1. Examiner `RECETTE.md` avant tout changement. Ajouter les cas manquants de la fonctionnalité.
2. Pour une page, compléter le scénario dans `fixtures.py` et son parcours dans `browser.py`. Vérifier une action et son résultat visible, les requêtes et la persistance lorsque c’est pertinent.
3. Compléter les tests Flask et les tests Angular à proximité du code concerné. Dans `scans.py`, simuler les défaillances et vérifier le retour à un fonctionnement normal.
4. Si `inventory` ou `api` détecte un changement intentionnel, examiner chaque différence avant de modifier uniquement les entrées concernées de `angular.txt` ou `api.json`. Ne pas accepter automatiquement un nouveau contrat.
5. Pour une évolution visuelle, comparer avant et après sur la même révision des fixtures, avec le même moteur de rendu. Garder les contrôles unitaires indépendants des différences de pixels.

## Consigne à donner à Codex pour démarrer

> Lis AGENTS.md, gaps-lab/CONSIGNES-FORK.md et gaps-lab/RECETTE.md. Commence par caractériser ma révision sans modifier l’application. Construis le laboratoire, lance tous les groupes et produis le rapport visuel de référence. Liste les scénarios déjà prouvés et ceux sans preuve. Complète en priorité les tests des fonctionnalités manquantes, y compris les mutations front vers Flask, les erreurs, les écrans mobiles et les données après rechargement. Conserve les écarts préexistants dans le bilan. N’effectue aucune publication et ne démarre aucune instance réelle. Donne-moi les résultats et les limites en français avant de déclarer la recette terminée.
