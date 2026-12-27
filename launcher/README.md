# CFA-Launcher.exe — client updates without a working cardfight.ru DNS

The stock `Autoupdater.exe` takes texts, card images and sleeves from
jsDelivr/GitHub, but `Vanguard.exe` only from `cardfight.ru`. Some routers and
ISPs do not resolve that name, so new clients never arrive.

## Players
Put `CFA-Launcher.exe` next to `Vanguard.exe` and start the game with it instead
of `Vanguard.exe`. No admin rights, no DNS changes, no Python. Needs Windows 10/11
(.NET Framework 4.x, already included). The exe is not signed, so Windows
SmartScreen may ask for confirmation the first time.

## What it does
1. Reads the newest client number from `uniquekid/cfa-texts` `Version.ini`
   (GitHub, then jsDelivr) - the same source the stock updater uses.
2. If the installed client is older, downloads `Vanguard_vN.exe` from
   `www.cardfight.ru`, then from our mirror if that fails. Names are resolved
   with DNS-over-HTTPS (Cloudflare, then Google), then the system DNS. The TLS
   certificate is always checked against the real host name.
3. Checks the size and that the file is a Windows program, then swaps it in.
   The old client stays as `Vanguard_backup.exe`.
4. Brings the matching `Autoupdater.exe` as well: the client checks its MD5 and
   would otherwise delete it and download a new one from `cardfight.ru`.
5. Starts `Vanguard.exe`, which runs the stock updater for texts and images.

If an update fails, the installed client is untouched and the player may start
it anyway. State: `cfa_launcher.ini`; log: `cfa_launcher.log`.

The launcher installs the newest client, like the stock updater, even if our
server and `wsock32.dll` have not been tested with it yet.

## Mirror
Release `client-mirror` of this repository, assets named as on the official site
(`Vanguard_v468.exe`, `Autoupdater_v3.exe`). It is used only when the official
site fails. The `Mirror client` GitHub Action checks for new files once a day
and uploads them; to do it right away:
```
gh workflow run mirror-client.yml
```
GitHub turns scheduled workflows off after 60 days without commits in a public
repository; enable it again on the Actions tab.

## Build and test
`build.bat` uses the C# compiler that ships with Windows.
```
CFA-Launcher.exe --no-launch --dir C:\copy\of\game    # exit code 0 = up to date
CFA-Launcher.exe --sources "https://host/{0};https://host2/{1}"
```
`{0}` is the path on the official site, `{1}` the bare file name.
