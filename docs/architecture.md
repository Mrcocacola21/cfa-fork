# How client 4.25.3 is built and what to do with it

## Facts
- **Engine:** GameMaker 8.1 (2011), networking via `39dll` (TCP). ~29k lines of GML: 110 scripts, 263 objects, 34 rooms.
- **577 global variables**; the whole game lives in `global.*`.
- **God objects:** `ControlPanel/Step` — 2,827 lines, `Card1/Mouse_LeftRelease` — 1,005.
- **Cards are data only.** `Text/<clan>.txt` (186k lines, 6 MB) is GML the client runs with `execute_string`: name, text, grade, power, clan. Effects are human-readable text.
- **Almost no automation.** The only "card logic" is `scripts/LegacyHardCodedAttackPowerUp.gml`: ~470 lines like `if CardStat = 36 ATTACK_ATK_UP(V,No,SelfATK,10000)`, i.e. only an automatic +power on attack, hardcoded by card number.
- **The game is a manual table simulator** (like Untap/Lackey): players move cards themselves and the client sends the opponent "action N: card X from zone A to zone B" (`DataSend`, ~40 action codes). Nobody checks the rules, so cheating is trivial and desyncs happen.
- **Security:** `execute_string` on files downloaded from the internet means remote code execution if the texts repository is compromised. Passwords travel in plain text.
- **The lobby is tied to the IP** `78.107.248.143:14800` (object `NoHost`); the exe has an integrity check, so this is solved outside the exe (`redirector/`).

## Why full automation does not fit this client
Automation needs a rules engine that knows the game state (zones, phases, effect stack, player choices) and an effect script per card. In this client the state is spread over hundreds of globals and sprite objects, and the network syncs manual moves, not state. Rewriting that inside GM8.1 costs more than starting fresh.

## Plan
1. **Now:** our server + the `wsock32.dll` server picker — the game works online again in manual mode. Done.
2. **New engine (separately):** the author's own web client Web_VG — server-authoritative rules engine, one script per card, CFA card texts converted as a data source, automation format by format (starting with D-Standard), manual mode for cards without a script.
