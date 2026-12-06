# Mode « En ligne » — salons, parties à 2 et tournois

## Lancer
1. **Serveur (une seule fois, en ligne)** : héberger `server.py` sur un serveur public — voir `DEPLOIEMENT.md`.
   Renseigner son adresse et son port dans `server_config.py`, puis reconstruire le .exe / .apk.
2. **Joueurs** : menu **En ligne** → saisir un pseudo → **Se connecter**. L'adresse et le port sont
   les mêmes pour tout le monde (aucune saisie). Le pseudo est mémorisé.
3. Test local : `python server.py` puis lancer le jeu avec `CHESS_SERVER_HOST=127.0.0.1`.

## Dans le salon
| Bouton | Effet |
|---|---|
| Partie rapide | Apparié avec le prochain joueur qui clique aussi sur « Partie rapide » |
| Créer une partie | Choisir sa couleur (Blancs / Noirs / Hasard) et **Publique** (visible dans la liste) ou **Privée** (code seulement). Un code à 4 caractères s'affiche : le donner à l'ami |
| Rejoindre par code | Taper le code reçu |
| Créer un tournoi | Nom, 4 / 8 / 16 places, public ou privé |
| Listes à droite | « Parties ouvertes » et « Tournois ouverts » : un clic pour rejoindre |

## Tournoi
- L'hôte attend que les joueurs s'inscrivent puis clique **Lancer le tournoi** (3 joueurs minimum).
- Élimination directe. Si le nombre de joueurs n'est pas une puissance de 2, certains joueurs sont
  qualifiés d'office au 1er tour (tirage au sort).
- Chaque match démarre tout seul dès que les deux joueurs sont au tableau ; après une partie,
  **ESPACE** (ou toucher l'écran) ramène au tableau.
- Partie nulle : on rejoue avec les couleurs inversées (3 nulles de suite : tirage au sort).
- Abandon, déconnexion ou 3 minutes sans jouer un coup = défaite. Ne pas se présenter à son match
  pendant 2 minutes = forfait.
- Quitter le tournoi en cours compte comme un abandon.

## Compatibilité
Les anciens clients (sans salon) sont toujours appariés automatiquement par le nouveau serveur.
`server_ws.py` (version navigateur) n'a **pas** été adapté : il garde l'ancien fonctionnement.

## Tests
`pytest tests/test_server.py` — 14 tests du serveur (salles, tournois, forfaits, délais).

## Validation des coups côté serveur
Le serveur (`server.py` + `rules.py`) suit la partie et **vérifie chaque coup** : tour du joueur,
légalité (échec au roi, roque, prise en passant), promotion.
- Un coup illégal n'est pas transmis ; le joueur reçoit un message `error`. Au bout de 5 refus, il perd la partie.
- Mat, pat et « deux rois seuls » sont décidés par le serveur, sans attendre les clients.
- Si un joueur joue avant que l'adversaire ait choisi sa pièce de promotion, son coup est mis en attente puis rejoué.
- `server_ws.py` (version navigateur) ne valide pas encore les coups.
