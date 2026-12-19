#!/usr/bin/env python3
"""Сквозной тест cfa_server.py: два фейковых клиента говорят по протоколу 39dll."""
import asyncio
import os
import struct
import subprocess
import sys
import tempfile
import time

PORT = 14899


def frame(mtype, *fields):
    b = bytearray([mtype])
    for kind, v in fields:
        if kind == "s":
            b += struct.pack("<h", v)
        elif kind == "b":
            b.append(v)
        elif kind == "str":
            raw = v.encode("cp1251")
            b += struct.pack("<h", len(raw)) + raw
    return struct.pack("<H", len(b)) + bytes(b)


WS = "--ws" in sys.argv
WS_PORT = 14898


class _WsOut:
    """Клиентская сторона WebSocket: маскированные бинарные кадры."""
    def __init__(self, w):
        self.w = w

    def write(self, data):
        mask = os.urandom(4)
        n = len(data)
        hdr = struct.pack("!BB", 0x82, 0x80 | n) if n < 126 else struct.pack("!BBH", 0x82, 0x80 | 126, n)
        self.w.write(hdr + mask + bytes(c ^ mask[i & 3] for i, c in enumerate(data)))

    def close(self):
        self.w.close()


async def ws_connect(host, port):
    r, w = await asyncio.open_connection(host, port)
    w.write(b"GET / HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n")
    head = await r.readuntil(b"\r\n\r\n")
    assert b" 101 " in head and b"s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in head, head
    game = asyncio.StreamReader()

    async def pump():
        try:
            while True:
                b1, b2 = await r.readexactly(2)
                n = b2 & 0x7F
                if n == 126:
                    (n,) = struct.unpack("!H", await r.readexactly(2))
                data = await r.readexactly(n)
                if b1 & 0x0F == 0x2:
                    game.feed_data(data)
                elif b1 & 0x0F == 0x8:
                    break
        except Exception:
            pass
        game.feed_eof()
    asyncio.get_running_loop().create_task(pump())
    out = _WsOut(w)
    out.write(b"")  # пустой бинарный кадр не должен ломать сервер
    w.write(bytes([0x81, 0x80 | 2]) + b"\0\0\0\0" + b"ka")  # текстовый keepalive
    return game, out


class Client:
    def __init__(self, name):
        self.name = name
        self.msgs = []

    async def connect(self):
        if WS:
            self.r, self.w = await ws_connect("127.0.0.1", WS_PORT)
        else:
            self.r, self.w = await asyncio.open_connection("127.0.0.1", PORT)
        asyncio.get_running_loop().create_task(self._pump())

    async def _pump(self):
        try:
            while True:
                (n,) = struct.unpack("<H", await self.r.readexactly(2))
                self.msgs.append(await self.r.readexactly(n))
        except Exception:
            pass

    def send(self, data):
        self.w.write(data)

    def login(self, nick, pw, mode, sprite=3, sleeve=7):
        self.send(frame(202, ("s", 467), ("b", 0), ("s", sprite), ("str", nick), ("str", pw),
                        ("s", mode), ("s", sleeve), ("str", "")))

    async def wait(self, mtype, pred=lambda m: True, timeout=3):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for i, m in enumerate(self.msgs):
                if m[0] == mtype and pred(m):
                    return self.msgs.pop(i)
            await asyncio.sleep(0.02)
        raise AssertionError(f"{self.name}: no message {mtype}; have {[m[0] for m in self.msgs][:30]}")


def short(m, i):
    return struct.unpack_from("<h", m, 1 + 2 * i)[0]


async def run():
    a, b = Client("A"), Client("B")
    await a.connect()
    a.login("Alice", "pw1", 2)
    ida = short(await a.wait(100), 0)
    print("A registered, id", ida)

    # неверный пароль
    b2 = Client("B2")
    await b2.connect()
    b2.login("Alice", "wrong", 1)
    assert short(await b2.wait(200), 0) == 2
    print("wrong password rejected")

    await b.connect()
    b.login("Bob", "pw2", 2, sprite=5, sleeve=9)
    idb = short(await b.wait(100), 0)
    print("B registered, id", idb)

    # клиент шлёт свою случайную точку спавна первым 200 -> только тогда его показывают
    a.send(frame(200, ("s", 300), ("s", 150)))
    b.send(frame(200, ("s", 512), ("s", 200)))
    await b.wait(101, lambda m: short(m, 0) == ida and short(m, 1) == 300 and short(m, 2) == 150)
    await a.wait(101, lambda m: short(m, 0) == idb and short(m, 1) == 512 and short(m, 2) == 200)
    await asyncio.sleep(2)              # таймер sync/announce не должен дублировать
    assert not [m for m in b.msgs if m[0] == 101 and short(m, 0) == ida], "B got A twice"
    assert not [m for m in a.msgs if m[0] == 101 and short(m, 0) == idb], "A got B twice"
    print("both see each other at real spawn points, once (101)")

    # движение
    a.send(frame(200, ("s", 500), ("s", 300)))
    m = await b.wait(103)
    assert (short(m, 0), short(m, 1), short(m, 2)) == (ida, 500, 300)
    print("movement relayed (103)")

    # чат
    a.send(frame(207, ("str", "Alice: привет")))
    await b.wait(108, lambda m: "привет" in m[3:].decode("cp1251"))
    await a.wait(108, lambda m: "привет" in m[3:].decode("cp1251"))
    print("lobby chat relayed to everyone (108)")

    # вызов и принятие
    a.send(frame(201, ("s", idb), ("s", 928)))
    m = await b.wait(107)
    assert short(m, 0) == ida
    b.send(frame(203, ("s", ida)))
    ma, mb = await a.wait(102), await b.wait(102)
    assert (short(ma, 0), short(ma, 1)) == (9, 7) and (short(mb, 0), short(mb, 1)) == (7, 9)
    print("match started (102), sleeves swapped correctly")

    # ход пересылается сопернику
    move = frame(1, ("s", 3), ("s", 10), ("s", 8), ("s", 0), ("s", 2), ("s", 0))
    a.send(move)
    m = await b.wait(1)
    assert m == move[2:]
    print("game move relayed (1)")

    # зритель
    c = Client("C")
    await c.connect()
    c.login("Carol", "pw3", 2)
    await c.wait(100)
    c.send(frame(209, ("s", ida), ("s", 928)))
    await c.wait(102)
    m = await c.wait(16)
    assert short(m, 0) == 1 and m[3:] == move[3:]
    print("spectator got history (16)")

    # выход из партии
    a.send(frame(206))
    await b.wait(15)
    await c.wait(15)
    print("opponent and spectator notified on leave (15)")

    # смена локации
    b.send(frame(206))
    await asyncio.sleep(0.6)
    a.msgs.clear()
    b.send(frame(208, ("s", 3), ("s", 1136), ("s", 464)))
    await a.wait(106, lambda m: short(m, 0) == idb)
    print("room change hides player (106)")

    # дисконнект
    c.w.close()
    await a.wait(108)
    print("ALL OK")


def main():
    acc = os.path.join(tempfile.mkdtemp(), "acc.json")
    here = os.path.dirname(os.path.abspath(__file__))
    srv = subprocess.Popen([sys.executable, os.path.join(here, "cfa_server.py"), "--port", str(PORT),
                            "--accounts", acc, "--sleeves", "5"]
                           + (["--ws-port", str(WS_PORT)] if WS else []))
    time.sleep(1.0)
    try:
        asyncio.run(run())
    finally:
        srv.terminate()


if __name__ == "__main__":
    main()
