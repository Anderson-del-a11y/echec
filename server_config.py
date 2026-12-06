"""
server_config.py — Adresse du serveur officiel (la même pour tous les joueurs)
===============================================================================
Modifiez UNIQUEMENT les deux lignes SERVER_HOST / SERVER_PORT ci-dessous
avec l'adresse publique de votre serveur hébergé (voir DEPLOIEMENT.md),
puis reconstruisez le .exe / .apk.

Pour les tests en local, on peut surcharger sans rien modifier :
    set CHESS_SERVER_HOST=127.0.0.1     (Windows)
    export CHESS_SERVER_HOST=127.0.0.1  (Linux / macOS)
    set CHESS_SERVER_PORT=5555
"""
import os

SERVER_HOST = "echecs.example.com"   # ← À REMPLACER : nom de domaine ou IP publique du serveur
SERVER_PORT = 5555                   # ← À REMPLACER si votre hébergeur impose un autre port


def get_server():
    """Retourne (host, port) en tenant compte des variables d'environnement."""
    host = os.environ.get("CHESS_SERVER_HOST", SERVER_HOST).strip()
    try:
        port = int(os.environ.get("CHESS_SERVER_PORT", SERVER_PORT))
    except ValueError:
        port = SERVER_PORT
    return host, port
