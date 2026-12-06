"""
server.py — Serveur en ligne pour le jeu d'échecs
=================================================
Usage :
    python server.py [--port 5555]

Fonctionnalités
  - Partie rapide      : appariement automatique avec le prochain joueur
  - Partie à 2         : on crée une salle (code à 4 caractères, publique ou privée),
                         l'ami la rejoint via la liste ou en tapant le code
  - Tournoi            : un joueur crée le tournoi (4, 8 ou 16 places), les autres le
                         rejoignent, l'hôte le lance -> élimination directe (tableau)
  - Ancien protocole   : un client qui envoie {"type":"join"} sans "lobby" est apparié
                         automatiquement comme avant (les anciennes versions marchent encore)

Protocole : JSON, un message par ligne (terminé par \\n), sur TCP.

  Client -> Serveur
    {"type":"join","name":"Ana","lobby":true}      connexion (lobby=true : mode salon)
    {"type":"list"}                                 parties et tournois ouverts
    {"type":"quick"}                                partie rapide
    {"type":"create_room","public":true,"color":"random|white|black"}
    {"type":"join_room","code":"K7QF"}
    {"type":"cancel"}                               quitte la file / ferme sa salle d'attente
    {"type":"leave_room"}                           quitte la salle (partie finie)
    {"type":"t_create","name":"Coupe","max":8,"public":true}
    {"type":"t_join","code":"AB12"}
    {"type":"t_start"}                              (hôte) lance le tournoi, min. 3 joueurs
    {"type":"t_get"}                                demande l'état du tournoi
    {"type":"t_ready"}                              prêt pour mon prochain match
    {"type":"t_leave"}
    {"type":"move","data":{...}} {"type":"chat","text":"..."} {"type":"resign"}
    {"type":"game_over","result":"white|black|draw"}   (mat / pat rapporté par chaque client)
    {"type":"pong"}

  Serveur -> Client
    {"type":"lobby","name":"Ana","online":12}
    {"type":"rooms","rooms":[{"code","host"}],"tournaments":[{"code","name","host","n","max"}]}
    {"type":"room_created","code":"K7QF","public":true}
    {"type":"waiting"}  {"type":"cancelled"}  {"type":"error","msg":"..."}
    {"type":"welcome","color":"white","opponent":"Bob","label":"TOURNOI · FINALE"}
    {"type":"start"}
    {"type":"move",...} {"type":"chat",...}
    {"type":"resign","color":"white","reason":"resign|disconnect|timeout|leave"}
    {"type":"tournament","code":...,"status":"lobby|running|finished","players":[...],
       "rounds":[[{"a","b","winner","state","reason"}]],"champion":...,"me":{...}}
    {"type":"tournament_closed","reason":"..."}
    {"type":"ping"}
"""

import argparse
import json
import queue
import random
import socket
import threading
import time

from rules import Position, PROMOTION_TYPES

DEFAULT_PORT   = 5555
PING_INTERVAL  = 15      # secondes entre deux pings
IDLE_TIMEOUT   = 90      # un client muet depuis si longtemps est déconnecté
READY_TIMEOUT  = 120     # tournoi : délai pour se présenter à son match
MOVE_TIMEOUT   = 180     # tournoi : délai maximum pour jouer un coup
REPORT_GRACE   = 6       # attente du 2e rapport de fin de partie (mat / pat)
MAX_LINE       = 16384   # taille maximale d'un message reçu
MAX_ROOMS      = 300
MAX_TOURNAMENTS = 60
MIN_PLAYERS    = 3
MAX_ILLEGAL    = 5       # coups refusés avant forfait automatique du joueur fautif
TOURNAMENT_SIZES = (4, 8, 16)
CODE_ALPHABET  = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def clean_name(raw, default="Joueur"):
    name = "".join(ch for ch in str(raw or "") if ch.isprintable()).strip()[:24]
    return name or default


def other(color):
    return "black" if color == "white" else "white"


# ══════════════════════════════════════════════════════════════════════════
#  Client connecté
# ══════════════════════════════════════════════════════════════════════════
class Client:
    def __init__(self, conn, addr):
        self.conn = conn
        self.addr = addr
        self.name = "Joueur"
        self.alive = True
        self.lobby = False          # True = nouveau protocole (salon)
        self.room = None            # Room en cours (en attente / en jeu / terminée)
        self.color = None
        self.tournament = None      # Tournament auquel le joueur participe
        self.last_seen = time.time()
        self._out = queue.Queue()
        self._buf = b""

    # -- envoi : file d'attente + thread d'écriture (un client lent ne bloque personne)
    def send(self, msg):
        if self.alive:
            self._out.put((json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode())

    def _writer(self):
        while True:
            data = self._out.get()
            if data is None:
                return
            try:
                self.conn.sendall(data)
            except OSError:
                self.close()
                return

    def close(self):
        self.alive = False
        self._out.put(None)
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.conn.close()
        except OSError:
            pass

    def recv_line(self):
        while b"\n" not in self._buf:
            if len(self._buf) > MAX_LINE:
                return None
            try:
                chunk = self.conn.recv(4096)
            except OSError:
                return None
            if not chunk:
                return None
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode(errors="replace").strip()


# ══════════════════════════════════════════════════════════════════════════
#  Salle = une partie entre deux joueurs
# ══════════════════════════════════════════════════════════════════════════
class Room:
    def __init__(self, hub, code=None, public=False, host=None, host_color="random",
                 match=None, legacy=False):
        self.hub = hub
        self.code = code
        self.public = public
        self.host = host
        self.host_color = host_color
        self.match = match            # Match de tournoi (ou None)
        self.legacy = legacy
        self.players = []
        self.state = "waiting"        # waiting | playing | over
        self.white = self.black = None
        self.moves = 0                # coups joués (promotions exclues) -> à qui le tour
        self.last_move = time.time()
        self.reports = {}
        self.report_deadline = None
        self.result = None
        self.pos = None               # Position (rules.py) : le serveur suit la partie
        self.held = []                # coups de l'adversaire reçus pendant une promotion en attente
        self.illegal = {}             # client -> nombre de coups refusés

    # -- joueurs
    def add(self, client):
        self.players.append(client)
        client.room = self

    def detach(self, client):
        if client in self.players:
            self.players.remove(client)
        if client.room is self:
            client.room = None
        if not self.players and self.code:
            self.hub.rooms.pop(self.code, None)

    # -- démarrage
    def start(self, white, black, label=""):
        self.state = "playing"
        self.white, self.black = white, black
        white.color, black.color = "white", "black"
        self.pos = Position()
        self.held, self.illegal = [], {}
        self.last_move = time.time()
        for me, opp in ((white, black), (black, white)):
            me.send({"type": "welcome", "color": me.color, "opponent": opp.name, "label": label})
        white.send({"type": "start"})
        black.send({"type": "start"})
        print(f"[Partie] {white.name} (blanc) vs {black.name} (noir)"
              + (f" — {label}" if label else ""))

    def start_pair(self):
        a, b = self.players[0], self.players[1]
        if self.host_color == "white":
            white, black = a, b
        elif self.host_color == "black":
            white, black = b, a
        else:
            white, black = (a, b) if random.random() < 0.5 else (b, a)
        self.start(white, black)

    # -- fin de partie
    def finish(self, result, reason):
        """result : 'white' | 'black' | 'draw'. Appelé une seule fois."""
        if self.state == "over":
            return
        self.state = "over"
        self.result = result
        print(f"[Partie] terminée : {result} ({reason})")
        if self.match is not None:
            self.match.tournament.on_room_result(self.match, result, reason)

    def player_left(self, client, reason="disconnect"):
        if self.state == "playing":
            if self.reports:
                # la partie était déjà finie (mat / pat) : on garde le résultat annoncé,
                # le joueur qui ferme tout de suite ne perd pas par forfait
                self.finish(next(iter(self.reports.values())), "mat/nul")
            else:
                opp = self.black if client is self.white else self.white
                if opp is not None and opp.alive and opp.room is self:
                    opp.send({"type": "resign", "color": client.color, "reason": reason})
                self.finish(other(client.color), reason)
        self.detach(client)

    # -- messages
    def handle(self, sender, msg):
        t = msg.get("type")
        opp = next((p for p in self.players if p is not sender), None)

        if t == "chat":
            if opp and opp.alive and self.state != "waiting":
                opp.send({"type": "chat", "name": sender.name,
                          "text": str(msg.get("text", ""))[:200]})
            return
        if self.state != "playing":
            return
        if t == "move":
            data = msg.get("data")
            if not isinstance(data, dict):
                return
            if data.get("type") == "promotion":
                self._on_promotion(sender, opp, data)
            elif self.pos.promo is not None:
                if sender.color == self.pos.promo[2]:
                    self._reject(sender, opp, "Choisissez d'abord la pièce de promotion.")
                else:
                    self.held.append((sender, data))      # rejoué dès que la promotion arrive
            else:
                self._on_move(sender, opp, data)
        elif t == "resign":
            if opp and opp.alive:
                opp.send({"type": "resign", "color": sender.color, "reason": "resign"})
            self.finish(other(sender.color), "resign")
        elif t == "game_over":
            res = msg.get("result")
            if res not in ("white", "black", "draw"):
                return
            self.reports[sender.color] = res
            if len(self.reports) == 2:
                a, b = self.reports["white"], self.reports["black"]
                self.finish(a if a == b else "draw", "mat/nul" if a == b else "conflit")
            elif self.report_deadline is None:
                self.report_deadline = time.time() + REPORT_GRACE

    # -- validation des coups (le serveur fait foi) -------------------------
    @staticmethod
    def _ints(data, *keys):
        vals = [data.get(k) for k in keys]
        if all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 8 for v in vals):
            return vals
        return None

    def _reject(self, sender, opp, why):
        """Refuse un coup : il n'est pas transmis. Après MAX_ILLEGAL refus, le joueur perd."""
        n = self.illegal[sender] = self.illegal.get(sender, 0) + 1
        print(f"[Partie] coup refusé ({sender.name}) : {why} [{n}/{MAX_ILLEGAL}]")
        sender.send({"type": "error", "msg": why})
        if n >= MAX_ILLEGAL and self.state == "playing":
            if opp and opp.alive:
                opp.send({"type": "resign", "color": sender.color, "reason": "resign"})
            sender.send({"type": "resign", "color": sender.color, "reason": "resign"})
            self.finish(other(sender.color), "coups illégaux")

    def _on_move(self, sender, opp, data):
        pos = self.pos
        if sender.color != pos.turn:
            return self._reject(sender, opp, "Ce n'est pas votre tour.")
        v = self._ints(data, "from_row", "from_col", "to_row", "to_col")
        if v is None or not pos.is_legal(*v):
            return self._reject(sender, opp, "Coup illégal refusé par le serveur.")
        needs_promo = pos.push(*v)
        self.moves += 1
        self.last_move = time.time()
        if opp and opp.alive:
            opp.send({"type": "move", "data": {"from_row": v[0], "from_col": v[1],
                                               "to_row": v[2], "to_col": v[3]}})
        if not needs_promo:      # sinon on attend le choix de la pièce avant d'évaluer mat / pat
            self._check_end(sender)

    def _on_promotion(self, sender, opp, data):
        pos = self.pos
        v = self._ints(data, "row", "col")
        ptype = data.get("piece_type")
        if (pos.promo is None or sender.color != pos.promo[2] or v is None
                or ptype not in PROMOTION_TYPES or not pos.promote(v[0], v[1], ptype)):
            return self._reject(sender, opp, "Promotion refusée par le serveur.")
        self.last_move = time.time()
        if opp and opp.alive:
            opp.send({"type": "move", "data": {"type": "promotion", "row": v[0],
                                               "col": v[1], "piece_type": ptype}})
        self._check_end(sender)
        held, self.held = self.held, []      # coups de l'adversaire arrivés entre-temps
        for h_sender, h_data in held:
            if self.state != "playing":
                break
            self._on_move(h_sender, sender, h_data)

    def _check_end(self, mover):
        """Mat / pat / deux rois seuls : le serveur tranche sans attendre les clients."""
        st = self.pos.status()
        if st == "checkmate":
            self.finish(mover.color, "mat")
        elif st in ("stalemate", "kings_draw"):
            self.finish("draw", st)

    # -- surveillance (appelée chaque seconde)
    def tick(self, now):
        if self.state != "playing":
            return
        if self.report_deadline and now > self.report_deadline and self.reports:
            self.finish(next(iter(self.reports.values())), "mat/nul")
            return
        if self.match is not None and now - self.last_move > MOVE_TIMEOUT:
            loser = "white" if self.moves % 2 == 0 else "black"
            for p in self.players:
                p.send({"type": "resign", "color": loser, "reason": "timeout"})
            self.finish(other(loser), "timeout")


# ══════════════════════════════════════════════════════════════════════════
#  Tournoi à élimination directe
# ══════════════════════════════════════════════════════════════════════════
class TPlayer:
    def __init__(self, client, name):
        self.client = client
        self.name = name
        self.connected = True
        self.out = False


class Match:
    def __init__(self, tournament, rnd, idx):
        self.tournament = tournament
        self.rnd, self.idx = rnd, idx
        self.a = self.b = None
        self.bye = False
        self.state = "waiting"      # waiting | pending | playing | done
        self.winner = None
        self.reason = None
        self.ready = set()
        self.deadline = None
        self.room = None
        self.draws = 0              # parties nulles déjà jouées (les couleurs alternent)

    def white(self):
        return self.a if self.draws % 2 == 0 else self.b

    def black(self):
        return self.b if self.draws % 2 == 0 else self.a

    def players(self):
        return [p for p in (self.a, self.b) if p is not None]


class Tournament:
    def __init__(self, hub, code, name, host, max_players, public):
        self.hub = hub
        self.code = code
        self.name = name
        self.max = max_players
        self.public = public
        self.status = "lobby"       # lobby | running | finished
        self.players = []
        self.host = None
        self.rounds = []
        self.champion = None
        self.add_player(host)
        self.host = self.players[0]

    # -- inscription
    def entry(self, client):
        return next((p for p in self.players if p.client is client), None)

    def add_player(self, client):
        base, name, n = client.name, client.name, 2
        while any(p.name == name for p in self.players):
            name = f"{base[:20]} ({n})"
            n += 1
        p = TPlayer(client, name)
        self.players.append(p)
        client.tournament = self
        return p

    # -- lancement : tableau à élimination directe, byes répartis
    def start(self):
        n = len(self.players)
        size = 4
        while size < n:
            size *= 2
        n_matches = size // 2
        n_rounds = size.bit_length() - 1
        byes = size - n
        bits = max(1, (n_matches - 1).bit_length())
        order = sorted(range(n_matches), key=lambda i: int(format(i, f"0{bits}b")[::-1], 2))
        bye_slots = set(order[:byes])

        pool = self.players[:]
        random.shuffle(pool)
        self.rounds = [[Match(self, r, i) for i in range(size >> (r + 1))] for r in range(n_rounds)]
        for i, m in enumerate(self.rounds[0]):
            m.a = pool.pop()
            if i in bye_slots:
                m.bye = True
            else:
                m.b = pool.pop()
        self.status = "running"
        print(f"[Tournoi {self.code}] lancé : {n} joueurs, {n_rounds} tours")
        self._after()

    # -- progression
    def _round_label(self, rnd):
        left = len(self.rounds) - 1 - rnd
        return {0: "FINALE", 1: "DEMI-FINALE", 2: "QUART DE FINALE",
                3: "HUITIÈME DE FINALE"}.get(left, f"TOUR {rnd + 1}")

    def _finish_match(self, m, winner, reason):
        m.winner, m.reason, m.state = winner, reason, "done"
        m.room = None
        if not m.bye:
            for p in m.players():
                if p is not winner:
                    p.out = True
        if m.rnd + 1 < len(self.rounds):
            nxt = self.rounds[m.rnd + 1][m.idx // 2]
            if m.idx % 2 == 0:
                nxt.a = winner
            else:
                nxt.b = winner
        else:
            self.champion = winner
            self.status = "finished"
            print(f"[Tournoi {self.code}] champion : {winner.name}")

    def _advance(self):
        changed = True
        while changed:
            changed = False
            for rnd in self.rounds:
                for m in rnd:
                    if m.state != "waiting" or m.a is None:
                        continue
                    if m.bye:
                        self._finish_match(m, m.a, "bye")
                        changed = True
                    elif m.b is not None:
                        if m.a.connected and m.b.connected:
                            m.state = "pending"
                            m.ready.clear()
                            m.deadline = time.time() + READY_TIMEOUT
                        else:
                            winner = m.b if m.a.connected is False and m.b.connected else m.a
                            self._finish_match(m, winner, "forfait")
                            changed = True

    def _after(self):
        self._advance()
        self.broadcast()
        if not any(p.connected for p in self.players):
            self.hub.tournaments.pop(self.code, None)

    def match_of(self, p, states=("pending", "playing")):
        for rnd in self.rounds:
            for m in rnd:
                if m.state in states and p in (m.a, m.b):
                    return m
        return None

    def ready(self, client):
        p = self.entry(client)
        if p is None or self.status != "running":
            return
        if client.room is not None and client.room.state == "over":
            client.room.detach(client)
        m = self.match_of(p, ("pending",))
        if m is None:
            self.send_state(client)
            return
        m.ready.add(p)
        if len(m.ready) == 2:
            w, b = m.white(), m.black()
            room = Room(self.hub, match=m)
            room.add(w.client)
            room.add(b.client)
            m.room, m.state = room, "playing"
            room.start(w.client, b.client,
                       label=f"TOURNOI · {self._round_label(m.rnd)}")
        self.broadcast()

    def on_room_result(self, m, result, reason):
        if result == "draw":
            m.draws += 1
            if m.draws >= 3:
                self._finish_match(m, random.choice(m.players()), "tirage au sort")
            else:
                m.state, m.room = "pending", None
                m.ready.clear()
                m.deadline = time.time() + READY_TIMEOUT
        else:
            winner = m.white() if result == "white" else m.black()
            self._finish_match(m, winner, reason)
        self._after()

    def tick(self, now):
        if self.status != "running":
            return
        for rnd in self.rounds:
            for m in rnd:
                if m.state == "pending" and m.deadline and now > m.deadline:
                    ready = [p for p in m.players() if p in m.ready]
                    winner = ready[0] if len(ready) == 1 else random.choice(m.players())
                    self._finish_match(m, winner, "forfait" if len(ready) == 1 else "tirage au sort")
                    self._after()
                    return

    # -- départ d'un joueur (déconnexion ou t_leave)
    def player_gone(self, client, reason="leave"):
        p = self.entry(client)
        if p is None:
            return
        client.tournament = None
        p.connected = False
        if self.status == "lobby":
            self.players.remove(p)
            if p is self.host:
                for q in self.players:
                    if q.client:
                        q.client.tournament = None
                        q.client.send({"type": "tournament_closed",
                                       "reason": "L'hôte a quitté le tournoi."})
                self.players.clear()
                self.hub.tournaments.pop(self.code, None)
                return
            self.broadcast()
            return
        room = client.room
        if room is not None and room.state == "playing":
            room.player_left(client, reason)
        elif room is not None:
            room.detach(client)
        p.client = None
        for m in [m for rnd in self.rounds for m in rnd if m.state == "pending" and p in (m.a, m.b)]:
            self._finish_match(m, m.b if p is m.a else m.a, "forfait")
        self._after()

    # -- état envoyé aux clients
    def snapshot(self, p):
        def nm(x):
            return x.name if x else None
        me = {"name": p.name, "host": p is self.host, "out": p.out,
              "champion": self.champion is p, "match": None}
        m = self.match_of(p) if self.status == "running" else None
        if m is not None:
            opp = m.b if p is m.a else m.a
            me["match"] = {"opponent": opp.name, "state": m.state, "ready": p in m.ready,
                           "label": self._round_label(m.rnd),
                           "secs": max(0, int((m.deadline or 0) - time.time())) if m.state == "pending" else 0}
        return {
            "type": "tournament", "code": self.code, "name": self.name, "status": self.status,
            "max": self.max, "public": self.public, "host": self.host.name if self.host else "",
            "players": [{"name": q.name, "out": q.out, "online": q.connected} for q in self.players],
            "rounds": [[{"a": nm(x.a), "b": nm(x.b), "winner": nm(x.winner), "state": x.state,
                         "reason": x.reason, "bye": x.bye} for x in rnd] for rnd in self.rounds],
            "labels": [self._round_label(r) for r in range(len(self.rounds))],
            "champion": nm(self.champion), "me": me,
        }

    def send_state(self, client):
        p = self.entry(client)
        if p is not None:
            client.send(self.snapshot(p))

    def broadcast(self):
        for p in self.players:
            if p.connected and p.client is not None:
                p.client.send(self.snapshot(p))


# ══════════════════════════════════════════════════════════════════════════
#  Hub : tout l'état du serveur, protégé par un seul verrou
# ══════════════════════════════════════════════════════════════════════════
class Hub:
    def __init__(self):
        self.lock = threading.RLock()
        self.clients = set()
        self.rooms = {}             # code -> Room (parties à 2 créées à la main)
        self.tournaments = {}       # code -> Tournament
        self.quick = []             # joueurs en attente d'une partie rapide
        self.legacy_waiting = None  # joueur en attente (ancien protocole)

    def new_code(self):
        while True:
            code = "".join(random.choice(CODE_ALPHABET) for _ in range(4))
            if code not in self.rooms and code not in self.tournaments:
                return code

    # -- cycle de vie des clients
    def client_joined(self, c, msg):
        with self.lock:
            c.name = clean_name(msg.get("name"))
            c.lobby = bool(msg.get("lobby"))
            self.clients.add(c)
            if c.lobby:
                c.send({"type": "lobby", "name": c.name, "online": len(self.clients)})
            else:
                self._legacy_join(c)

    def client_left(self, c):
        with self.lock:
            if c not in self.clients:
                return
            self.clients.discard(c)
            c.alive = False
            if c in self.quick:
                self.quick.remove(c)
            if self.legacy_waiting is c:
                self.legacy_waiting = None
            if c.tournament:
                c.tournament.player_gone(c, "disconnect")
            if c.room:
                c.room.player_left(c)

    def _legacy_join(self, c):
        w = self.legacy_waiting
        if w is not None and w.alive and w is not c:
            self.legacy_waiting = None
            room = Room(self, legacy=True)
            room.add(w)
            room.add(c)
            room.start(w, c)
        else:
            self.legacy_waiting = c
            room = Room(self, legacy=True)
            room.add(c)
            c.send({"type": "waiting"})

    # -- aiguillage des messages
    def handle(self, c, msg):
        t = msg.get("type")
        c.last_seen = time.time()
        with self.lock:
            if t == "pong":
                return
            if t in ("move", "chat", "resign", "game_over"):
                if c.room is not None:
                    c.room.handle(c, msg)
                return
            if not c.lobby:
                return
            fn = {
                "list": self._on_list, "quick": self._on_quick, "cancel": self._on_cancel,
                "create_room": self._on_create_room, "join_room": self._on_join_room,
                "leave_room": self._on_leave_room,
                "t_create": self._on_t_create, "t_join": self._on_t_join,
                "t_start": self._on_t_start, "t_get": self._on_t_get,
                "t_ready": self._on_t_ready, "t_leave": self._on_t_leave,
            }.get(t)
            if fn:
                fn(c, msg)

    def _free(self, c):
        """Le joueur peut-il commencer quelque chose de nouveau ?"""
        if c.room is not None and c.room.state == "over":
            c.room.detach(c)
        if c.tournament is not None or c.room is not None or c in self.quick:
            c.send({"type": "error", "msg": "Vous êtes déjà dans une partie ou un tournoi."})
            return False
        return True

    # -- liste
    def _on_list(self, c, msg):
        rooms = [{"code": r.code, "host": r.host.name} for r in self.rooms.values()
                 if r.public and r.state == "waiting" and r.host is not None and r.host.alive]
        tours = [{"code": t.code, "name": t.name, "host": t.host.name,
                  "n": len(t.players), "max": t.max}
                 for t in self.tournaments.values() if t.public and t.status == "lobby"]
        c.send({"type": "rooms", "rooms": rooms[:40], "tournaments": tours[:40]})

    # -- partie rapide / parties à 2
    def _on_quick(self, c, msg):
        if not self._free(c):
            return
        self.quick = [q for q in self.quick if q.alive]
        if self.quick:
            other_c = self.quick.pop(0)
            room = other_c.room
            room.add(c)
            room.start_pair()
        else:
            room = Room(self, host=c)
            room.add(c)
            self.quick.append(c)
            c.send({"type": "waiting"})

    def _on_cancel(self, c, msg):
        if c in self.quick:
            self.quick.remove(c)
        if c.room is not None and c.room.state == "waiting":
            c.room.detach(c)
        c.send({"type": "cancelled"})

    def _on_create_room(self, c, msg):
        if not self._free(c):
            return
        if len(self.rooms) >= MAX_ROOMS:
            c.send({"type": "error", "msg": "Serveur plein, réessayez plus tard."})
            return
        color = msg.get("color") if msg.get("color") in ("white", "black") else "random"
        room = Room(self, code=self.new_code(), public=bool(msg.get("public", True)),
                    host=c, host_color=color)
        self.rooms[room.code] = room
        room.add(c)
        c.send({"type": "room_created", "code": room.code, "public": room.public})
        c.send({"type": "waiting"})

    def _on_join_room(self, c, msg):
        if not self._free(c):
            return
        code = str(msg.get("code", "")).strip().upper()
        room = self.rooms.get(code)
        if room is None or room.state != "waiting" or room.host is None or not room.host.alive:
            c.send({"type": "error", "msg": f"Aucune partie en attente avec le code « {code} »."})
            return
        room.add(c)
        room.start_pair()

    def _on_leave_room(self, c, msg):
        room = c.room
        if room is None:
            return
        if room.state == "playing":
            room.player_left(c, "leave")
        else:
            room.detach(c)

    # -- tournois
    def _on_t_create(self, c, msg):
        if not self._free(c):
            return
        if len(self.tournaments) >= MAX_TOURNAMENTS:
            c.send({"type": "error", "msg": "Trop de tournois en cours."})
            return
        size = msg.get("max") if msg.get("max") in TOURNAMENT_SIZES else 8
        t = Tournament(self, self.new_code(), clean_name(msg.get("name"), "Tournoi"),
                       c, size, bool(msg.get("public", True)))
        self.tournaments[t.code] = t
        print(f"[Tournoi {t.code}] « {t.name} » créé par {c.name} ({size} places)")
        t.broadcast()

    def _on_t_join(self, c, msg):
        if not self._free(c):
            return
        code = str(msg.get("code", "")).strip().upper()
        t = self.tournaments.get(code)
        if t is None or t.status != "lobby":
            c.send({"type": "error", "msg": f"Aucun tournoi ouvert avec le code « {code} »."})
            return
        if len(t.players) >= t.max:
            c.send({"type": "error", "msg": "Ce tournoi est complet."})
            return
        t.add_player(c)
        t.broadcast()

    def _on_t_start(self, c, msg):
        t = c.tournament
        if t is None or t.host is None or t.host.client is not c or t.status != "lobby":
            return
        if len(t.players) < MIN_PLAYERS:
            c.send({"type": "error", "msg": f"Il faut au moins {MIN_PLAYERS} joueurs."})
            return
        t.start()

    def _on_t_get(self, c, msg):
        if c.tournament is not None:
            c.tournament.send_state(c)

    def _on_t_ready(self, c, msg):
        if c.tournament is not None:
            c.tournament.ready(c)

    def _on_t_leave(self, c, msg):
        if c.tournament is not None:
            c.tournament.player_gone(c)
        c.send({"type": "cancelled"})

    # -- surveillance périodique
    def tick(self):
        now = time.time()
        with self.lock:
            for c in list(self.clients):
                if now - c.last_seen > IDLE_TIMEOUT:
                    print(f"[Serveur] {c.name} : inactif, déconnecté")
                    c.close()
            rooms = {id(c.room): c.room for c in self.clients if c.room is not None}
            for room in list(rooms.values()):
                room.tick(now)
            for t in list(self.tournaments.values()):
                t.tick(now)


# ══════════════════════════════════════════════════════════════════════════
#  Serveur TCP
# ══════════════════════════════════════════════════════════════════════════
def serve_client(hub, conn, addr):
    c = Client(conn, addr)
    threading.Thread(target=c._writer, daemon=True).start()
    try:
        conn.settimeout(30)                       # le "join" doit arriver vite
        line = c.recv_line()
        if not line:
            return
        msg = json.loads(line)
        if not isinstance(msg, dict) or msg.get("type") != "join":
            return
        conn.settimeout(None)
        hub.client_joined(c, msg)
        print(f"[Serveur] {c.name} connecté ({addr[0]})")
        while c.alive:
            line = c.recv_line()
            if line is None:
                break
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(msg, dict):
                hub.handle(c, msg)
    except (ValueError, OSError):
        pass
    except Exception as e:                        # ne jamais faire tomber le serveur
        print(f"[Erreur client {addr}] {e!r}")
    finally:
        hub.client_left(c)
        c.close()


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"


class Server:
    def __init__(self, host="0.0.0.0", port=DEFAULT_PORT):
        self.host, self.port = host, port
        self.hub = Hub()

    def _maintenance(self):
        last_ping = time.time()
        while True:
            time.sleep(1)
            try:
                self.hub.tick()
                if time.time() - last_ping >= PING_INTERVAL:
                    last_ping = time.time()
                    with self.hub.lock:
                        for c in list(self.hub.clients):
                            c.send({"type": "ping"})
            except Exception as e:
                print(f"[Maintenance] {e!r}")

    def start_background(self):
        """Démarre le serveur dans des threads (serveur intégré à l'application).
        Lève OSError si le port est déjà utilisé."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((self.host, self.port))
        except OSError:
            sock.close()
            raise
        sock.listen(50)
        self._sock = sock
        threading.Thread(target=self._maintenance, daemon=True).start()
        threading.Thread(target=self._accept_loop, args=(sock,), daemon=True).start()

    def stop(self):
        try:
            self._sock.close()
        except Exception:
            pass

    def _accept_loop(self, sock):
        while True:
            try:
                conn, addr = sock.accept()
            except OSError:
                return
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            threading.Thread(target=serve_client, args=(self.hub, conn, addr),
                             daemon=True).start()

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.host, self.port))
        sock.listen(50)
        threading.Thread(target=self._maintenance, daemon=True).start()

        print("=" * 52)
        print("  Serveur d'échecs démarré")
        print(f"  Écoute sur     : {self.host}:{self.port}")
        print(f"  Adresse locale : {local_ip()}:{self.port} (tests en réseau local)")
        print("  Les joueurs utilisent l'adresse publique définie dans server_config.py")
        print("=" * 52)
        try:
            while True:
                conn, addr = sock.accept()
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                threading.Thread(target=serve_client, args=(self.hub, conn, addr),
                                 daemon=True).start()
        except KeyboardInterrupt:
            print("\nServeur arrêté.")
        finally:
            sock.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Serveur d'échecs en ligne")
    import os
    env_port = int(os.environ.get("PORT", DEFAULT_PORT))   # beaucoup d'hébergeurs fournissent PORT
    parser.add_argument("--port", type=int, default=env_port,
                        help=f"Port d'écoute (défaut : {env_port})")
    args = parser.parse_args()
    Server(port=args.port).run()
