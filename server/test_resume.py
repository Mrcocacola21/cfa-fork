#!/usr/bin/env python3
"""Test of resumable sessions: a client loses its link mid-match and comes back.

The fake client below does what wsock32.dll 1.2+ does: "CFAR" handshake, byte
counters, resend of unacknowledged data. Run:  python test_resume.py [--ws]
"""
import asyncio
import os
import struct
import subprocess
import sys
import tempfile

from test_server import frame, ws_connect

PORT = 14897
WS = "--ws" in sys.argv
WS_PORT = 14896

F_WELCOME, F_CLOSE, F_DATA, F_ACK, F_PING, F_PONG, F_BYE = 2, 3, 4, 5, 6, 7, 8


class SessClient:
    def __init__(self, name):
        self.name = name
        self.token = bytes(16)
        self.out = bytearray()          # sent, not acknowledged by the server
        self.out_base = 0
        self.rcv = 0                    # server stream bytes received
        self.stream = bytearray()       # server stream as the game would see it
        self.msgs = []                  # parsed game messages (type, body)
        self.closed_by_server = False
        self.link = None

    async def connect(self):
        if WS:
            r, w = await ws_connect("127.0.0.1", WS_PORT)
        else:
            r, w = await asyncio.open_connection("127.0.0.1", PORT)
        w.write(b"CFAR" + bytes([1]) + self.token + struct.pack("<Q", self.rcv))
        t, data = await self._frame(r)
        if t == F_CLOSE:
            w.close()
            return False
        assert t == F_WELCOME, t
        self.token = data[:16]
        (srv_rcv,) = struct.unpack("<Q", data[16:24])
        self._ack(srv_rcv)
        self.r, self.w = r, w
        if self.out:                    # what the server missed
            self._send(F_DATA, bytes(self.out))
        self.link = asyncio.ensure_future(self._read_loop())
        return True

    def drop(self):
        """Pull the cable: the link dies without any goodbye."""
        self.link.cancel()
        self.w.close()

    def _ack(self, off):
        if self.out_base < off <= self.out_base + len(self.out):
            del self.out[:off - self.out_base]
            self.out_base = off

    def _send(self, t, data=b""):
        self.w.write(struct.pack("<BI", t, len(data)) + data)

    async def _frame(self, r):
        h = await r.readexactly(5)
        t, n = h[0], struct.unpack("<I", h[1:])[0]
        return t, (await r.readexactly(n) if n else b"")

    async def _read_loop(self):
        try:
            while True:
                t, data = await self._frame(self.r)
                if t == F_DATA:
                    self.rcv += len(data)
                    self.stream += data
                    self._parse()
                    self._send(F_ACK, struct.pack("<Q", self.rcv))
                elif t == F_ACK:
                    self._ack(struct.unpack("<Q", data)[0])
                elif t == F_PING:
                    self._send(F_PONG)
                elif t == F_CLOSE:
                    self.closed_by_server = True
                    return
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass

    def _parse(self):
        while len(self.stream) >= 2:
            (n,) = struct.unpack("<H", self.stream[:2])
            if len(self.stream) < 2 + n:
                return
            body = bytes(self.stream[2:2 + n])
            del self.stream[:2 + n]
            if body:
                self.msgs.append((body[0], body[1:]))

    def game_send(self, data, online=True):
        """The game sends: kept until acked, goes out now if the link is up."""
        self.out += data
        if online:
            self._send(F_DATA, data)

    async def wait_for(self, mtype, pred=lambda b: True, timeout=5):
        for _ in range(int(timeout / 0.05)):
            for i, (t, b) in enumerate(self.msgs):
                if t == mtype and pred(b):
                    return self.msgs.pop(i)
            await asyncio.sleep(0.05)
        raise AssertionError(f"{self.name}: no message {mtype}; have {[t for t, _ in self.msgs]}")

    def login(self, nick):
        self.game_send(frame(202, ("s", 467), ("b", 0), ("s", 3), ("str", nick), ("str", "pw"),
                             ("s", 1), ("s", 0), ("str", "")))


def game_move(text):
    """A C_GAME message; the server relays it to the opponent as is."""
    return frame(1, ("str", text))


def moves_of(c):
    return [b[2:].decode() for t, b in c.msgs if t == 1]


async def login_and_match(a, b):
    assert await a.connect() and await b.connect()
    a.login("alice")
    b.login("bob")
    _, body = await a.wait_for(100)
    a_id = struct.unpack("<h", body[:2])[0]
    _, body = await b.wait_for(100)
    b_id = struct.unpack("<h", body[:2])[0]
    await asyncio.sleep(0.5)
    a.game_send(frame(201, ("s", b_id), ("s", 1)))
    await b.wait_for(107)
    b.game_send(frame(203, ("s", a_id)))
    await a.wait_for(102)
    await b.wait_for(102)


async def test_resume_mid_match():
    a, b = SessClient("alice"), SessClient("bob")
    await login_and_match(a, b)
    a.game_send(game_move("m1"))
    await asyncio.sleep(0.3)
    assert moves_of(b) == ["m1"], moves_of(b)

    b.drop()                                        # bob's internet is gone
    await asyncio.sleep(0.3)
    a.game_send(game_move("m2"))                    # alice plays on
    a.game_send(game_move("m3"))
    b.game_send(game_move("b-offline"), online=False)   # bob's game sent something meanwhile
    _, body = await a.wait_for(104, lambda x: b"lost connection" in x)
    await asyncio.sleep(1.5)

    assert await b.connect(), "resume refused"      # internet is back
    await asyncio.sleep(0.5)
    assert moves_of(b) == ["m1", "m2", "m3"], moves_of(b)   # nothing lost, nothing doubled
    await a.wait_for(104, lambda x: b"is back" in x)
    await asyncio.sleep(0.3)
    assert moves_of(a) == ["b-offline"], moves_of(a)

    b.game_send(game_move("b2"))                    # and the match goes on
    await asyncio.sleep(0.3)
    assert moves_of(a) == ["b-offline", "b2"], moves_of(a)
    print("resume mid-match: OK")
    return a, b


async def test_bye_and_unknown_token(a, b):
    b._send(F_BYE)                                  # bob closed the game for real
    await a.wait_for(15)                            # alice: opponent left, at once
    await asyncio.sleep(0.3)
    stale = SessClient("stale")
    stale.token, stale.rcv = b.token, b.rcv
    assert not await stale.connect(), "a finished session must not resume"
    a._send(F_BYE)
    print("bye + finished session refused: OK")


async def test_grace_expiry():
    a, b = SessClient("alice"), SessClient("bob")
    await login_and_match(a, b)
    b.drop()
    await a.wait_for(104, lambda x: b"lost connection" in x)
    await a.wait_for(15, timeout=6)                 # --grace 2: then the opponent has left
    assert not await b.connect(), "expired session must not resume"
    a._send(F_BYE)
    print("grace expiry: OK")


async def test_old_client_still_works():
    r, w = await asyncio.open_connection("127.0.0.1", PORT)
    w.write(frame(202, ("s", 467), ("b", 0), ("s", 3), ("str", "oldie"), ("str", "pw"),
                  ("s", 1), ("s", 0), ("str", "")))
    h = await asyncio.wait_for(r.readexactly(3), 5)
    assert h[2] == 100, h
    w.close()
    print("plain old client: OK")


async def main():
    with tempfile.TemporaryDirectory() as d:
        args = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "cfa_server.py"),
                "--port", str(PORT), "--accounts", os.path.join(d, "acc.json"),
                "--auto-register", "--grace", "2", "--sync-delay", "0.2"]
        if WS:
            args += ["--ws-port", str(WS_PORT)]
        env = dict(os.environ)
        env.pop("DATABASE_URL", None)
        srv = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        try:
            await asyncio.sleep(1.5)
            a, b = await test_resume_mid_match()
            await test_bye_and_unknown_token(a, b)
            await test_grace_expiry()
            await test_old_client_still_works()
            print("ALL OK")
        finally:
            srv.terminate()


if __name__ == "__main__":
    asyncio.run(main())
