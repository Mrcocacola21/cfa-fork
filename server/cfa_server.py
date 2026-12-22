#!/usr/bin/env python3
"""
A community lobby server for Cardfight!! Area (client 4.25-4.26).

Protocol recovered from the decompiled client (39dll, TCP):
  frame  = uint16 LE length + body
  body   = byte type + fields; short = int16 LE; string = short length + bytes (cp1251)

Resumable sessions (wsock32.dll 1.2+): the DLL starts the connection with b"CFAR" and
wraps the game stream in small frames with byte counters, so a dropped link is resumed
and nothing sent meanwhile is lost; see the "session layer" section. Older clients that
speak the plain game protocol are still served as before.

Run:  python cfa_server.py [--port 14800] [--host 0.0.0.0]
Python 3.8+ standard library only (psycopg when DATABASE_URL is set).
"""
import argparse
import asyncio
import base64
import hashlib
import json
import logging
import os
import secrets
import socket
import struct
import time

log = logging.getLogger("cfa")

# ---------------------------------------------------------------- constants
# client -> server
C_GAME = 1            # a move in a match (relayed to the opponent)
C_REVEAL = 2          # "reveal the top card" (relayed to the opponent)
C_MOVE = 200          # x, y   (no fields: old game list, ignored)
C_CHALLENGE = 201     # targetId, textVersion  (one field: old list, ignored)
C_LOGIN = 202
C_ACCEPT = 203        # challengerId
C_SLOT_LEGACY = 204
C_USERLIST_LEGACY = 205
C_BACK = 206          # left the match / the menu
C_CHAT = 207          # string (nickname already inside)
C_ROOM = 208          # roomId, x, y
C_WATCH = 209         # playerId, textVersion
C_SPRITE = 210        # spriteId
C_LOSE = 211
C_WIN = 212
C_HOUSE = 213
C_SLEEVE = 214        # sleeveId
C_REWARD = 215
C_STATUS = 216        # status
C_SEARCH = 217        # string "looking for a game"

# server -> client
S_GAME = 1
S_REVEAL = 2
S_OPP_LEFT = 15
S_WATCH_GAME = 16     # player, then like S_GAME
S_LOGIN_OK = 100      # myId
S_PLAYER_ADD = 101    # id, x, y, status, sprite, nick, search
S_MATCH_START = 102   # sleeveOp, sleeveMe
S_PLAYER_MOVE = 103   # id, x, y
S_CHAT = 104          # string: table chat (ChatBox)
S_VERSION = 105       # 0 = "download the new version" and quit
S_PLAYER_DEL = 106    # id
S_CHALLENGE = 107     # fromId, textVersion
S_LOG = 108           # string: lobby chat (ChatBosSer)
S_STATUS = 109        # id, status
S_SPRITE = 115        # id, sprite
S_SLEEVE_OPEN = 116   # sleeveId
S_SEARCH = 117        # id, string
S_ERROR = 200         # login screen: 1 no such nick, 2 password, 3 nick taken; in the lobby: kick

# session layer (see SessionLink / Session)
SESSION_MAGIC = b"CFAR"
SESSION_VERSION = 1
F_WELCOME = 2         # token[16] + uint64 bytes of the client stream received
F_CLOSE = 3           # session is over (unknown token, kicked, server side closed)
F_DATA = 4            # a piece of the game stream
F_ACK = 5             # uint64 bytes of the peer's stream received
F_PING = 6
F_PONG = 7
F_BYE = 8             # client: the game closed its socket, end the session now
F_MAX = 1 << 20
CHUNK = 65536

ST_LOBBY, ST_FIGHT, ST_WATCH, ST_DECK, ST_SOLO = 0, 1, 2, 3, 4
START_ROOM = 1        # room3 = global.PlayerROOM 1 after login


# ---------------------------------------------------------------- buffers
class Writer:
    def __init__(self, mtype):
        self.b = bytearray([mtype & 0xFF])

    def short(self, v):
        self.b += struct.pack("<h", max(-32768, min(32767, int(v))))
        return self

    def byte(self, v):
        self.b.append(int(v) & 0xFF)
        return self

    def string(self, s):
        raw = s.encode("cp1251", "replace") if isinstance(s, str) else bytes(s)
        raw = raw[:2000]
        self.short(len(raw))
        self.b += raw
        return self

    def frame(self):
        return struct.pack("<H", len(self.b)) + bytes(self.b)


class Reader:
    def __init__(self, data):
        self.d, self.p = data, 0

    def left(self):
        return len(self.d) - self.p

    def byte(self):
        v = self.d[self.p]
        self.p += 1
        return v

    def short(self):
        v = struct.unpack_from("<h", self.d, self.p)[0]
        self.p += 2
        return v

    def string(self):
        n = self.short()
        raw = self.d[self.p:self.p + max(0, n)]
        self.p += max(0, n)
        return raw.decode("cp1251", "replace")


# ---------------------------------------------------------------- accounts
class Accounts:
    def __init__(self, path):
        self.path = path
        self.data = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    @staticmethod
    def _hash(pw, salt):
        return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt.encode(), 100_000).hex()

    def register(self, nick, pw):
        key = nick.lower()
        if key in self.data:
            return False
        salt = secrets.token_hex(8)
        self.data[key] = {"nick": nick, "salt": salt, "hash": self._hash(pw, salt),
                          "wins": 0, "losses": 0, "created": int(time.time())}
        self._save()
        return True

    def check(self, nick, pw):
        a = self.data.get(nick.lower())
        if not a:
            return 1
        return 0 if self._hash(pw, a["salt"]) == a["hash"] else 2

    def add_result(self, nick, win):
        a = self.data.get(nick.lower())
        if a:
            a["wins" if win else "losses"] += 1
            self._save()


class PgAccounts(Accounts):
    """The same accounts, but in Postgres (Neon etc.): DATABASE_URL.
    The table is small: it is read into memory at start, checks use memory,
    writes go to the database from a background thread (logins never wait for the network or a waking database)."""

    SCHEMA = """CREATE TABLE IF NOT EXISTS accounts (
        key text PRIMARY KEY, nick text NOT NULL, salt text NOT NULL, hash text NOT NULL,
        wins integer NOT NULL DEFAULT 0, losses integer NOT NULL DEFAULT 0, created bigint NOT NULL)"""

    def __init__(self, url, json_path=None):
        import queue
        import threading
        try:
            import psycopg
        except ImportError:
            raise SystemExit("DATABASE_URL is set but psycopg is missing: pip install \"psycopg[binary]\"")
        self.psycopg = psycopg
        self.url = url
        self.path = None
        self.conn = None
        self.q = queue.Queue()
        self.data = {}
        rows = self._run_startup()
        for key, nick, salt, h, wins, losses, created in rows:
            self.data[key] = {"nick": nick, "salt": salt, "hash": h,
                              "wins": wins, "losses": losses, "created": created}
        if not self.data and json_path and os.path.exists(json_path):
            with open(json_path, encoding="utf-8") as f:
                old = json.load(f)
            for key, a in old.items():
                self.data[key] = a
                self._insert(key, a)
            log.info("accounts: imported %d from %s", len(old), json_path)
        log.info("accounts: postgres, %d loaded", len(self.data))
        threading.Thread(target=self._writer, daemon=True).start()

    def _connect(self):
        if self.conn is None or self.conn.closed:
            self.conn = self.psycopg.connect(self.url, autocommit=True, connect_timeout=20,
                                             prepare_threshold=None)
        return self.conn

    def _run_startup(self):
        for attempt in range(6):            # Neon may take a few seconds to wake up
            try:
                c = self._connect()
                c.execute(self.SCHEMA)
                return c.execute("SELECT key, nick, salt, hash, wins, losses, created FROM accounts").fetchall()
            except self.psycopg.OperationalError as e:
                log.warning("database not ready (%s), retry %d", str(e).strip().splitlines()[0], attempt + 1)
                self.conn = None
                time.sleep(3)
        raise SystemExit("cannot reach the database from DATABASE_URL")

    def _writer(self):
        while True:
            sql, args = self.q.get()
            for attempt in range(10):
                try:
                    self._connect().execute(sql, args)
                    break
                except self.psycopg.OperationalError as e:
                    log.warning("database write failed (%s), retry %d", str(e).strip().splitlines()[0], attempt + 1)
                    self.conn = None
                    time.sleep(min(30, 2 ** attempt))
                except Exception:
                    log.exception("database write dropped: %s", sql.split()[0])
                    break

    def _insert(self, key, a):
        self.q.put(("INSERT INTO accounts (key, nick, salt, hash, wins, losses, created) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (key) DO NOTHING",
                    (key, a["nick"], a["salt"], a["hash"], a.get("wins", 0), a.get("losses", 0),
                     a.get("created", int(time.time())))))

    def register(self, nick, pw):
        key = nick.lower()
        if key in self.data:
            return False
        salt = secrets.token_hex(8)
        a = {"nick": nick, "salt": salt, "hash": self._hash(pw, salt),
             "wins": 0, "losses": 0, "created": int(time.time())}
        self.data[key] = a
        self._insert(key, a)
        return True

    def add_result(self, nick, win):
        key = nick.lower()
        a = self.data.get(key)
        if a:
            col = "wins" if win else "losses"
            a[col] += 1
            self.q.put(("UPDATE accounts SET %s = %s + 1 WHERE key = %%s" % (col, col), (key,)))

    def flush(self, timeout=10):
        end = time.monotonic() + timeout
        while not self.q.empty() and time.monotonic() < end:
            time.sleep(0.05)


# ---------------------------------------------------------------- models
class Match:
    def __init__(self, a, b):
        self.players = [a, b]          # a = player 1 for spectators
        self.history = []              # (playerNum, payload without type) for spectators
        self.watchers = set()

    def other(self, p):
        return self.players[1] if p is self.players[0] else self.players[0]

    def num(self, p):
        return 1 if p is self.players[0] else 2


# A sleeve the client lacks in Sprite/SleevesMini2 crashes the sleeve picker
# (and the match, if the opponent chose it). The current CFA files have s0..s1163 without s674.
DEFAULT_SLEEVE_MAX = 1163
DEFAULT_SLEEVE_MISSING = {674}


def sleeve_ids(cfg):
    if cfg.sleeve_dir:                  # take exactly the ones in the client folder
        import re
        ids = sorted({int(m.group(1)) for f in os.listdir(cfg.sleeve_dir)
                      if (m := re.fullmatch(r"s(\d+)\.png", f, re.I))})
        if ids:
            return ids
    return [i for i in range(cfg.sleeves + 1) if i not in DEFAULT_SLEEVE_MISSING]


class Player:
    def __init__(self, server, reader, writer):
        self.server = server
        self.reader, self.writer = reader, writer
        self.peer = writer.get_extra_info("peername")
        self.id = 0
        self.nick = ""
        self.logged_in = False
        self.room = START_ROOM
        self.x, self.y = 400, 160
        self.status = ST_LOBBY
        self.sprite = 1
        self.sleeve = 0
        self.search = ""
        self.text_version = 0
        self.match = None
        self.watching = None
        self.challenges = {}           # fromId -> time
        self.room_synced = False       # has the client got its location's player list
        self.sleeve_task = None
        self.announced = True          # do others in the location see this player
        self.last_seen = time.monotonic()

    def send(self, w):
        if not self.writer.is_closing():
            self.writer.write(w.frame())

    def add_msg(self):
        return (Writer(S_PLAYER_ADD).short(self.id).short(self.x).short(self.y)
                .short(self.status).short(self.sprite).string(self.nick).string(self.search))


# ---------------------------------------------------------------- server
class Server:
    def __init__(self, cfg):
        self.cfg = cfg
        url = os.environ.get("DATABASE_URL")
        self.accounts = PgAccounts(url, cfg.accounts) if url else Accounts(cfg.accounts)
        self.sleeve_ids = sleeve_ids(cfg)
        log.info("sleeves open: %d (max %d)", len(self.sleeve_ids), self.sleeve_ids[-1])
        self.players = {}              # id -> Player
        self.next_id = 1
        self.sessions = {}             # token -> Session

    # --- helpers
    def online(self):
        return [p for p in self.players.values() if p.logged_in]

    def in_room(self, room, exclude=None):
        return [p for p in self.online() if p.room == room and p is not exclude]

    def broadcast_room(self, room, w, exclude=None):
        for p in self.in_room(room, exclude):
            p.send(w)

    def broadcast_all(self, w, exclude=None):
        for p in self.online():
            if p is not exclude:
                p.send(w)

    def alloc_id(self):
        while self.next_id in self.players or self.next_id == 0:
            self.next_id = self.next_id % 900 + 1
        i = self.next_id
        self.next_id = self.next_id % 900 + 1
        return i

    def set_status(self, p, st):
        p.status = st
        self.broadcast_all(Writer(S_STATUS).short(p.id).short(st), exclude=p)

    def show_room_to(self, p):
        p.room_synced = True
        for o in self.in_room(p.room, exclude=p):
            if o.announced:             # no position yet -> shown later
                p.send(o.add_msg())

    async def drip_sleeves(self, p, batch=10, pause=0.5):
        try:
            ids = self.sleeve_ids
            for start in range(0, len(ids), batch):
                if p.writer.is_closing() or not p.logged_in:
                    return
                for s in ids[start:start + batch]:
                    p.send(Writer(S_SLEEVE_OPEN).short(s))
                await asyncio.sleep(pause)
        except asyncio.CancelledError:
            pass

    def announce(self, p):
        if p.announced or not p.logged_in or self.players.get(p.id) is not p:
            return
        p.announced = True
        msg = p.add_msg()
        for o in self.in_room(p.room, exclude=p):
            if o.room_synced:           # unsynced players will see it in sync_room
                o.send(msg)

    def sync_room(self, p):
        if p.logged_in and not p.room_synced and self.players.get(p.id) is p and not p.writer.is_closing():
            self.show_room_to(p)

    # --- connection
    async def handle(self, reader, writer):
        p = Player(self, reader, writer)
        sess = getattr(writer, "session", None)
        if sess:
            sess.player = p
        log.info("connect %s%s", p.peer, " (resumable)" if sess else "")
        try:
            while True:
                hdr = await asyncio.wait_for(reader.readexactly(2), timeout=self.cfg.idle)
                (n,) = struct.unpack("<H", hdr)
                body = await reader.readexactly(n) if n else b""
                p.last_seen = time.monotonic()
                if body:
                    try:
                        self.dispatch(p, Reader(body))
                    except (IndexError, struct.error) as e:
                        log.warning("bad packet from %s type=%s: %s", p.nick or p.peer, body[0], e)
                await writer.drain()
        except asyncio.TimeoutError:
            if p.logged_in:
                p.send(Writer(S_ERROR).short(0))
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            self.disconnect(p)
            writer.close()
            log.info("disconnect %s %s", p.nick, p.peer)

    def disconnect(self, p):
        if p.sleeve_task:
            p.sleeve_task.cancel()
        if p.id in self.players and self.players[p.id] is p:
            del self.players[p.id]
        if p.match:
            self.leave_match(p)
        if p.watching:
            p.watching.watchers.discard(p)
        if p.logged_in:
            p.logged_in = False
            self.broadcast_room(p.room, Writer(S_PLAYER_DEL).short(p.id))
            self.broadcast_all(Writer(S_LOG).string(f"{p.nick} left the server."))

    # --- dispatch
    def dispatch(self, p, r):
        t = r.byte()
        if not p.logged_in:
            if t == C_LOGIN:
                self.on_login(p, r)
            return
        if not p.room_synced and t != C_ROOM:
            self.sync_room(p)           # the client is already in town and sending
        h = self.HANDLERS.get(t)
        if h:
            h(self, p, r)
        else:
            log.debug("unhandled type %d from %s", t, p.nick)

    def on_login(self, p, r):
        version = r.short()
        _filedec = r.byte()
        sprite = r.short()
        nick = r.string().strip()
        pw = r.string()
        mode = r.short()               # 1 = log in, 2 = register
        sleeve = r.short()
        search = r.string() if r.left() >= 2 else ""

        if not nick or len(nick) > 14:
            p.send(Writer(S_ERROR).short(1))
            return
        if mode == 2:
            if not self.accounts.register(nick, pw):
                p.send(Writer(S_ERROR).short(3))
                return
            log.info("registered %s", nick)
        else:
            err = self.accounts.check(nick, pw)
            if err == 1 and self.cfg.auto_register:
                self.accounts.register(nick, pw)
                err = 0
            if err:
                p.send(Writer(S_ERROR).short(err))
                return
        # the same nick is already online -> drop the old connection
        for o in self.online():
            if o.nick.lower() == nick.lower():
                o.send(Writer(S_ERROR).short(0))
                o.writer.close()
                self.disconnect(o)

        p.id = self.alloc_id()
        self.players[p.id] = p
        p.nick, p.sprite, p.sleeve, p.search = nick, sprite, sleeve, search
        p.room, p.status, p.logged_in = START_ROOM, ST_LOBBY, True
        log.info("login %s id=%d client=%d sprite=%d", nick, p.id, version, sprite)

        p.send(Writer(S_LOGIN_OK).short(p.id))
        # The client handles ONE message per frame (60/s). 1500 messages of type 116 at once
        # make a ~25 s queue that stalls players, chat and challenges.
        # So sleeves trickle in the background, in batches below the client's throughput.
        p.sleeve_task = asyncio.create_task(self.drip_sleeves(p))
        # After 100 the client does room_goto from the login screen to town. Players (101)
        # that arrive before that are created in the old room and vanish, and challenges (107)
        # from an "invisible" player are not shown. So the location list is sent
        # later: on a timer or on the client's first message from town.
        p.room_synced = False
        asyncio.get_running_loop().call_later(self.cfg.sync_delay, self.sync_room, p)
        # The client puts itself at a random spot in town and sends it (200) after ~15 frames.
        # The newcomer is shown to others only once it is known, otherwise their copy
        # appears at the default spot and "walks" to the real one.
        p.announced = False
        asyncio.get_running_loop().call_later(3.0, self.announce, p)
        if self.cfg.motd:
            p.send(Writer(S_LOG).string(self.cfg.motd))
        self.broadcast_all(Writer(S_LOG).string(f"{nick} joined. Online: {len(self.online())}"))

    def on_move(self, p, r):
        if r.left() < 4:
            return                      # old CreateGame without fields
        p.x, p.y = r.short(), r.short()
        if not p.announced:
            self.announce(p)            # first position after login
            return
        self.broadcast_room(p.room, Writer(S_PLAYER_MOVE).short(p.id).short(p.x).short(p.y), exclude=p)

    def on_room(self, p, r):
        room, x, y = r.short(), r.short(), r.short()
        was_announced, p.announced = p.announced, True
        if room != p.room or not was_announced:
            self.broadcast_room(p.room, Writer(S_PLAYER_DEL).short(p.id), exclude=p)
            p.room = room
            p.x, p.y = x, y
            for o in self.in_room(p.room, exclude=p):
                if o.room_synced:       # the others get it in their own sync
                    o.send(p.add_msg())
        else:
            p.x, p.y = x, y
            self.broadcast_room(p.room, Writer(S_PLAYER_MOVE).short(p.id).short(x).short(y), exclude=p)
        self.show_room_to(p)            # the client removes everyone on a location change

    def on_chat(self, p, r):
        text = r.string()[:300]
        if p.match:                     # table chat (ChatBox draws 104) -> opponent and spectators
            m = p.match
            for o in (p, m.other(p), *m.watchers):
                o.send(Writer(S_CHAT).string(text))
            return
        # lobby chat: ChatBosSer draws global.ServChat, which 108 fills
        log.info("chat %s", text)
        self.broadcast_all(Writer(S_LOG).string(text))

    def on_challenge(self, p, r):
        if r.left() < 4:
            return                      # old game list
        target, textver = r.short(), r.short()
        p.text_version = textver
        t = self.players.get(target)
        if not t or not t.logged_in or t is p or t.status != ST_LOBBY or p.status != ST_LOBBY:
            return
        t.challenges[p.id] = time.monotonic()
        t.send(Writer(S_CHALLENGE).short(p.id).short(textver))

    def on_accept(self, p, r):
        cid = r.short()
        c = self.players.get(cid)
        ts = p.challenges.pop(cid, None)
        if not c or not c.logged_in or ts is None or time.monotonic() - ts > 60:
            return
        if c.match or p.match or c.status != ST_LOBBY:
            return
        m = Match(c, p)
        c.match = p.match = m
        c.send(Writer(S_MATCH_START).short(p.sleeve).short(c.sleeve))
        p.send(Writer(S_MATCH_START).short(c.sleeve).short(p.sleeve))
        self.set_status(c, ST_FIGHT)
        self.set_status(p, ST_FIGHT)
        self.broadcast_all(Writer(S_LOG).string(f"{c.nick} vs {p.nick}"))
        log.info("match %s vs %s", c.nick, p.nick)

    def on_game(self, p, r, mtype):
        m = p.match
        if not m:
            return
        payload = r.d[1:]
        o = m.other(p)
        if not o.writer.is_closing():
            o.writer.write(struct.pack("<H", len(r.d)) + r.d)
        if mtype == C_GAME:
            n = m.num(p)
            m.history.append((n, payload))
            frame = Writer(S_WATCH_GAME).short(n)
            frame.b += payload
            for w in m.watchers:
                w.send(frame)

    def on_watch(self, p, r):
        pid, _textver = r.short(), r.short()
        t = self.players.get(pid)
        if not t or not t.match or p.match:
            return
        m = t.match
        m.watchers.add(p)
        p.watching = m
        a, b = m.players
        p.send(Writer(S_MATCH_START).short(b.sleeve).short(a.sleeve))
        for n, payload in m.history:
            w = Writer(S_WATCH_GAME).short(n)
            w.b += payload
            p.send(w)
        self.set_status(p, ST_WATCH)

    def leave_match(self, p):
        m = p.match
        p.match = None
        if not m:
            return
        o = m.other(p)
        if o.match is m:
            o.match = None
            o.send(Writer(S_OPP_LEFT))
        for w in list(m.watchers):
            w.send(Writer(S_OPP_LEFT))
            w.watching = None

    async def _repopulate(self, p):
        await asyncio.sleep(0.4)        # let the client switch rooms
        if p.logged_in:
            self.show_room_to(p)
            self.broadcast_room(p.room, p.add_msg(), exclude=p)

    def on_back(self, p, r):
        if p.match:
            self.leave_match(p)
        if p.watching:
            p.watching.watchers.discard(p)
            p.watching = None
        self.set_status(p, ST_LOBBY)
        # the client returns to the location and recreates everyone
        self.broadcast_room(p.room, Writer(S_PLAYER_DEL).short(p.id), exclude=p)
        asyncio.get_running_loop().create_task(self._repopulate(p))

    def on_sprite(self, p, r):
        p.sprite = r.short()
        self.broadcast_all(Writer(S_SPRITE).short(p.id).short(p.sprite), exclude=p)

    def on_sleeve(self, p, r):
        p.sleeve = r.short()

    def on_status(self, p, r):
        self.set_status(p, r.short())

    def on_search(self, p, r):
        p.search = r.string()[:100]
        self.broadcast_all(Writer(S_SEARCH).short(p.id).string(p.search), exclude=p)

    def on_result(self, p, r, win):
        self.accounts.add_result(p.nick, win)

    def on_ignore(self, p, r):
        pass

    HANDLERS = {
        C_GAME: lambda s, p, r: s.on_game(p, r, C_GAME),
        C_REVEAL: lambda s, p, r: s.on_game(p, r, C_REVEAL),
        C_MOVE: on_move,
        C_CHALLENGE: on_challenge,
        C_ACCEPT: on_accept,
        C_SLOT_LEGACY: on_ignore,
        C_USERLIST_LEGACY: on_ignore,
        C_BACK: on_back,
        C_CHAT: on_chat,
        C_ROOM: on_room,
        C_WATCH: on_watch,
        C_SPRITE: on_sprite,
        C_LOSE: lambda s, p, r: s.on_result(p, r, False),
        C_WIN: lambda s, p, r: s.on_result(p, r, True),
        C_HOUSE: on_ignore,
        C_SLEEVE: on_sleeve,
        C_REWARD: on_ignore,
        C_STATUS: on_status,
        C_SEARCH: on_search,
    }


def local_addresses():
    """This computer's IPv4 addresses with labels, as a hint for the host."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:  # the address internet traffic goes through (no packet is actually sent)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ips.add(s.getsockname()[0])
    except OSError:
        pass

    def label(ip):
        a, b = (int(x) for x in ip.split(".")[:2])
        if a == 26:
            return 0, "Radmin VPN - for friends in your Radmin network"
        if a == 25:
            return 1, "Hamachi - for friends in your Hamachi network"
        if a == 10 and b == 147:
            return 2, "ZeroTier - for friends in your ZeroTier network"
        if a == 192 and b == 168 and ip.split(".")[2] == "56":
            return 6, "VirtualBox - not needed"
        if a == 172 and 16 <= b <= 31:
            return 6, "virtual network (WSL/Docker) - probably not needed"
        if a == 192 and b == 168 or a == 10:
            return 3, "local network (same Wi-Fi/router)"
        if a == 100 and 64 <= b <= 127:
            return 4, "VPN/CGNAT (Tailscale etc.)"
        return 5, "other address"
    out = []
    for ip in ips:
        if ip.startswith(("127.", "169.254.")):
            continue
        out.append((*label(ip), ip))
    return [(ip, text) for _, text, ip in sorted(out)]


# --- WebSocket entry (for hosts that only let HTTP in: Render etc.)
# The game stream goes as binary messages unchanged; text messages are keepalives from the DLL.
WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


# ---------------------------------------------------------------- session layer
# One Session lives as long as the player's game connection; links (TCP or WebSocket
# connections from the DLL) come and go under it. Both sides count the bytes of the
# other side's game stream they have received and keep what they sent until the peer
# acknowledges it. A new link starts with  "CFAR" ver token[16] received[u64]:
# all-zero token = new session. The server answers F_WELCOME with its own counter,
# and each side resends whatever the other has not got. Frames: type u8, len u32 LE, data.
class SessionLink:
    def __init__(self, writer):
        self.w = writer
        self.last_rx = time.monotonic()
        self.closed = False

    def send(self, ftype, data=b""):
        if self.closed or self.w.is_closing():
            return
        for i in range(0, max(len(data), 1), CHUNK):
            part = data[i:i + CHUNK]
            self.w.write(struct.pack("<BI", ftype, len(part)) + part)

    def close(self):
        if not self.closed:
            self.closed = True
            self.w.close()


class SessionWriter:
    """What Server.handle writes to: buffered in the session, survives link drops."""

    def __init__(self, session, peer):
        self.session = session
        self.peer = peer

    def write(self, data):
        self.session.write(data)

    async def drain(self):
        link = self.session.link
        if link and not link.closed:
            try:
                await link.w.drain()
            except (ConnectionError, OSError):
                pass

    def is_closing(self):
        return self.session.closing

    def close(self):
        self.session.kill()

    def get_extra_info(self, name, default=None):
        return self.peer if name == "peername" else default


class Session:
    MAX_BUF = 8 << 20

    def __init__(self, srv, token, peer):
        self.srv = srv
        self.token = token
        self.game_reader = asyncio.StreamReader()
        self.writer = SessionWriter(self, peer)
        self.out = bytearray()         # sent to the client, not yet acknowledged
        self.out_base = 0              # stream offset of out[0]
        self.rcv = 0                   # bytes of the client's stream received
        self.acked = 0                 # rcv value last acknowledged to the client
        self.link = None
        self.player = None
        self.closing = False
        self.lost_at = None
        self.expire = None
        self.task = asyncio.ensure_future(self.run())

    async def run(self):
        try:
            await self.srv.handle(self.game_reader, self.writer)
        finally:
            self.closing = True
            if self.expire:
                self.expire.cancel()
            if self.link:
                self.link.send(F_CLOSE)
                self.link.close()
            self.srv.sessions.pop(self.token, None)

    # game side
    def write(self, data):
        if self.closing:
            return
        self.out += data
        if self.link:
            self.link.send(F_DATA, bytes(data))
        if len(self.out) > self.MAX_BUF:
            log.warning("session buffer overflow, closing %s", self.nick())
            self.kill()

    def kill(self):
        if not self.closing:
            self.closing = True
            self.game_reader.feed_eof()

    def nick(self):
        return self.player.nick if self.player else "?"

    # link side
    def can_resume(self, peer_rcv):
        return not self.closing and self.out_base <= peer_rcv <= self.out_base + len(self.out)

    def ack(self, off):
        if self.out_base < off <= self.out_base + len(self.out):
            del self.out[:off - self.out_base]
            self.out_base = off

    def on_data(self, data):
        self.rcv += len(data)
        self.game_reader.feed_data(data)

    def attach(self, link, peer_rcv):
        self.ack(peer_rcv)
        if self.expire:
            self.expire.cancel()
            self.expire = None
        old, self.link = self.link, link
        if old:
            old.close()
        link.send(F_WELCOME, self.token + struct.pack("<Q", self.rcv))
        self.acked = self.rcv
        if self.out:
            link.send(F_DATA, bytes(self.out))
        if self.lost_at is not None:
            log.info("resumed %s after %.1f s, resent %d bytes", self.nick(),
                     time.monotonic() - self.lost_at, len(self.out))
            self.lost_at = None
            self.tell_opponent(f"[server] {self.nick()} is back.")

    def detach(self, link):
        if self.link is not link:
            return
        self.link = None
        if self.closing:
            return
        self.lost_at = time.monotonic()
        grace = self.srv.cfg.grace
        log.info("link lost %s, holding the session for %d s", self.nick(), grace)
        self.expire = asyncio.get_running_loop().call_later(grace, self.kill)
        self.tell_opponent(f"[server] {self.nick()} lost connection, waiting up to {grace} s for them...")

    def tell_opponent(self, text):
        p = self.player
        if p and p.logged_in and p.match:
            m = p.match
            for o in (m.other(p), *m.watchers):
                o.send(Writer(S_CHAT).string(text))


async def session_ticker(link, sess):
    """Acks, pings and dead-link detection for one link."""
    n = 0
    while not link.closed:
        await asyncio.sleep(1)
        n += 1
        if sess.link is not link:
            break
        if sess.rcv != sess.acked:
            sess.acked = sess.rcv
            link.send(F_ACK, struct.pack("<Q", sess.rcv))
        if n % 5 == 0:
            link.send(F_PING)
        if time.monotonic() - link.last_rx > 20:
            log.info("link timeout %s", sess.nick())
            link.close()
            break


async def serve_session(srv, reader, writer):
    try:
        hdr = await asyncio.wait_for(reader.readexactly(1 + 16 + 8), timeout=15)
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, OSError):
        writer.close()
        return
    token, (peer_rcv,) = hdr[1:17], struct.unpack("<Q", hdr[17:25])
    link = SessionLink(writer)
    if token == bytes(16):
        token = secrets.token_bytes(16)
        sess = Session(srv, token, writer.get_extra_info("peername"))
        srv.sessions[token] = sess
    else:
        sess = srv.sessions.get(token)
        if not sess or not sess.can_resume(peer_rcv):
            log.info("resume refused (%s)", "unknown session" if not sess else "bad counter")
            link.send(F_CLOSE)
            link.close()
            return
    sess.attach(link, peer_rcv)
    ticker = asyncio.ensure_future(session_ticker(link, sess))
    try:
        while True:
            h = await reader.readexactly(5)
            ftype, n = h[0], struct.unpack("<I", h[1:])[0]
            if n > F_MAX:
                break
            data = await reader.readexactly(n) if n else b""
            link.last_rx = time.monotonic()
            if sess.link is not link:
                break                   # a newer link took over
            if ftype == F_DATA:
                sess.on_data(data)
            elif ftype == F_ACK and n == 8:
                sess.ack(struct.unpack("<Q", data)[0])
            elif ftype == F_PING:
                link.send(F_PONG)
            elif ftype == F_BYE:
                sess.kill()
                break
    except (asyncio.IncompleteReadError, ConnectionError, OSError):
        pass
    finally:
        ticker.cancel()
        sess.detach(link)
        link.close()


async def serve_conn(srv, reader, writer):
    """Entry point for both transports: a resumable session or a plain old client."""
    try:
        head = await asyncio.wait_for(reader.readexactly(4), timeout=srv.cfg.idle)
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, OSError):
        writer.close()
        return
    if head == SESSION_MAGIC:
        await serve_session(srv, reader, writer)
        return
    game = asyncio.StreamReader()
    game.feed_data(head)

    async def pump():
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                game.feed_data(data)
        except (ConnectionError, OSError):
            pass
        finally:
            game.feed_eof()

    t = asyncio.ensure_future(pump())
    try:
        await srv.handle(game, writer)
    finally:
        t.cancel()


class WsWriter:
    """Like asyncio.StreamWriter: write() sends a binary WebSocket frame."""

    def __init__(self, writer, peer):
        self.w = writer
        self.peer = peer
        self.closed = False

    def write(self, data):
        if self.closed or self.w.is_closing():
            return
        self.w.write(ws_frame(0x2, data))

    async def drain(self):
        await self.w.drain()

    def is_closing(self):
        return self.closed or self.w.is_closing()

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.w.write(ws_frame(0x8, b"\x03\xe8"))
            except Exception:
                pass
            self.w.close()

    def get_extra_info(self, name, default=None):
        return self.peer if name == "peername" else self.w.get_extra_info(name, default)


def ws_frame(op, data):
    n = len(data)
    if n < 126:
        hdr = struct.pack("!BB", 0x80 | op, n)
    elif n < 65536:
        hdr = struct.pack("!BBH", 0x80 | op, 126, n)
    else:
        hdr = struct.pack("!BBQ", 0x80 | op, 127, n)
    return hdr + data


async def ws_read_frame(reader):
    b1, b2 = await reader.readexactly(2)
    op, n = b1 & 0x0F, b2 & 0x7F
    if n == 126:
        (n,) = struct.unpack("!H", await reader.readexactly(2))
    elif n == 127:
        (n,) = struct.unpack("!Q", await reader.readexactly(8))
    if n > 1 << 20:
        raise ConnectionError("ws frame too big")
    mask = await reader.readexactly(4) if b2 & 0x80 else None
    data = await reader.readexactly(n) if n else b""
    if mask:
        data = bytes(c ^ mask[i & 3] for i, c in enumerate(data))
    return op, data


async def ws_handle(srv, reader, writer):
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=15)
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError):
        writer.close()
        return
    lines = head.decode("latin-1").split("\r\n")
    hdrs = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            hdrs[k.strip().lower()] = v.strip()
    key = hdrs.get("sec-websocket-key")
    if "websocket" not in hdrs.get("upgrade", "").lower() or not key:
        online = sum(1 for p in srv.players.values() if p.logged_in)
        body = ("CFA lobby server is awake. Players online: %d\n" % online).encode()
        method = lines[0].split(" ", 1)[0] if lines else "GET"
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n"
                     b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(body)
                     + (b"" if method == "HEAD" else body))
        try:
            await writer.drain()
        except ConnectionError:
            pass
        writer.close()
        return
    accept = base64.b64encode(hashlib.sha1(key.encode() + WS_GUID).digest())
    writer.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                 b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
    await writer.drain()
    fwd = hdrs.get("x-forwarded-for", "").split(",")[0].strip()
    peer = (fwd, 0) if fwd else writer.get_extra_info("peername")
    stream = asyncio.StreamReader()      # bytes of binary messages, in order
    ww = WsWriter(writer, peer)

    async def pump():
        try:
            while True:
                op, data = await ws_read_frame(reader)
                if op in (0x0, 0x2):
                    stream.feed_data(data)
                elif op == 0x9:
                    writer.write(ws_frame(0xA, data))
                elif op == 0x8:
                    break
                # 0x1 (text) = keepalive, 0xA = pong - ignored
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            stream.feed_eof()

    t = asyncio.ensure_future(pump())
    try:
        await serve_conn(srv, stream, ww)
    finally:
        t.cancel()


def print_banner(cfg):
    line = "=" * 64
    print(line)
    print(" Cardfight!! Area lobby server is running, port %d" % cfg.port)
    print(line)
    print(" Players type one of these into the game's IP box (Connect):")
    port = "" if cfg.port == 14800 else ":%d" % cfg.port
    for ip, text in local_addresses() + [("127.0.0.1", "only from this computer")]:
        print("   %-22s %s" % (ip + port, text))
    print(" Players need wsock32.dll from the player pack next to Vanguard.exe.")
    print(" Over the internet without a VPN: forward TCP %d on your router, share your public IP." % cfg.port)
    print(" Stop: Ctrl+C or close this window.")
    print(line, flush=True)


async def main():
    ap = argparse.ArgumentParser(description="Cardfight!! Area lobby server")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=14800)
    ap.add_argument("--accounts", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "accounts.json"))
    ap.add_argument("--sleeves", type=int, default=DEFAULT_SLEEVE_MAX,
                    help="unlock sleeves 0..N (minus known gaps)")
    ap.add_argument("--sleeve-dir", help="client Sprite/SleevesMini2 folder: unlock exactly the sleeves found there")
    ap.add_argument("--idle", type=int, default=1800, help="kick after this many idle seconds")
    ap.add_argument("--sync-delay", type=float, default=1.5, help="seconds after login before sending the location's players")
    ap.add_argument("--auto-register", action="store_true", help="register unknown nicknames on login")
    ap.add_argument("--motd", default="Welcome to the private CFA server!")
    ap.add_argument("--grace", type=int, default=150,
                    help="seconds to hold a player whose link dropped (resumable clients)")
    ap.add_argument("--ws-port", type=int, help="also accept WebSocket players on this port (Render etc.)")
    ap.add_argument("--no-tcp", action="store_true", help="do not open the plain TCP port")
    ap.add_argument("-v", "--verbose", action="store_true")
    cfg = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if cfg.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    srv = Server(cfg)
    servers = []
    if not cfg.no_tcp:
        servers.append(await asyncio.start_server(lambda r, w: serve_conn(srv, r, w), cfg.host, cfg.port))
        log.info("listening on %s:%d", cfg.host, cfg.port)
    if cfg.ws_port:
        servers.append(await asyncio.start_server(lambda r, w: ws_handle(srv, r, w), cfg.host, cfg.ws_port))
        log.info("websocket on %s:%d", cfg.host, cfg.ws_port)
    if not servers:
        raise SystemExit("nothing to listen on: drop --no-tcp or give --ws-port")
    if not cfg.no_tcp:
        print_banner(cfg)
    await asyncio.gather(*(s.serve_forever() for s in servers))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except OSError as e:
        print("Cannot open the port: %s\nThe server may already be running, or another program uses the port." % e)
        raise SystemExit(1)
