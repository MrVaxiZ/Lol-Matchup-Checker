"""Talks to the League of Legends client running on this PC (Riot's local "LCU" API).

While the client is open it serves a small HTTPS + WebSocket API on 127.0.0.1. Its port and password
are written to a `lockfile` in the League install folder:

    LeagueClient:<pid>:<port>:<password>:https

We read the game phase (lobby / queue / champ select), the lobby (which role you queued for) and the
champ select session (your assigned role, both teams' picks). The only thing we ever change is one rune
page, and only if you ask for it (rune_page.py).

Speed: the WebSocket pushes every change the moment it happens (no polling delay). If it can't
be used, we poll over HTTPS every POLL_SECONDS instead (a local request takes a few ms).
Everything here is standard library: no extra packages in the .exe.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

POLL_SECONDS = 0.25
FIND_EVERY_SECONDS = 2.0
EVENTS = {  # WebSocket event name -> what we call it
    "OnJsonApiEvent_lol-gameflow_v1_gameflow-phase": "phase",
    "OnJsonApiEvent_lol-lobby_v2_lobby": "lobby",
    "OnJsonApiEvent_lol-champ-select_v1_session": "session",
}
ENDPOINTS = {"phase": "/lol-gameflow/v1/gameflow-phase", "lobby": "/lol-lobby/v2/lobby",
             "session": "/lol-champ-select/v1/session"}


@dataclass(frozen=True)
class Credentials:
    port: int
    password: str
    protocol: str = "https"

    @property
    def auth_header(self) -> str:
        return "Basic " + base64.b64encode(f"riot:{self.password}".encode()).decode()


# ------------------------------------------------------------------ finding the client

def parse_lockfile(text: str) -> Credentials | None:
    parts = text.strip().split(":")
    if len(parts) < 5 or not parts[2].isdigit():
        return None
    return Credentials(int(parts[2]), parts[3], parts[4] or "https")


def _install_dirs() -> list[Path]:
    """Where League may be installed: Riot's own record of it first, then the usual places."""
    dirs: list[Path] = []
    if os.environ.get("LMC_LEAGUE_DIR"):
        dirs.append(Path(os.environ["LMC_LEAGUE_DIR"]))
    program_data = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
    settings = program_data / "Riot Games" / "Metadata" / "league_of_legends.live" / "league_of_legends.live.product_settings.yaml"
    try:
        m = re.search(r'product_install_full_path:\s*"?([^"\r\n]+)"?', settings.read_text(encoding="utf-8", errors="ignore"))
        if m:
            dirs.append(Path(m.group(1).strip()))
    except OSError:
        pass
    if sys.platform == "win32":
        for drive in "CDEFG":
            dirs += [Path(f"{drive}:/Riot Games/League of Legends"), Path(f"{drive}:/Games/Riot Games/League of Legends")]
    else:
        dirs.append(Path("/Applications/League of Legends.app/Contents/LoL"))
    return list(dict.fromkeys(dirs))


def _process_running(name: str) -> bool:
    """Is a program running? (Windows; a few ms, starts nothing)"""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    for fn in (kernel32.Process32FirstW, kernel32.Process32NextW):
        fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snapshot in (None, wintypes.HANDLE(-1).value):
        raise OSError("can't list the running programs")
    try:
        entry = Entry(dwSize=ctypes.sizeof(Entry))
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        if not more:
            raise OSError("can't list the running programs")
        while more:
            if entry.szExeFile.lower() == name.lower():
                return True
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        return False
    finally:
        kernel32.CloseHandle(snapshot)


def _from_process() -> Credentials | None:
    """Fallback when the lockfile isn't where we look: read the client's command line (Windows, ~1 s)."""
    if sys.platform != "win32":
        return None
    try:
        if not _process_running("LeagueClientUx.exe"):
            return None  # League is closed: don't start PowerShell for nothing
    except Exception:  # noqa: BLE001 - can't tell: look the slow way
        pass
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process -Filter \"Name='LeagueClientUx.exe'\").CommandLine"],
            capture_output=True, text=True, timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    port = re.search(r"--app-port=(\d+)", out)
    token = re.search(r"--remoting-auth-token=([\w-]+)", out)
    return Credentials(int(port.group(1)), token.group(1)) if port and token else None


class Finder:
    """Finds the running client. Remembers which folder worked so later checks are one file read."""

    def __init__(self, lockfile: str | None = None):
        self.fixed = Path(lockfile) if lockfile else (Path(os.environ["LMC_LOCKFILE"]) if os.environ.get("LMC_LOCKFILE") else None)
        self.known: Path | None = None
        self._last_process_check = float("-inf")

    def find(self) -> Credentials | None:
        paths = [self.fixed] if self.fixed else ([self.known] if self.known else []) + [d / "lockfile" for d in _install_dirs()]
        for path in paths:
            try:
                creds = parse_lockfile(path.read_text(encoding="utf-8"))
            except OSError:
                continue
            if creds:
                self.known = path
                return creds
        if not self.fixed and time.monotonic() - self._last_process_check > 15:
            self._last_process_check = time.monotonic()
            return _from_process()
        return None


# ------------------------------------------------------------------ HTTPS + WebSocket

def _ssl_context() -> ssl.SSLContext:
    # The client uses a certificate signed by Riot's own root, for 127.0.0.1 only. We only ever
    # connect to 127.0.0.1, so not checking it is safe and saves shipping Riot's certificate.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


class Http:
    """Keeps one connection open (local requests then take ~1-3 ms)."""

    def __init__(self, creds: Credentials, timeout: float = 3.0):
        self.creds, self.timeout = creds, timeout
        self.conn: http.client.HTTPConnection | None = None

    def get(self, path: str):
        """JSON at `path`, or None if the client says there's nothing there (404, e.g. no lobby)."""
        status, data = self.ask("GET", path)
        if status == 404:
            return None
        if status >= 400:
            raise OSError(f"League client answered {status} for {path}")
        return data

    def ask(self, method: str, path: str, body=None) -> tuple[int, object]:
        """(status, JSON) of any request."""
        headers = {"Authorization": self.creds.auth_header, "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        for attempt in (0, 1):
            if self.conn is None:
                if self.creds.protocol == "https":
                    self.conn = http.client.HTTPSConnection("127.0.0.1", self.creds.port, timeout=self.timeout, context=_ssl_context())
                else:
                    self.conn = http.client.HTTPConnection("127.0.0.1", self.creds.port, timeout=self.timeout)
            try:
                self.conn.request(method, path, None if body is None else json.dumps(body), headers)
                resp = self.conn.getresponse()
                answer = resp.read()
            except (OSError, http.client.HTTPException):
                self.close()
                if attempt or method == "POST":  # it may have arrived: don't do it twice
                    raise
                continue
            try:
                return resp.status, json.loads(answer) if answer else None
            except ValueError:
                return resp.status, None
        raise OSError("no answer")

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None


class WebSocket:
    """Just enough of a WebSocket client for the League client (text messages, ping/pong, close)."""

    def __init__(self, creds: Credentials, timeout: float = 3.0):
        raw = socket.create_connection(("127.0.0.1", creds.port), timeout=timeout)
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock = _ssl_context().wrap_socket(raw, server_hostname="127.0.0.1") if creds.protocol == "https" else raw
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{creds.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nAuthorization: {creds.auth_header}\r\n\r\n"
        ).encode())
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise OSError("League client closed the connection during the WebSocket handshake")
            self.buf += chunk
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        status_line = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status_line + b" ":
            raise OSError("League client refused the WebSocket: " + status_line.decode(errors="replace"))
        self.sock.settimeout(None)

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(max(65536, n - len(self.buf)))
            if not chunk:
                raise OSError("League client closed the connection")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, text: str, opcode: int = 1) -> None:
        payload = text.encode() if isinstance(text, str) else text
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def recv(self) -> str | None:
        """The next text message (None when the client closes the connection)."""
        parts: list[bytes] = []
        while True:
            b1, b2 = self._read(2)
            opcode, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else b""
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 8:
                return None
            if opcode == 9:
                self.send(data, opcode=10)
                continue
            if opcode in (1, 2, 0):
                parts.append(data)
                if b1 & 0x80:
                    return b"".join(parts).decode("utf-8", errors="replace")

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


# ------------------------------------------------------------------ who won

RESULT_PATH = "/lol-end-of-game/v1/eog-stats-block"
GAME_PATH = "/lol-gameflow/v1/session"
RESULT_TRIES, RESULT_EVERY_SECONDS = 15, 2.0


def read_result(stats, session) -> bool | None:
    """Did you win the game that just ended? None if that can't be said for sure: a remake, not exactly one winner, or
    numbers that belong to another game."""
    try:
        game = int(stats["gameId"])
        if not game or game != int(session["gameData"]["gameId"]) or stats.get("gameEndedInEarlySurrender") or stats.get("teamEarlySurrendered"):
            return None
        teams = [(t["isPlayerTeam"], t["isWinningTeam"]) for t in stats["teams"]]
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    return {((True, True), (False, False)): True, ((False, True), (True, False)): False}.get(tuple(sorted(teams, reverse=True, key=lambda t: t[1])))


# ------------------------------------------------------------------ watcher

class Watcher:
    """Background thread: finds the client, keeps connected, and reports every change.

    on_event(kind, data, received_at) is called from this thread with kind "status" (text),
    "result" (True or False: you won or lost the game that just ended), "phase" (e.g. "Lobby", "Matchmaking", "ChampSelect"), "lobby" (dict or None), "session"
    (dict or None) "player" (your rank and results, see player.py) or
    "region" (your server, e.g. "EUNE"). received_at is time.perf_counter() when the change reached us.
    """

    def __init__(self, on_event: Callable[[str, object, float], None], finder: Finder | None = None):
        self.on_event = on_event
        self.finder = finder or Finder()
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name="league-client")
        self.ws: WebSocket | None = None
        self.connected = False
        self.creds: Credentials | None = None
        self._asked = 0  # how often the result of a game was asked for
        self._played = False  # a game was played since your results were last read

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stopped.set()
        if self.ws:
            self.ws.close()

    def refresh(self) -> None:
        """Ask for everything again, in the background."""
        creds = self.creds

        def work() -> None:
            http_ = Http(creds)
            try:
                self._snapshot(http_)
            except (OSError, ValueError, http.client.HTTPException):
                pass  # not there: it's being looked for anyway
            finally:
                http_.close()
        if self.connected and creds:
            threading.Thread(target=work, daemon=True, name="refresh").start()
            self._load_player()

    def _emit(self, kind: str, data, at: float | None = None) -> None:
        self.on_event(kind, data, at if at is not None else time.perf_counter())
        if kind == "phase":
            if data in ("PreEndOfGame", "EndOfGame"):
                self._load_result()
            if data == "InProgress":
                self._played = True
            elif self._played and data in ("EndOfGame", "Lobby", "None") and self.connected:
                self._played = False
                self._load_player(wait_s=8)  # Riot needs a moment to add the game to your history

    def _load_result(self) -> None:
        """Did you win? In the background, and more than once: it takes the client a moment to know."""
        creds, self._asked = self.creds, self._asked + 1
        asked = self._asked

        def work() -> None:
            http_ = Http(creds)
            try:
                for _ in range(RESULT_TRIES):
                    try:
                        won = read_result(http_.get(RESULT_PATH), http_.get(GAME_PATH))
                    except (OSError, ValueError, http.client.HTTPException):
                        won = None
                    if asked != self._asked:  # asked again meanwhile
                        return
                    if won is not None:
                        self._emit("result", won)
                        return
                    if self.stopped.wait(RESULT_EVERY_SECONDS):
                        return
            finally:
                http_.close()
        if creds:
            threading.Thread(target=work, daemon=True, name="result").start()

    def _load_player(self, wait_s: float = 0.0) -> None:
        """Read your rank and recent results in the background, on a connection of its own."""
        creds = self.creds

        def work() -> None:
            from . import player

            if self.stopped.wait(wait_s):
                return
            http_ = Http(creds, timeout=20.0)
            try:
                self._emit("player", player.load(http_))
                self._emit("region", (http_.get(player.REGION_PATH) or {}).get("region"))
            except Exception:  # noqa: BLE001 - nice to have, never needed
                pass
            finally:
                http_.close()

        threading.Thread(target=work, daemon=True, name="player").start()

    def _run(self) -> None:
        last_status = None
        while not self.stopped.is_set():
            creds = self.finder.find()
            if not creds:
                if last_status != "waiting":
                    self._emit("status", "waiting")
                    last_status = "waiting"
                self.stopped.wait(FIND_EVERY_SECONDS)
                continue
            try:
                self._session(creds)
            except (OSError, ValueError, http.client.HTTPException):
                pass
            except Exception:  # noqa: BLE001 - never stop following the client: connect again
                threading.excepthook(threading.ExceptHookArgs((*sys.exc_info(), threading.current_thread())))
            if self.connected:
                self.connected = False
                self._emit("session", None)
                self._emit("phase", "None")
                last_status = None
            if last_status != "waiting":  # e.g. a lockfile left behind by a client that crashed
                self._emit("status", "waiting")
                last_status = "waiting"
            self.stopped.wait(1.0)

    def _snapshot(self, http_: Http) -> None:
        for kind, path in ENDPOINTS.items():
            self._emit(kind, http_.get(path))

    def _session(self, creds: Credentials) -> None:
        http_ = Http(creds)
        try:
            phase = http_.get(ENDPOINTS["phase"])  # also checks the client is really there
        except OSError:
            http_.close()
            raise
        self.connected, self.creds = True, creds
        self._load_player()
        try:
            self.ws = WebSocket(creds)
            for name in EVENTS:
                self.ws.send(json.dumps([5, name]))
        except OSError:
            self.ws = None
        self._emit("status", "connected" if self.ws else "connected-polling")
        self._emit("phase", phase)
        self._snapshot(http_)
        try:
            if self.ws:
                self._listen()
            else:
                self._poll(http_)
        finally:
            http_.close()
            if self.ws:
                self.ws.close()
                self.ws = None

    def _listen(self) -> None:
        while not self.stopped.is_set():
            text = self.ws.recv()
            at = time.perf_counter()
            if text is None:
                return
            try:
                msg = json.loads(text)
            except ValueError:
                continue
            if not (isinstance(msg, list) and len(msg) >= 3 and msg[0] == 8):
                continue
            kind = EVENTS.get(msg[1])
            payload = msg[2] if isinstance(msg[2], dict) else {}
            if kind:
                self._emit(kind, None if payload.get("eventType") == "Delete" else payload.get("data"), at)

    def _poll(self, http_: Http) -> None:
        seen: dict[str, str] = {}
        while not self.stopped.is_set():
            phase = http_.get(ENDPOINTS["phase"])
            kinds = ["phase", "lobby"] + (["session"] if phase == "ChampSelect" else [])
            for kind in kinds:
                data = phase if kind == "phase" else http_.get(ENDPOINTS[kind])
                key = json.dumps(data, sort_keys=True)
                if seen.get(kind) != key:
                    seen[kind] = key
                    self._emit(kind, data)
            if phase != "ChampSelect" and seen.get("session") not in (None, "null"):
                seen["session"] = "null"
                self._emit("session", None)
            self.stopped.wait(POLL_SECONDS if phase in ("ChampSelect", "Matchmaking", "ReadyCheck") else 1.0)
