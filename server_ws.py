"""
server_ws.py — Serveur WebSocket pour le jeu d'échecs
======================================================
Remplace server.py pour permettre aux navigateurs (PC + mobile) de jouer.
Même protocole JSON que server.py, mais sur WebSocket au lieu de TCP.

Installation (une seule fois) :
    pip install websockets

Usage :
    python server_ws.py                  # port 8765 par défaut
    python server_ws.py --port 9000

Partage :
  - LAN  : partagez votre IP locale  ex. ws://192.168.1.10:8765
  - Internet : utilisez ngrok         ngrok http 8765  (puis wss://...)
"""

import asyncio
import json
import argparse
import socket
import time

try:
    import websockets
    from websockets.server import WebSocketServerProtocol
except ImportError:
    print("=" * 55)
    print("  ERREUR : le module 'websockets' n'est pas installé.")
    print("  Lancez :  pip install websockets")
    print("=" * 55)
    raise SystemExit(1)

DEFAULT_PORT   = 8765
PING_INTERVAL  = 20   # secondes


# ──────────────────────────────────────────────────────────────
#  Salle de jeu
# ──────────────────────────────────────────────────────────────
class Room:
    def __init__(self, room_id: int):
        self.id      = room_id
        self.players = []   # list of (ws, name, color)
        self.started = False
        print(f"[Salle {self.id}] Créée, en attente des joueurs…")

    async def send_to(self, ws, msg: dict):
        try:
            await ws.send(json.dumps(msg))
        except Exception:
            pass

    async def player_joined(self, ws, name: str):
        color = "white" if len(self.players) == 0 else "black"
        self.players.append({"ws": ws, "name": name, "color": color, "alive": True})
        print(f"[Salle {self.id}] {name} ({color}) connecté")

        if len(self.players) == 1:
            await self.send_to(ws, {"type": "waiting"})
        else:
            p1, p2 = self.players
            await self.send_to(p1["ws"], {"type": "welcome", "color": p1["color"], "opponent": p2["name"]})
            await self.send_to(p2["ws"], {"type": "welcome", "color": p2["color"], "opponent": p1["name"]})
            await self.send_to(p1["ws"], {"type": "start"})
            await self.send_to(p2["ws"], {"type": "start"})
            self.started = True
            print(f"[Salle {self.id}] Partie démarrée : {p1['name']} (blanc) vs {p2['name']} (noir)")

    async def player_left(self, ws):
        leaver = next((p for p in self.players if p["ws"] is ws), None)
        if leaver:
            leaver["alive"] = False
            self.players = [p for p in self.players if p["ws"] is not ws]
            print(f"[Salle {self.id}] {leaver['name']} déconnecté")
            for p in self.players:
                if p["alive"]:
                    await self.send_to(p["ws"], {"type": "resign", "color": leaver["color"]})

    async def relay(self, sender_ws, msg: dict):
        mtype = msg.get("type")
        if mtype == "pong":
            return
        sender = next((p for p in self.players if p["ws"] is sender_ws), None)
        if not sender:
            return
        for p in self.players:
            if p["ws"] is not sender_ws and p["alive"]:
                if mtype == "move":
                    await self.send_to(p["ws"], {"type": "move", "data": msg.get("data")})
                elif mtype == "chat":
                    await self.send_to(p["ws"], {"type": "chat", "name": sender["name"], "text": msg.get("text", "")[:200]})
                elif mtype == "resign":
                    await self.send_to(p["ws"], {"type": "resign", "color": sender["color"]})


# ──────────────────────────────────────────────────────────────
#  Serveur principal
# ──────────────────────────────────────────────────────────────
class ChessServer:
    def __init__(self, port: int):
        self.port     = port
        self.rooms    = []
        self._room_id = 0

    def _get_room(self) -> Room:
        for room in self.rooms:
            if len(room.players) < 2 and not room.started:
                return room
        self._room_id += 1
        room = Room(self._room_id)
        self.rooms.append(room)
        return room

    async def _ping_loop(self):
        while True:
            await asyncio.sleep(PING_INTERVAL)
            for room in list(self.rooms):
                for p in list(room.players):
                    if p["alive"]:
                        await room.send_to(p["ws"], {"type": "ping"})

    async def handle(self, ws):
        room = None
        try:
            # 1. Attendre le message "join"
            raw  = await asyncio.wait_for(ws.recv(), timeout=30)
            msg  = json.loads(raw)
            name = msg.get("name", "Joueur")[:24] if msg.get("type") == "join" else "Joueur"

            room = self._get_room()
            await room.player_joined(ws, name)

            # 2. Boucle principale
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                await room.relay(ws, msg)

        except asyncio.TimeoutError:
            pass
        except Exception as e:
            print(f"[Connexion] Erreur : {e}")
        finally:
            if room:
                await room.player_left(ws)
            # Nettoyer les salles vides et terminées
            self.rooms = [r for r in self.rooms if r.players]

    async def run(self):
        asyncio.create_task(self._ping_loop())
        try:
            local_ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            local_ip = "127.0.0.1"

        print("=" * 55)
        print("  Serveur d'échecs WebSocket démarré")
        print(f"  IP locale  :  ws://{local_ip}:{self.port}")
        print(f"  Localhost  :  ws://127.0.0.1:{self.port}")
        print()
        print("  ➤ LAN : partagez l'IP locale avec votre adversaire")
        print("  ➤ Internet : lancez  ngrok http", self.port)
        print("=" * 55)

        async with websockets.serve(self.handle, "0.0.0.0", self.port):
            await asyncio.Future()   # tourne indéfiniment


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Serveur d'échecs WebSocket")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help=f"Port d'écoute (défaut : {DEFAULT_PORT})")
    args = parser.parse_args()

    server = ChessServer(args.port)
    asyncio.run(server.run())