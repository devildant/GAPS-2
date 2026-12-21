# GAPS-2 · État initial de la recette

Révision contrôlée le 21 décembre 2026 — [696ba270](https://github.com/primetime43/GAPS-2/commit/696ba2703f6d590c12ed21aef4afca6d459fe7a2). La branche peut avoir évolué depuis. Les chiffres ci-dessous correspondent aux exécutions locales sur cette révision. La configuration Compose a été analysée avec Compose v2.39.4. La construction et l'exécution dans Docker restent à confirmer sur une machine disposant du moteur.

## Preuves disponibles

| Contrôle | Résultat et portée |
|---|---|
| Backend | 350 tests unittest réussis. Mesure combinée des lignes et branches du dossier app de 73,61 % à 73,64 % selon le passage |
| Front Angular | 392 tests réussis. Sur le code instrumenté, 78,52 % des lignes, 68,50 % des fonctions et 67,13 % des branches sur la dernière exécution |
| Angular production | Compilation et compression des assets réussies |
| Angular statique | 21 routes d’écran, 32 composants, 481 occurrences de liaisons identifiées par analyse textuelle |
| Flask | 114 contrats méthode + chemin. Vérification du statut HTTP, du type MIME et des clés de premier niveau ou du type renvoyé. Inclut les erreurs de saisie attendues |
| Scans | 32 scénarios supplémentaires. Services réels et réponses de fournisseurs simulées. Aucun écart observé sur les cas simulés |
| SMTP | Deux courriels fictifs reçus sur la boucle locale sans authentification. Échec attendu si STARTTLS exigé est indisponible |
| Chromium | 34 parcours terminés sur les 21 routes. Contrôles de largeur à 320, 390, 768, 1024 et 1440 px. 75 captures de fenêtres visibles |
| Suite globale | Code 2. Les écarts de comportement restent signalés |

Ces mesures ne représentent pas un pourcentage de fonctionnalités validées. Les seuils de la suite sont les minima relevés sur la révision de référence. Ils ne doivent pas être baissés automatiquement. Chaque résultat de test doit pouvoir être relié à un parcours observable.

## Matrice de progression

Les éléments de la dernière colonne demandent encore une preuve dédiée en intégration ou en navigateur. Certains bénéficient déjà de tests unitaires. Les compléter avant de revendiquer une recette fonctionnelle intégrale.

| Écran ou système | Déjà exercé dans les parcours complémentaires | À démontrer ou approfondir |
|---|---|---|
| Accueil | Statut du dernier scan, avertissement de scan partiel visible, ouverture et fermeture du menu au clavier | Reprise après erreur, synchronisation des chiffres après un vrai scan simulé, tous les liens |
| Films | Deux bibliothèques, tri, vues cartes et tableau, pagination indépendante, restauration mobile, filtre, confirmation et restauration collectives sur deux pages, CSV et XLSX | Envoi Radarr complet, filtres combinés, exécution de scan depuis l’interface jusqu’à Flask, annulation et cache |
| Séries TMDB et TheTVDB | Même matrice sur les deux fournisseurs et vérification de l’ordre au changement de page | Bascule fournisseur en cours de scan, listes personnalisées et envoi Sonarr complet |
| Épisodes | Mémorisation des spéciaux, restauration de série, pagination, erreurs simulées des séries et saisons | Exclusions à chaque niveau, détails des spéciaux, saisons complètes, progression et reprise via navigateur |
| Audio films et séries | Résultats et exclusions, changement de page, restauration mobile et mémoire des pages | Plusieurs profils et versions, collections partagées et homonymes, exclusions héritées, annulation, reprise et planification |
| Acteurs et titres similaires | Recherche, sélection et affichage des résultats | Plusieurs fournisseurs, séries, filtrage avancé, export, parcours sans résultat |
| Historique, journaux et informations | Filtre films, filtre des erreurs, pagination des versions fictives | Réouverture de chaque format historique, export, nettoyage, erreurs et restauration |
| Plex, Jellyfin, Emby | Formulaires manuels, masquage et réaffichage d’une valeur fictive | Connexion positive, révocation, nouvelle identité, suppression, retour arrière de bout en bout |
| TMDB, TheTVDB, IMDb | Saisie, masquage des secrets et édition de l'URL de données | Enregistrement, test de connexion, rotation et erreurs simulées de bout en bout |
| Radarr et Sonarr | Ouverture, champs masqués et navigation mobile | Profils, routage, tags, doublons, demandes rejetées et annulation depuis chaque écran |
| Planification et notifications | Onglets, choix STARTTLS, SMTP local, historique en français et anglais, erreurs de scan | Planification par fuseau et changement d'heure, notifications Discord et Telegram du navigateur au récepteur fictif |
| Préférences | Sauvegarde du français via Flask, rechargement et libellé traduit | Rejouer chaque parcours en français et anglais, toutes les préférences persistées |
| Mises à jour | Choix du canal develop et lecture d’un commit simulé | Échec, annulation et retour arrière dans un émulateur sans modifier les images réelles |
| Transversal | Tests Chromium sur bundle de production, contrôle d'erreurs JavaScript, requêtes inattendues et débordement du document | Focus complet, lecteur d’écran, tactile réel, zoom, autres moteurs, surcharges, états de chargement, défilements internes et données extrêmes |

## Écarts à conserver dans le bilan

- [#170](https://github.com/primetime43/GAPS-2/issues/170) — 50 en-têtes pour 50 lignes lorsque deux groupes alternent. Dans cette révision, le clic sur « Année » trie à l’intérieur d’une section visible. Avec une ligne par section, la liste reste identique. Le sélecteur global trie avant pagination. Distinguer cette décision du projet amont des objectifs du fork.
- [Historique planifié](https://github.com/primetime43/GAPS-2/blob/696ba2703f6d590c12ed21aef4afca6d459fe7a2/frontend/src/app/components/schedule-history/schedule-history.component.html#L70-L94) — en français, la colonne Résultat nécessite un défilement interne sur mobile. Le type de scan affiche encore « TV episodes ». Le document entier tient dans la largeur de l’écran.

## Correctifs protégés par les scénarios

- [#171](https://github.com/primetime43/GAPS-2/issues/171) — après deux erreurs successives sur une série, les autres résultats vérifiés restent disponibles. La progression manuelle se termine avec `done` et `scan_warning`. L’historique marque le scan `partial`. Une nouvelle réussite efface l’avertissement.
- [#172](https://github.com/primetime43/GAPS-2/issues/172) — pour les films, les séries TMDB et TheTVDB, vérifier les confirmations d’une restauration simple et collective sur un titre partagé. Le test compare les 51 identifiants envoyés sur deux pages et les trois exclusions préservées, dont une sans bibliothèque connue.
- [#173](https://github.com/primetime43/GAPS-2/issues/173) — en cas d’échec généralisé 404 ou 503, le dernier résultat valide reste intact. Une vérification ultérieure réussie peut rendre une liste vide.
- [#174](https://github.com/primetime43/GAPS-2/issues/174) — le planificateur enregistre un état partiel. Le tableau de bord et l’historique indiquent une série vérifiée sur deux, sans masquer la série non vérifiée. Le message de notification est contrôlé séparément.

L’ancien signalement SMTP de 21 px venait du chargement incomplet des styles pendant le test. Aucune tolérance spécifique à cet écran ne subsiste. Les captures de cette révision constituent une nouvelle référence visuelle.

## Fiche à ajouter pour chaque évolution

| Critère | Valeur à renseigner |
|---|---|
| Fonction, rôle et état initial | Écran, fournisseur, jeu de données et préconditions |
| Preuve | Chemin du test, nom du scénario, révision, commande et statut |
| Action et attente | Interaction réelle, résultat visible, API, effet persistant et effet interdit |
| Variantes | Langues, appareils, erreurs, concurrence, réessai, annulation |
| Avant et après | Rapport de référence, capture comparée et justification des différences |
| Limites | Non exécuté, hors périmètre justifié, dépendance ou décision requise |

## Sources techniques

- [Routage Angular](https://github.com/primetime43/GAPS-2/blob/696ba2703f6d590c12ed21aef4afca6d459fe7a2/frontend/src/app/app-routing.module.ts)
- [Enregistrement des routes Flask](https://github.com/primetime43/GAPS-2/blob/696ba2703f6d590c12ed21aef4afca6d459fe7a2/backend/app/__init__.py)
- [Tests du backend](https://github.com/primetime43/GAPS-2/tree/696ba2703f6d590c12ed21aef4afca6d459fe7a2/backend/tests)
- [Workflow de vérification](https://github.com/primetime43/GAPS-2/blob/696ba2703f6d590c12ed21aef4afca6d459fe7a2/.github/workflows/verify.yml)
- [Documentation Docker Compose](https://docs.docker.com/reference/compose-file/services/)
