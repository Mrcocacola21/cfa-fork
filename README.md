# CFA fan fork — community lobby servers for Cardfight!! Area

The official Cardfight!! Area server (CFA Team) is hosted in Russia and cannot
be reached from some countries, Ukraine among them. This project lets **anyone
host their own lobby server**, and players join it from the normal client —
with chibis, locations, chat, challenges and fights.

> The client and card texts are CFA Team's work; the cards and art belong to
> Bushiroad. This repository contains no client, no cards and no images: only
> our server, a small DLL to pick a server, and tools. The client comes from
> the official site.

## Quick start

### I want to play
1. Get the Cardfight!! Area 4.25 client (`Vanguard.exe`) from CFA Team's site.
   `cardfight.ru` does not open? See [Getting the client](#getting-the-client).
2. From **CFA-player.zip** put `wsock32.dll` next to `Vanguard.exe`.
3. Connect → in the IP box **delete** the old address and type the server
   address from the host → port `14800` → nickname, character, Log in.

Details: [packaging/PLAYER.txt](packaging/PLAYER.txt).

### I want to host a server
1. Install [Python 3](https://www.python.org/downloads/) (tick *Add python.exe to PATH*).
2. Unpack **CFA-server.zip** and run `start_server.bat` (Linux/macOS:
   `python3 cfa_server.py --auto-register`).
3. The server prints which address to give your friends:
   ```
    Players type one of these into the game's IP box (Connect):
      26.10.20.30         Radmin VPN - for friends in your Radmin network
      192.168.1.221          local network (same Wi-Fi/router)
   ```
4. Friends connect through **Radmin VPN** (easiest), ZeroTier/Tailscale, the
   local network, a forwarded port 14800 on your router, or a VPS.

Details: [packaging/HOST.txt](packaging/HOST.txt).

### Free 24/7 server on Render (no PC, no VPN, no card)
Render's free plan only lets web traffic in, so the server also speaks
WebSocket and `wsock32.dll` tunnels the game connection through it.
1. Fork or push this repo to your GitHub, sign in to [Render](https://render.com)
   with GitHub → **New → Blueprint** → pick the repo. `render.yaml` creates a free
   web service `cfa-server` in Frankfurt.
2. Players type the service address, e.g. `cfa-server-xxxx.onrender.com`, into the
   game's IP box. Nobody needs Radmin.

The free service **sleeps after 15 minutes without players** and takes about a
minute to wake up. Nothing to do about it on the player side: the DLL shows
*"Waking up the server…"* and keeps retrying for up to 3 minutes, then the
game logs in as usual. To wake it in advance, open the address in a browser.
A restart wipes the disk, so keep accounts in a free Postgres: create a
[Neon](https://neon.tech) project (region Frankfurt), copy its connection string
and set it as `DATABASE_URL` in the Render service's **Environment**. The server
creates its `accounts` table itself. Without `DATABASE_URL` accounts live in
`accounts.json` (fine on your own PC, lost on Render restarts).

## Getting the client
Use the **official, unmodified** `Vanguard.exe` from CFA Team — this project
does not patch the exe, the server picker is a separate DLL. Tested with
**4.25.3 (v467)**.

If `cardfight.ru` does not open for you (often it is just your DNS), get it
with our script, which resolves the site via DNS-over-HTTPS:
```
python tools/get_client.py --install "C:\path\to\your\game"
```
Put the folder where your `Vanguard.exe` is. It downloads the tested version from the official site and keeps your old exe
as `Vanguard_backup.exe` (`--latest` for the newest, untested version).
Changing your DNS to `1.1.1.1` / `8.8.8.8` works too.

## How it works
- **Server** (`server/cfa_server.py`) — a reimplementation of the CFA lobby
  protocol (39dll, TCP): accounts, locations, chat, challenges, move relay,
  spectators. Python 3.8+ standard library only. With `--ws-port` it also
  accepts the same stream over WebSocket (for hosts like Render). Protocol: [server/README.md](server/README.md).
- **Server picker** (`redirector/`) — the client enables the lobby only for the
  official `78.107.248.143:14800`, and `Vanguard.exe` has an integrity check
  (patching the exe makes the game quit silently). So a `wsock32.dll` goes next
  to the game: the game sees the "official" address and enables the lobby,
  while the connection goes to the server the player typed into the IP box.
  All other network calls pass through to the system wsock32 unchanged.
  For `wss://…`, `ws://…` or `*.onrender.com` addresses the DLL opens a
  WebSocket (WinHTTP) and relays the game's bytes through a local socket.
  [redirector/README.md](redirector/README.md).

## Layout
| Folder | Contents |
|---|---|
| `server/` | the server, `start_server.bat`, end-to-end protocol test |
| `redirector/` | `wsock32.dll` sources (C, 32-bit mingw) |
| `packaging/` | guides that go into the packs |
| `tools/` | `make_dist.py` (build packs), `get_client.py` (client download bypassing DNS), `gm81_export.py` (export client code), `patch_client.py` (does not work because of the integrity check — kept as a note), `oci_grab_a1.py` (grab a free Oracle Cloud VM) |
| `client/` | client 4.25.3 code exported from `Vanguard.exe`, for protocol research |
| `docs/` | architecture notes and plan |

## For developers
```
python server/test_server.py        # protocol test (ALL OK)
python server/test_server.py --ws   # same over WebSocket

# wsock32.dll (MSYS2: pacman -S mingw-w64-i686-gcc)
cd redirector && python gen.py
gcc -O2 -s -shared -Wall -o wsock32.dll redirect.c stubs.S wsock32.def -lws2_32 -lwinhttp -static-libgcc -Wl,--enable-stdcall-fixup

python tools/make_dist.py           # dist/CFA-player.zip, dist/CFA-server.zip
```
Update `client/` from a new exe: `gm8decompiler.exe Vanguard.exe -o Vanguard.gm81`
([OpenGMK GM8Decompiler](https://github.com/OpenGMK/GM8Decompiler)), then
`python tools/gm81_export.py Vanguard.gm81 client` and `git diff client/`.

Binaries (`*.dll`, `*.exe`, `*.zip`) are not committed — packs are built with
`make_dist.py` and published as GitHub Releases.
