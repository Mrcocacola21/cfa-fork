# CFA lobby server

A community lobby server for Cardfight!! Area 4.25.x: login and registration, locations with chibis, chat, challenges, move relay, spectating other games.

## Running
Windows: double-click `start_server.bat`. Otherwise:
```
python cfa_server.py --auto-register
```
On start the server prints this computer's addresses (Radmin / local network) to give to players.
Options: `--port 14800`, `--auto-register` (register unknown nicknames on login), `--motd "text"`, `--sleeves 1163`, `--sleeve-dir <Sprite/SleevesMini2>`, `-v` (verbose log).
Accounts are stored in `accounts.json` next to the script (passwords: PBKDF2).
With the `DATABASE_URL` environment variable (Postgres, e.g. Neon) they are kept in
an `accounts` table instead (`pip install "psycopg[binary]"`); an existing
`accounts.json` is imported once into an empty table.

Test: `python test_server.py` — starts a server on port 14899 and runs two bots through every scenario.

## The server address is hardcoded in the client
The lobby turns on only for `78.107.248.143` port `14800`. Players therefore put `wsock32.dll` from `redirector/` next to the game: it keeps that address for the game and sends the connection to the server typed in the IP box.

## Protocol (39dll)
Frame: `uint16 LE length` + body; body: `byte type` + `int16 LE` fields + strings (`int16 length` + cp1251 bytes).

| C→S | | S→C | |
|---|---|---|---|
| 202 | login: ver, b filedec, sprite, nick, pass, mode (1 login / 2 register), sleeve, search | 100 | myId |
| 200 | x, y | 101 | id, x, y, status, sprite, nick, search |
| 208 | room, x, y | 103 / 106 | player moved / removed |
| 207 | chat (string) | 108 / 104 | lobby chat / table chat |
| 201 | challenge: targetId, textVer | 107 | fromId, textVer |
| 203 | accept: challengerId | 102 | sleeveOp, sleeveMe → table |
| 1, 2 | game move (relayed) | 1, 2, 16, 15 | move / move for spectator / opponent left |
| 209 | watch: playerId, textVer | 109 | id, status (0 lobby, 1 fight, 2 watching, 3 decks, 4 solo) |
| 206 | back to lobby | 115 / 117 | sprite / "looking for a game" |
| 210, 214, 216, 217 | sprite, sleeve, status, search | 116 | unlock sleeve |
| 211/212 | loss / win | 200 | login error (1 nick, 2 password, 3 online) / kick |
