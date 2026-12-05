# Catchy Player for the desktop (Windows)

The browser player in its own window, as a normal Windows program. There is nothing to unzip into folders, no Python and no
browser to pick. It finds the sounds by itself, opens on the Play screen, and talks to a MIDI keyboard without a permission dialog.

It is the quick route. The native engine (JUCE: a standalone app and a VST3 plug-in from one C++ project) is still the plan
(docs/ROADMAP.md, section 7). This app runs the same engine as the browser player, so the sound is the same and the latency of a
keyboard is a little higher and less steady than a native app's.

## For the person using it

1. Run `Catchy-Player-Setup-<version>.exe` (installs for you alone, no administrator password, puts Catchy Player on the desktop
   and in the Start menu), or double-click `Catchy-Player-Portable-<version>.exe` (nothing installed, starts slower).
   Windows may say "Windows protected your PC" because the file is not signed: choose More info, then Run anyway.
2. First time only: **Add sound zips…** (also File menu, Ctrl+O). Pick the zips you were sent, all at once. They are unpacked into
   `Documents\Catchy Player\Sounds`. After that the player opens by itself.
3. Plug in the MIDI keyboard before you start the app. The MIDI button on the top right says what it found.

File menu: *Open sounds folder*, *Choose a different sounds folder…* (a folder that holds `songs` and `instruments`, or the
unzipped `Catchy-Player` folder).

## How it works

`main.js` starts a small web server on `127.0.0.1` (a random port, answers only requests addressed to it) and opens `player/`
from it in an Electron window. It serves the app files from `player/` and the sounds from the sounds folder, builds
`/library.json` from the `song.json` and `instrument.json` files in that folder (`lib/pack.js`, the same fields as
`player/library.py`), and allows only the MIDI permission. The page is the same `player/index.html` and `player/app.js` as the browser
version; they use `window.catchyDesktop` (from `preload.js`) to skip the folder picking and to offer the zip button.

The samples are never in the app or in git. A build holds the app only; the sounds come from the zips that `player/package.py` makes.

## Building

```
cd desktop
npm ci
npm test                  # the sound-folder code (pack, zip import, path safety), plain Node
npm run dist              # on Windows: the installer and the portable file, in dist/
```

GitHub builds it on a Windows machine (first full run 2026-12-05, run 47557523524: tests, installer and portable file built, installer installed to `%LOCALAPPDATA%\Programs\catchy-player-desktop`, both started in `--selftest` mode on Windows and passed): `.github/workflows/build-desktop.yml` (Actions tab, "Build Windows app", Run workflow). The
installer and the portable file are under Artifacts on the run's page. The run also installs the installer and starts the app in
test mode (`--selftest`) before it keeps the files. A tag that starts with `desktop-v` also puts them on a GitHub release.

On Linux only the portable file can be built (`npm run dist:portable-on-linux`; the installer needs Wine to make its uninstaller, and
the exe's own icon is not set without it).

### Tests that need a display

`test/smoke.js` starts the real app and uses it (empty sounds folder, add zips, play, songs, mixer):

```
SMOKE_ZIPS=zip1,zip2,... [SMOKE_BUILT=<dist>/win-unpacked/resources] xvfb-run -a node test/smoke.js
```

## Known limits

- Not signed, so Windows warns on the first run.
- A real MIDI keyboard and real sound output have not been tried in it yet (the Windows build machine has neither); the page's MIDI code is the browser player's, tested
  with a simulated keyboard, and the permission it needs is allowed.
- No automatic updates. A new version is a new installer.
- Windows only for now. A Mac build would need a Mac builder and, to open without a warning, an Apple developer account.
