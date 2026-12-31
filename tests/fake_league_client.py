"""A stand-in for the League client's local API, for tests and demos (no League needed).

    client = FakeLeagueClient()          # plain HTTP; FakeLeagueClient(certfile=...) for HTTPS like the real one
    client.start(); client.write_lockfile(folder)
    client.set("phase", "ChampSelect"); client.set("session", {...})   # pushed to WebSocket subscribers

Run it on its own to script a whole champ select against the desktop app:
    python tests/fake_league_client.py <folder for the lockfile> [certfile]
"""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import ssl
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

RANK_PATH = "/lol-ranked/v1/current-ranked-stats"
URIS = {"phase": "/lol-gameflow/v1/gameflow-phase", "lobby": "/lol-lobby/v2/lobby", "session": "/lol-champ-select/v1/session"}
EVENT_NAMES = {"phase": "OnJsonApiEvent_lol-gameflow_v1_gameflow-phase", "lobby": "OnJsonApiEvent_lol-lobby_v2_lobby",
               "session": "OnJsonApiEvent_lol-champ-select_v1_session"}
PAGES_PATH = "/lol-perks/v1/pages"
PASSWORD = "test-password"
HISTORY_URI = "/lol-match-history/v1/products/lol/current-summoner/matches"


def game(game_id: int, champion: int, won: bool, queue: int = 420, seconds: int = 1800) -> dict:
    return {"gameId": game_id, "queueId": queue, "gameDuration": seconds,
            "participants": [{"championId": champion, "stats": {"win": won}}]}


def rune_page(page_id: int, name: str, current: bool = False, modified: int = 0, deletable: bool = True) -> dict:
    return {"id": page_id, "name": name, "current": current, "lastModified": modified, "isDeletable": deletable, "isValid": True,
            "primaryStyleId": 8000, "subStyleId": 8400, "selectedPerkIds": []}


def _frame(text: str) -> bytes:
    data = text.encode()
    n = len(data)
    head = b"\x81" + (bytes([n]) if n < 126 else (b"\x7e" + struct.pack(">H", n) if n < 65536 else b"\x7f" + struct.pack(">Q", n)))
    return head + data


class FakeLeagueClient:
    def __init__(self, certfile: str | None = None, websocket: bool = True):
        self.state = {"phase": "None", "lobby": None, "session": None}
        self.subscribers: list[tuple[socket.socket, set[str]]] = []
        self.lock = threading.Lock()
        self.certfile, self.websocket = certfile, websocket
        self.requests: list[str] = []
        self.tier: str | None = None  # e.g. "GOLD"
        self.region = ""  # e.g. "EUNE"
        self.history: list[dict] = []  # newest first, see game()
        self.answers: dict[str, object] = {}  # anything else: path -> what it says
        self.pages: list[dict] = []  # rune pages, see rune_page()
        self.max_pages = 2
        self.refuse_pages = False
        self.writes: list[tuple[str, str]] = []  # everything that was asked to change
        client = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.headers.get("Authorization") != "Basic " + base64.b64encode(f"riot:{PASSWORD}".encode()).decode():
                    return self._send(401, {"message": "bad auth"})
                if self.headers.get("Upgrade", "").lower() == "websocket":
                    return self._websocket() if client.websocket else self._send(404, {})
                client.requests.append(self.path)
                if self.path == RANK_PATH and client.tier:
                    return self._send(200, {"queueMap": {"RANKED_SOLO_5x5": {"queueType": "RANKED_SOLO_5x5", "tier": client.tier}}})
                if self.path == "/riotclient/region-locale" and client.region:
                    return self._send(200, {"locale": "en_US", "region": client.region})
                if self.path.startswith(HISTORY_URI) and client.history:
                    q = {k: int(v[0]) for k, v in parse_qs(urlsplit(self.path).query).items()}
                    page = client.history[q["begIndex"]:min(q["endIndex"] + 1, q["begIndex"] + 20)]  # 20 at a time
                    return self._send(200, {"games": {"gameCount": len(page), "games": page}})
                if self.path in client.answers:
                    return self._send(200, client.answers[self.path])
                if self.path == PAGES_PATH:
                    return self._send(200, client.pages)
                if self.path == "/lol-perks/v1/inventory":
                    own = sum(p["isDeletable"] for p in client.pages)
                    return self._send(200, {"ownedPageCount": client.max_pages, "customPageCount": own, "canAddCustomPage": own < client.max_pages})
                kind = next((k for k, uri in URIS.items() if uri == self.path), None)
                if kind is None or client.state[kind] is None:
                    return self._send(404, {"httpStatus": 404, "message": "not found"})
                self._send(200, client.state[kind])

            def do_DELETE(self):
                client.writes.append(("DELETE", self.path))
                left = [p for p in client.pages if self.path != f"{PAGES_PATH}/{p['id']}"]
                found, client.pages = len(left) < len(client.pages), left
                self._send(204 if found else 404, None)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                client.writes.append(("POST", self.path))
                if self.path != PAGES_PATH or client.refuse_pages and body["name"].startswith("Peel"):
                    return self._send(400, {"message": "no"})
                if sum(p["isDeletable"] for p in client.pages) >= client.max_pages:
                    return self._send(400, {"message": "Max pages reached"})
                if body.get("current"):
                    for p in client.pages:
                        p["current"] = False
                client.pages.append({**rune_page(max([p["id"] for p in client.pages], default=0) + 1, ""), **body})
                self._send(200, client.pages[-1])

            def _send(self, code, body):
                data = b"" if body is None else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _websocket(self):
                accept = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
                self.wfile.write(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode())
                self.wfile.flush()
                topics: set[str] = set()
                with client.lock:
                    client.subscribers.append((self.connection, topics))
                try:
                    while True:
                        b1, b2 = self.rfile.read(2)
                        n = b2 & 0x7F
                        if n == 126:
                            n = struct.unpack(">H", self.rfile.read(2))[0]
                        elif n == 127:
                            n = struct.unpack(">Q", self.rfile.read(8))[0]
                        mask = self.rfile.read(4)
                        data = bytes(b ^ mask[i % 4] for i, b in enumerate(self.rfile.read(n)))
                        if b1 & 0x0F == 8:
                            break
                        msg = json.loads(data)
                        if msg[0] == 5:
                            topics.add(msg[1])
                except (OSError, ValueError):
                    pass
                finally:
                    with client.lock:
                        client.subscribers = [s for s in client.subscribers if s[0] is not self.connection]
                self.close_connection = True

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        if certfile:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(certfile)
            self.server.socket = ctx.wrap_socket(self.server.socket, server_side=True)
        self.port = self.server.server_address[1]

    def start(self) -> "FakeLeagueClient":
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        with self.lock:
            for sock, _ in self.subscribers:
                try:
                    sock.close()
                except OSError:
                    pass

    def write_lockfile(self, folder: Path) -> Path:
        path = Path(folder) / "lockfile"
        path.write_text(f"LeagueClient:1234:{self.port}:{PASSWORD}:{'https' if self.certfile else 'http'}")
        return path

    def subscribed(self, kind: str) -> bool:
        with self.lock:
            return any(EVENT_NAMES[kind] in topics for _s, topics in self.subscribers)

    def set(self, kind: str, data) -> None:
        self.state[kind] = data
        event = [8, EVENT_NAMES[kind], {"data": data, "eventType": "Delete" if data is None else "Update", "uri": URIS[kind]}]
        frame = _frame(json.dumps(event))
        with self.lock:
            for sock, topics in list(self.subscribers):
                if EVENT_NAMES[kind] in topics:
                    try:
                        sock.sendall(frame)
                    except OSError:
                        pass


# ------------------------------------------------------------------ a scripted ranked game

def session(my_lane="jungle", allies=(), enemies=(), bans=(), my_ban=None):
    """allies: [(position, championId, locked)], me = index 1; enemies: [championId or 0].
    my_ban: None (no ban for you), 0 (you still have to ban) or the champion id you banned."""
    my_team = [{"cellId": i, "assignedPosition": pos, "championId": cid if locked else 0,
                "championPickIntent": 0 if locked else cid, "spell1Id": 4, "spell2Id": 11 if pos == "jungle" else 14} for i, (pos, cid, locked) in enumerate(allies)]
    their = [{"cellId": 5 + i, "assignedPosition": "", "championId": cid, "championPickIntent": 0} for i, cid in enumerate(enemies)]
    actions = [[{"actorCellId": c["cellId"], "championId": c["championId"], "completed": True, "type": "pick"}]
               for c in my_team + their if c["championId"]]
    actions.append([{"actorCellId": 0, "championId": b, "completed": True, "type": "ban"} for b in bans])
    if my_ban is not None:
        actions.append([{"actorCellId": 1, "championId": my_ban, "completed": bool(my_ban), "isInProgress": not my_ban, "type": "ban"}])
    return {"localPlayerCellId": 1, "myTeam": my_team, "theirTeam": their, "actions": actions,
            "bans": {"myTeamBans": [], "theirTeamBans": []}, "timer": {"phase": "BAN_PICK"}}


# Garen 86, Lee Sin 64, Jarvan IV 59, Kha'Zix 121, Yasuo 157, Ahri 103, Jinx 222, Thresh 412, Darius 122, Kai'Sa 145, Lulu 117, Sylas 517
ALLIES_START = [("top", 86, False), ("jungle", 0, False), ("middle", 103, False), ("bottom", 222, False), ("utility", 412, False)]


def script(client: FakeLeagueClient, pace: float = 1.0):
    step = lambda s: time.sleep(s * pace)  # noqa: E731
    client.set("phase", "Lobby")
    client.set("lobby", {"localMember": {"firstPositionPreference": "JUNGLE", "secondPositionPreference": "TOP"}})
    step(3)
    client.set("phase", "Matchmaking")
    step(3)
    client.set("phase", "ChampSelect")
    client.set("session", session(allies=ALLIES_START, bans=(157, 121)))
    step(3)
    allies = [("top", 86, True), ("jungle", 59, False), ("middle", 103, False), ("bottom", 222, False), ("utility", 412, False)]
    client.set("session", session(allies=allies, enemies=(0, 0, 145, 0, 0), bans=(157, 121)))
    step(3)
    client.set("session", session(allies=allies, enemies=(0, 0, 145, 117, 0), bans=(157, 121)))
    step(3)
    client.set("session", session(allies=allies, enemies=(266, 0, 145, 117, 0), bans=(157, 121)))  # Aatrox
    step(3)
    client.set("session", session(allies=allies, enemies=(266, 122, 145, 117, 0), bans=(157, 121)))  # Darius
    step(20)


if __name__ == "__main__":
    c = FakeLeagueClient(certfile=sys.argv[2] if len(sys.argv) > 2 else None).start()
    print("lockfile:", c.write_lockfile(Path(sys.argv[1])), flush=True)
    while True:
        script(c)
