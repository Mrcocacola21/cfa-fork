# wsock32.dll — pick any CFA lobby server without touching the exe

The client enables the lobby only for `78.107.248.143:14800`, and `Vanguard.exe`
checks the integrity of its data (any patch → the game quits silently, see
`tools/patch_client.py`). So the address is changed from outside: the game and
its 39dll load `wsock32.dll` from the game folder first. This DLL exports every
function of the system wsock32 (same ordinals) and redirects `connect()` to
`78.107.248.143:14800` towards the server the player chose.

## Players
Put `wsock32.dll` next to `Vanguard.exe`. In the game: Connect → in the
"Enter IP-address" box delete the old address and type the server (`ip`,
`ip:port` or a host name) → port `14800` (or the server's) → nickname,
character, Log in.

How it works: the DLL hot-patches `USER32!GetDlgItemTextW`, which
`gm82cfaext.dll` uses to read the input box. The game receives the "official"
`78.107.248.143` / `14800` (that turns the lobby on) and the typed address is
remembered; `connect()` to the official address goes there instead. The last
server is saved to `cfa_server.ini` and reused if the box is left at
`78.107.248.143`. Log: `cfa_redirect.log`. Delete the DLL to undo everything.

```ini
[server]
host=26.1.2.3         ; IP or host name
port=14800
```

## Build (32-bit mingw from MSYS2)
```
pacman -S mingw-w64-i686-gcc
python gen.py            # exports.txt -> stubs.S, wsock32.def, names.h
gcc -O2 -s -shared -Wall -o wsock32.dll redirect.c stubs.S wsock32.def \
    -lws2_32 -lwinhttp -static-libgcc -Wl,--enable-stdcall-fixup
```
`exports.txt` was taken from `C:\Windows\SysWOW64\wsock32.dll` (`objdump -p`).
The ready-made player pack: `python tools/make_dist.py` → `dist/CFA-player.zip`.
