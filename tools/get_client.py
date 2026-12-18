#!/usr/bin/env python3
"""Download the official, unmodified CFA client (Vanguard.exe) from
cardfight.ru when the site does not open because of your ISP's or router's DNS.

By default it downloads the version this project is tested with (TESTED).
Our wsock32.dll and server work with the official exe as it is - nothing in
the exe is patched - but a newer CFA release could change something, so
--latest is opt-in.

  python get_client.py --install "C:\\path\\to\\game"   # tested version into the game
                                           # folder (old exe -> Vanguard_backup.exe)
  python get_client.py --latest            # newest version on the site
  python get_client.py --version 467       # a specific version

The name is resolved via DNS-over-HTTPS (Cloudflare 1.1.1.1); the file comes
from the same official address the built-in updater uses. Python 3.8+ only.
"""
import argparse
import json
import os
import shutil
import socket
import ssl
import sys
import urllib.request

HOST = "www.cardfight.ru"     # cardfight.ru answers 301 here
URL = "https://www.cardfight.ru/Areaup/Vanguard_v%d.exe"
TESTED = 467          # client 4.25.3: server + wsock32.dll verified with it
UA = {"User-Agent": "Wget/1.21.4"}   # like the built-in updater; the site blocks the Python UA


def doh_resolve(name):
    req = urllib.request.Request(
        "https://cloudflare-dns.com/dns-query?name=%s&type=A" % name,
        headers={"accept": "application/dns-json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.load(r)
    ips = [a["data"] for a in data.get("Answer", []) if a.get("type") == 1]
    if not ips:
        sys.exit("DNS-over-HTTPS returned no address for %s" % name)
    return ips[0]


def pin_dns(name, ip):
    """All connections to name go to ip (SNI and certificate still use the name)."""
    real = socket.getaddrinfo

    def patched(host, *a, **kw):
        return real(ip if host == name else host, *a, **kw)
    socket.getaddrinfo = patched


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None        # a missing version redirects to the home page


opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))


def exists(v):
    req = urllib.request.Request(URL % v, method="HEAD", headers=UA)
    try:
        with opener.open(req, timeout=20) as r:
            return r.status == 200 and "html" not in r.headers.get("content-type", "")
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--version", type=int, help="download this version (default: %d, tested)" % TESTED)
    ap.add_argument("--latest", action="store_true", help="download the newest version on the site (untested)")
    ap.add_argument("--out", default=".", help="where to save (default: current folder)")
    ap.add_argument("--install", metavar="GAME_DIR", help="replace Vanguard.exe in the game folder")
    a = ap.parse_args()

    ip = doh_resolve(HOST)
    print("%s -> %s (via 1.1.1.1)" % (HOST, ip))
    pin_dns(HOST, ip)

    v = a.version or TESTED
    if not exists(v):
        sys.exit("version %d not found on the server" % v)
    if a.latest:
        while exists(v + 1):
            v += 1
        if v != TESTED:
            print("note: version %d is newer than the tested %d" % (v, TESTED))
    print("downloading version %d ..." % v)
    dest = os.path.join(a.out, "Vanguard_v%d.exe" % v)
    with opener.open(urllib.request.Request(URL % v, headers=UA), timeout=60) as r, open(dest + ".part", "wb") as f:
        if r.status != 200:
            sys.exit("server answered %d" % r.status)
        shutil.copyfileobj(r, f)
    os.replace(dest + ".part", dest)
    print("done: %s (%d bytes)" % (dest, os.path.getsize(dest)))

    if a.install:
        exe = os.path.join(a.install, "Vanguard.exe")
        if os.path.exists(exe):
            shutil.move(exe, os.path.join(a.install, "Vanguard_backup.exe"))
        shutil.copy2(dest, exe)
        print("installed to %s (old one: Vanguard_backup.exe)" % exe)


if __name__ == "__main__":
    main()
