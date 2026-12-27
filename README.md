# CFA fan fork — community lobby servers for Cardfight!! Area

The official Cardfight!! Area server (CFA Team) is hosted in Russia and cannot
be reached from some countries, Ukraine among them. This project lets **anyone
host their own lobby server**, and players join it from the normal, unmodified
client — with chibis, locations, chat, challenges and fights. A short internet
drop no longer kicks you: the game waits, reconnects and catches up on
everything the opponent did meanwhile. A small launcher also keeps the client
up to date where `cardfight.ru` does not open.

> The client and card texts are CFA Team's work; the cards and art belong to
> Bushiroad. The source tree has no game executable, cards or images: only our
> server, a small DLL to pick a server, a launcher and tools. The
> [client-mirror](../../releases/tag/client-mirror) release holds unmodified
> copies of the official `Vanguard.exe` and `Autoupdater.exe`, a fallback for
> when the official site cannot be reached.

Downloads: [Releases](../../releases) — `CFA-player.zip` for players,
`CFA-server.zip` for hosts.

## Quick start

### I want to play
1. Get the Cardfight!! Area 4.26 client (`Vanguard.exe`) from CFA Team's site.
   `cardfight.ru` does not open? See [Getting the client](#getting-the-client).
2. From **CFA-player.zip** put `wsock32.dll` and `CFA-Launcher.exe` next to
   `Vanguard.exe` (the DLL from v1.1 or newer is needed for Render servers, v1.2
   for surviving connection drops).
3. Start the game with `CFA-Launcher.exe`: it installs client updates, then opens
   the game. It is optional if the game updates fine without it. The exe is not
   signed, so Windows may warn the first time: *More info → Run anyway*.
4. Connect → in the IP box **delete** the old address and type the server
   address from the host → port `14800` → nickname, character, Log in.
   Addresses look like:
   ```
   cfa-server-xxxx.onrender.com   a server on Render
   26.10.20.30                 a host's Radmin VPN address
   192.168.1.50                   same home network
   1.2.3.4:15000                  a server on another port
   ```
   A new nickname is registered with the password you type.

The last server is remembered: leave `78.107.248.143` in the box next time and
the game goes to the same server. To undo everything, delete `wsock32.dll` and
`cfa_server.ini` from the game folder — the game goes back to the official
server. The launcher can be deleted too. Details: [packaging/PLAYER.txt](packaging/PLAYER.txt).

### I want to host a server
Two ways:

| | On your PC | On Render |
|---|---|---|
| Cost | free | free, no card |
| Online | while your PC runs the server | 24/7, sleeps after 15 min without players |
| Players need | the DLL + Radmin VPN / same network / your forwarded port | only the DLL |
| Accounts | `accounts.json` next to the server | Postgres (Neon free tier) |

#### On your PC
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

#### On Render (no PC, no VPN, no card)
Render's free plan only lets web traffic in, so the server also speaks
WebSocket and `wsock32.dll` tunnels the game connection through it.
1. Fork or push this repo to your GitHub, sign in to [Render](https://render.com)
   with GitHub → **New → Blueprint** → pick the repo. `render.yaml` creates a free
   web service `cfa-server` in Frankfurt.
2. Accounts: create a free [Neon](https://neon.tech) project (region Frankfurt),
   copy its connection string and paste it as `DATABASE_URL` in the Render
   service's **Environment** → *Save, rebuild and deploy*. The server creates its
   `accounts` table itself. Without it accounts are lost on every restart.
3. Players type the service address, e.g. `cfa-server-xxxx.onrender.com`, into the
   game's IP box.

The free service **sleeps after 15 minutes without players** and takes about a
minute to wake up. Players don't need to do anything: the DLL shows
*"Waking up the server…"* and retries for up to 3 minutes, then the game logs in
as usual. To wake it in advance, open the address in a browser ("CFA lobby
server is awake"). While someone is online the DLL sends a keepalive, so the
server does not fall asleep mid-game. Pushes to `main` redeploy automatically.

## Connection drops
In the original client a second without internet meant "Disconnected". Now the
game is connected to the DLL on your own PC, and the DLL keeps the link to the
server underneath, so the game never sees the drop:

- the DLL and the server number every byte they send and keep it until the other
  side confirms it;
- if nothing comes from the server for 12 s (or the link breaks), the DLL shows
  *"Connection lost. Reconnecting…"* and retries every 2 s for up to 2 minutes;
- the server keeps the player in the lobby and in the match for 150 s
  (`--grace`), stores everything sent to them, and tells the opponent
  *"[server] X lost connection…"* / *"X is back."*;
- on reconnect each side resends exactly what the other missed: the opponent's
  moves made during the drop arrive in order, nothing is lost or doubled;
- closing the game still ends the session at once, so the opponent is not left
  waiting.

Needs v1.2 of both the DLL and the server; older DLLs and servers keep working
with each other as before, just without reconnecting. Against an older server a
new DLL waits ~6 s at login to find out it has to use the plain connection.

## Getting the client
Use the **official, unmodified** `Vanguard.exe` from CFA Team — this project
does not patch the exe (it has an integrity check), the server picker is a
separate DLL. Tested with **4.26 (v468)**; both players in a fight should run the same version.

### Updates: CFA-Launcher
The game's own updater downloads new clients only from `cardfight.ru`, and many
routers and ISPs do not resolve that name. **`CFA-Launcher.exe`**, started
instead of `Vanguard.exe`, takes care of it:

- finds the site via DNS-over-HTTPS, so no DNS change, VPN or admin rights;
- if the site still fails, uses the
  [client-mirror](../../releases/tag/client-mirror) release, which a GitHub
  Action fills once a day;
- keeps the old client as `Vanguard_backup.exe`; a failed update leaves the
  installed one untouched;
- always installs the newest client, even one not yet tested with our server.

It updates an existing game folder, it does not install the game from scratch.
Details: [launcher/README.md](launcher/README.md).

### Only the tested version
To get only the tested version, there is a script (Python 3.8+):
```
python tools/get_client.py --install "C:\path\to\your\game"
```
Put the folder where your `Vanguard.exe` is. It downloads the tested version
from the official site and keeps your old exe as `Vanguard_backup.exe`
(`--latest` for the newest, untested version). Changing your DNS to
`1.1.1.1` / `8.8.8.8` works too. Card images and texts come from GitHub
(`uniquekid/cfa-texts` via jsDelivr), so they are not affected.

## How it works
- **Server** (`server/cfa_server.py`) — a reimplementation of the CFA lobby
  protocol (39dll, TCP): accounts, locations, chat, challenges, move relay,
  spectators. Python 3.8+ standard library only; `psycopg` only when
  `DATABASE_URL` is set. With `--ws-port` it also accepts the same stream over
  WebSocket and answers plain HTTP with a status line (for hosts like Render).
  Protocol: [server/README.md](server/README.md).
- **Accounts** — nickname (lowercased as the lookup key), salt and
  PBKDF2-SHA256 password hash (100k rounds), wins and losses. Passwords are
  never stored. In Postgres they are cached in memory and written by a
  background thread, so logins never wait for the database.
- **Server picker** (`redirector/`) — the client enables the lobby only for the
  official `78.107.248.143:14800`. A `wsock32.dll` next to the game reads what
  the player typed into the game's own IP box, lets the game see the "official"
  address (so the lobby turns on), and sends the connection to the typed
  server. All other network calls pass through to the system wsock32 unchanged.
  The game is connected to a local socket and the DLL relays its bytes to the
  server over TCP, or over a WebSocket (WinHTTP) for `*.onrender.com`,
  `wss://…`, `ws://…` or `http(s)://…` addresses, in resumable sessions (see
  [Connection drops](#connection-drops)).
  [redirector/README.md](redirector/README.md).

## Layout
| Path | Contents |
|---|---|
| `server/` | the server, `start_server.bat`, end-to-end protocol and reconnect tests |
| `redirector/` | `wsock32.dll` sources (C, 32-bit mingw) |
| `launcher/` | `CFA-Launcher.exe` sources (C#, built with the compiler in Windows) |
| `.github/workflows/` | `mirror-client.yml`: daily copy of new client files to the mirror |
| `render.yaml` | Render Blueprint (free web service, Frankfurt) |
| `packaging/` | guides that go into the packs |
| `tools/` | `make_dist.py` (build packs), `get_client.py` (client download bypassing DNS), `gm81_export.py` (export client code), `patch_client.py` (does not work because of the integrity check — kept as a note), `oci_grab_a1.py` (grab a free Oracle Cloud VM) |
| `docs/` | architecture notes and plan |

## For developers
```
python server/test_server.py        # protocol test (ALL OK)
python server/test_server.py --ws   # same over WebSocket

# wsock32.dll (MSYS2: pacman -S mingw-w64-i686-gcc)
cd redirector && python gen.py
gcc -O2 -s -shared -Wall -o wsock32.dll redirect.c stubs.S wsock32.def -lws2_32 -lwinhttp -static-libgcc -Wl,--enable-stdcall-fixup

# CFA-Launcher.exe (Windows, nothing to install)
launcher\build.bat

python tools/make_dist.py           # dist/CFA-player.zip, dist/CFA-server.zip
```
Run against Postgres locally: `pip install "psycopg[binary]"`, then
`DATABASE_URL=postgresql://… python server/cfa_server.py`.

To study the client protocol, export the client's code locally (it is CFA Team's
code, so it is not in this repository; `client/` is git-ignored):
`gm8decompiler.exe Vanguard.exe -o Vanguard.gm81`
([OpenGMK GM8Decompiler](https://github.com/OpenGMK/GM8Decompiler)), then
`python tools/gm81_export.py Vanguard.gm81 client`.

Binaries (`*.dll`, `*.exe`, `*.zip`) are not committed — packs are built with
`make_dist.py` and published as GitHub Releases.
