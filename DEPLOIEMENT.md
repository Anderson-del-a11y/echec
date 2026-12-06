# Héberger le serveur en ligne (une seule adresse pour tous)

Le jeu utilise du **TCP brut** (pas du HTTP) : il faut un hébergeur qui expose un port TCP.
Render, Heroku, Vercel, etc. (HTTP uniquement) ne conviennent **pas**.

> Le serveur se compose de **deux fichiers** : `server.py` et `rules.py` (validation des coups). Copiez-les ensemble.

## Option A — VPS (le plus simple et le plus stable)
N'importe quel VPS Linux (Contabo, Hetzner, OVH, Oracle Cloud gratuit…) :
```bash
sudo apt install -y python3
scp server.py rules.py user@IP_DU_VPS:~/
ssh user@IP_DU_VPS
sudo ufw allow 5555/tcp            # ouvrir le port (et dans le pare-feu du fournisseur)
nohup python3 server.py &          # ou service systemd ci-dessous
```
Service systemd (redémarrage automatique) — `/etc/systemd/system/echecs.service` :
```ini
[Unit]
Description=Serveur Echecs
After=network.target
[Service]
WorkingDirectory=/home/USER
ExecStart=/usr/bin/python3 server.py
Restart=always
[Install]
WantedBy=multi-user.target
```
`sudo systemctl enable --now echecs`

Adresse à utiliser : l'IP publique du VPS (ou un nom de domaine pointant dessus), port 5555.

## Option B — Fly.io (TCP supporté)
```bash
fly launch --no-deploy      # garde le fly.toml fourni
fly deploy
```
Adresse : `<nom-app>.fly.dev`, port 5555.

## Option C — Docker
```bash
docker build -t echecs-serveur .
docker run -d --restart=always -p 5555:5555 echecs-serveur
```

## Brancher le client
1. Ouvrir **`server_config.py`** et remplacer `SERVER_HOST` (et `SERVER_PORT` si besoin).
2. Reconstruire le `.exe` (`build_windows.bat`) et l'`.apk` (Buildozer).
3. Tous les joueurs se connectent alors automatiquement au même serveur : ils ne saisissent que leur pseudo.

## Vérifier
Depuis n'importe quel PC : `python -c "import socket;socket.create_connection(('VOTRE_HOTE',5555),5);print('OK')"`
