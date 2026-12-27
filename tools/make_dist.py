#!/usr/bin/env python3
"""Builds the packs in dist/: CFA-player.zip (wsock32.dll + launcher + guide) and
CFA-server.zip (server + start_server.bat + guides).

Build wsock32.dll (redirector/README.md) and CFA-Launcher.exe (launcher/build.bat) first.
"""
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")


def pack(name, files):
    os.makedirs(DIST, exist_ok=True)
    out = os.path.join(DIST, name)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for src, arc in files:
            path = os.path.join(ROOT, src)
            if not os.path.exists(path):
                sys.exit("missing file: %s" % src)
            z.write(path, arc)
    print("%s  %d KB" % (out, os.path.getsize(out) // 1024))


pack("CFA-player.zip", [
    ("redirector/wsock32.dll", "wsock32.dll"),
    ("launcher/CFA-Launcher.exe", "CFA-Launcher.exe"),
    ("packaging/PLAYER.txt", "PLAYER.txt"),
    ("tools/get_client.py", "get_client.py"),
])
pack("CFA-server.zip", [
    ("server/cfa_server.py", "CFA-server/cfa_server.py"),
    ("server/start_server.bat", "CFA-server/start_server.bat"),
    ("packaging/HOST.txt", "CFA-server/HOST.txt"),
    ("packaging/PLAYER.txt", "CFA-server/PLAYER.txt"),
    ("redirector/wsock32.dll", "CFA-server/for players/wsock32.dll"),
    ("launcher/CFA-Launcher.exe", "CFA-server/for players/CFA-Launcher.exe"),
    ("tools/get_client.py", "CFA-server/for players/get_client.py"),
])
