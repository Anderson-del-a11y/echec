"""
network.py — Client réseau pour le jeu d'échecs LAN
====================================================
Gère la connexion TCP au serveur, l'envoi et la réception
des messages dans un thread séparé (non bloquant).

Usage :
    net = NetworkClient()
    ok, err = net.connect("192.168.1.10", 5555, "Alice")
    if ok:
        net.send_move({...})
        msg = net.poll()   # retourne le prochain message ou None
"""

import socket
import threading
import json
import queue
import time

DEFAULT_PORT = 5555
TIMEOUT      = 10   # secondes pour la connexion initiale
RECV_TIMEOUT = 0.5  # secondes pour recv non-bloquant


class NetworkClient:
    """
    Client TCP non-bloquant.
    Les messages entrants sont empilés dans une Queue thread-safe.
    """

    def __init__(self):
        self._sock      = None
        self._thread    = None
        self._queue     = queue.Queue()
        self._buf       = ""
        self.connected  = False
        self.color      = None        # "white" ou "black" (attribué par le serveur)
        self.opponent   = "Adversaire"
        self.my_name    = "Moi"       # pseudo du joueur local (stocké lors de connect())
        self.error      = None        # dernière erreur réseau
        self.lobby      = False       # True = connecté au salon (parties à 2, tournois)
        self.label      = ""          # ex. "TOURNOI · FINALE" (affiché dans la partie)
        self.in_tournament = False    # True tant que le joueur est inscrit à un tournoi
        self._send_lock = threading.Lock()

    # ------------------------------------------------------------------ #
    #  Connexion                                                           #
    # ------------------------------------------------------------------ #
    def connect(self, host: str, port: int, player_name: str, lobby: bool = True):
        """
        Tente de se connecter au serveur.
        lobby=True : mode salon (partie rapide, parties à 2, tournois).
        Retourne (True, None) en cas de succès ou (False, message_erreur).
        """
        self._buf = ""
        self._queue = queue.Queue()
        self.color, self.label = None, ""
        try:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._sock.settimeout(TIMEOUT)
            self._sock.connect((host, port))
            self._sock.settimeout(RECV_TIMEOUT)

            # Envoyer le message d'identification
            self.lobby = lobby
            self._raw_send({"type": "join", "name": player_name, "lobby": lobby})
            self.my_name = player_name

            self.connected = True
            self.error     = None

            # Démarrer le thread de réception
            self._thread = threading.Thread(target=self._recv_loop, daemon=True)
            self._thread.start()

            return True, None

        except socket.timeout:
            return False, "Délai de connexion dépassé — vérifiez l'adresse et le port."
        except ConnectionRefusedError:
            return False, "Connexion refusée — le serveur est-il lancé ?"
        except OSError as e:
            return False, f"Erreur réseau : {e}"

    def disconnect(self):
        self.connected = False
        try:
            if self._sock:
                self._sock.close()
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    #  Envoi                                                               #
    # ------------------------------------------------------------------ #
    def _raw_send(self, msg: dict):
        try:
            data = (json.dumps(msg) + "\n").encode()
            with self._send_lock:            # le thread de réception envoie aussi (pong)
                self._sock.sendall(data)
        except Exception as e:
            self.connected = False
            self.error = str(e)

    def send(self, msg: dict):
        """Envoie un message brut au serveur (salon, tournoi…)."""
        self._raw_send(msg)

    def send_game_over(self, result: str):
        """Rapporte la fin de partie : 'white', 'black' ou 'draw'."""
        self._raw_send({"type": "game_over", "result": result})

    def send_move(self, move_data: dict):
        """Envoie un coup à l'adversaire via le serveur."""
        self._raw_send({"type": "move", "data": move_data})

    def send_chat(self, text: str):
        """Envoie un message de chat."""
        self._raw_send({"type": "chat", "text": text[:200]})

    def send_resign(self):
        """Signale l'abandon. En mode salon on reste connecté (retour au salon / tournoi)."""
        self._raw_send({"type": "resign"})
        if not self.lobby:
            self.disconnect()

    def send_pong(self):
        self._raw_send({"type": "pong"})

    # ------------------------------------------------------------------ #
    #  Réception (thread séparé)                                          #
    # ------------------------------------------------------------------ #
    def _recv_loop(self):
        while self.connected:
            try:
                chunk = self._sock.recv(4096).decode(errors="replace")
                if not chunk:
                    # Serveur a fermé la connexion
                    self.connected = False
                    self._queue.put({"type": "disconnected"})
                    break
                self._buf += chunk
                while "\n" in self._buf:
                    line, self._buf = self._buf.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                        # Répondre automatiquement aux pings
                        if msg.get("type") == "ping":
                            self.send_pong()
                        else:
                            self._queue.put(msg)
                    except json.JSONDecodeError:
                        pass

            except socket.timeout:
                continue  # pas de données, on réessaie
            except Exception as e:
                self.connected = False
                self.error = str(e)
                self._queue.put({"type": "disconnected"})
                break

    # ------------------------------------------------------------------ #
    #  Interface de lecture                                               #
    # ------------------------------------------------------------------ #
    def poll(self):
        """
        Retourne le prochain message entrant (dict) ou None s'il n'y en a pas.
        Non-bloquant — à appeler dans la boucle de jeu.
        """
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None

    def poll_all(self):
        """Retourne tous les messages en attente (liste)."""
        msgs = []
        while True:
            m = self.poll()
            if m is None:
                break
            msgs.append(m)
        return msgs