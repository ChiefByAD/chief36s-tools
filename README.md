# Chief36S Tools

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Platform: Windows | macOS | Linux](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)
![Version 1.3.1](https://img.shields.io/badge/version-1.3.1-purple)

One Python file with every tool you need for an R36S (and clones) games
card: box art without ScreenScraper, no duplicates, tidy names, backups,
reports, and ADB tools over a USB cable.

![Chief36S Tools](docs/screenshot.png)


## First run: choose your OS

The first time you start Chief36S Tools, a setup screen asks which
system runs on your R36S: **dArkOS** or **andr36oid**. You then only
see tools that work on your system:

- **dArkOS only:** Boot Logo Check, Theme Folder Check and Custom
  Files Check (loading image, wallpaper, screensaver).
- **andr36oid only:** all ADB cable tools, Check andr36oid Update,
  Send Wallpaper and the dashboard layout cards.
- **Both:** games list, covers, name fixes, duplicates, backups,
  reports and exports.

Your choice is saved in `~/.chief36s-tools.json` in your home folder
(never next to the script), together with your favorites, settings and
window size. Switch any time with the **YOUR OS** buttons in the
sidebar; tools re-filter instantly. **Reset Setup** in the sidebar
forgets the OS choice and shows the setup screen again (favorites and
settings are kept).

## Appearance, favorites, settings and shortcuts

- **Theme Dark / Light**, **accent Purple / Blue / Green**, **Grid /
  List view** and **Default / A-Z sort** for All Tools, in the row
  under the title. Everything applies instantly without restarting
  and is remembered. Both themes keep readable contrast; the Chief
  cloud keeps its identity.
- **Command palette:** press **Ctrl+K**, type to filter, arrow keys
  to choose, Enter to run, Esc to close. Only tools for your OS show.
- **Recently Used** in the sidebar keeps the last 8 tools you ran,
  most recent first. The header shows your OS, how many tools are
  visible, your favorites count and the current appearance. A small
  toast banner confirms when a tool finishes, ok or error.

## Favorites and settings

- Tap the **star** on any tool card to pin it. Pinned tools appear in
  the **Favorites** group at the top of the sidebar, with a friendly
  hint when you have none yet. Sidebar groups show how many tools
  they contain for your OS.
- **Settings** in the sidebar: *Confirm removals* asks before
  Remove Duplicates, Clean Junk Files, app removal, Restart R36S and
  the Card Speed Test; *Auto-save log* appends every log
  line to `~/Documents/chief36s-log.txt`.
- The log shows timestamps, errors in red and successes in green. The
  status line shows the last tool you ran, whether it succeeded, and
  when. Hovering a card shows a tooltip, and the window remembers its
  size and position.

| Shortcut | Action |
| --- | --- |
| Ctrl+K | Command palette: search and run a tool |
| Ctrl+F | Focus the search box |
| Ctrl+L | Clear the log |
| Ctrl+1 to Ctrl+9 | Switch sidebar group |
| Esc | Clear the search box |

Group and clear-log shortcuts do not fire while you are typing in a
text field (the search box itself still accepts them).

## Features

**Games**

- List All Games: every game per system, with sizes, cover status and a total
- Find a Game: search your card by game name
- Rename One Game and Move Game to Folder: game, cover, save and
  state renamed/moved together, with a preview first and never
  overwriting an existing file
- Card Info, Find Card, Largest Games, Recently Added, Games per System chart
- Install New Games from Downloads: unzip, sort into the right folders,
  fix names, fetch covers, update `gamelist.xml`
- Sort ROMs from Downloads (copy only, never overwrites; ambiguous
  extensions like `.iso` are skipped rather than guessed, because a
  PSP ISO and a PS1 ISO cannot be told apart by extension)

**Covers & Names**

- Covers for all systems or one folder, from the libretro thumbnail
  repositories (box art first, then title screens, then snaps).
  Existing covers are skipped, duplicate cover files are cleaned up,
  and rerunning never creates duplicates.
- Preview Name Fixes, then Fix Names for real (saves and covers are
  renamed along with the game)
- Find Duplicates (look only) and Remove Duplicates (only byte-identical
  files; the first copy always stays)
- Games Without Covers, Verify Gamelists, Wrong Folder Check

**Card**

- Back Up Card 2, Back Up Saves Only and Back Up Save States, into
  your Documents folder
- BIOS Check and Ports & Tools Check (look only)
- Orphan Saves Check: saves whose game file is gone (look only)
- Card Speed Test: write/read speed in MB/s; the temp file is always
  deleted afterwards, even on error
- Create Folders, Card Health Report (free space, size per system)
- Open Card Folder and Open Backups Folder in your file manager

**Extra Tools**

- Create Games Page (HTML) and Export Games CSV
- Doctor Report: Python, adb, card, config and Documents health in
  one copyable report
- Export Settings / Import Settings (validated JSON), and Clear
  Cover Cache (only this tool's own thumbnail cache; covers on the
  card stay)
- Clean Junk Files (`.DS_Store`, `Thumbs.db`; games are never touched)
- Create Music Folder, Open Downloads Folder
- andr36oid only: Check andr36oid Update, Send Wallpaper, Dashboard Layout

**dArkOS** (only shown when dArkOS is your chosen OS)

- Boot Logo Check: finds `logo.bmp` on card 1 (BOOT) and verifies it
  is a 640x480 BMP
- Theme Folder Check: lists the themes installed on card 2
- Custom Files Check: loading image, wallpaper and screensaver files
- All three are look-only and never overwrite anything

**R36S via Cable (ADB)** (only shown when andr36oid is your chosen OS)

- Choose Apps to Remove (essential and system apps are protected)
- Take Screenshot, Record Screen 15s, R36S Info, View Errors
- Install APK, Send File to R36S, Restart R36S

The interface has a sidebar with tool groups and counts, favorites,
settings, a search filter, a status indicator with progress and
last-run result, and a timestamped, color-coded log panel with Copy
Log and Clear Log. Destructive actions are marked in red, ask for
confirmation (unless you turn that off), and always keep the first copy.

## Requirements

- Python 3.10 or newer, with Tkinter (included in the standard
  python.org installers for Windows and macOS; on Linux install your
  distro's `python3-tk` package)
- No third-party packages: standard library only
- For the ADB tools: Android platform-tools (`adb`) on your PATH, or
  unzipped into your Downloads folder
- An internet connection for fetching box art and the update check

## How to run

New to Python? Follow the step-by-step guide:
[HOW_TO_START.md](HOW_TO_START.md)

Download `chief36s_tools.py`, then:

**Windows**

```powershell
py chief36s_tools.py
```

**macOS**

```bash
python3 chief36s_tools.py
```

**Linux**

```bash
python3 chief36s_tools.py
```

On Windows you can also right-click `chief36s_tools.py` and choose
**Open with > Python**. If double-clicking opens an editor instead,
use the `py` command above.

Insert your games card (card 2) into your computer and the tool finds it
automatically: it looks for drives containing `gba`, `gbc`, `nes`,
`snes`, `n64`, `nds`, `megadrive`, `psx` or `psp` folders. On Windows it
scans drive letters; on macOS `/Volumes`; on Linux `/media`, `/mnt` and
`/run/media`.

For ADB tools, connect the R36S with a USB data cable in the right
(OTG) port, enable **Connect to a computer** in the andr36oid USB
settings, turn on USB debugging, and allow the connection on the
console screen.

## Safety notes

- **This tool does not download ROMs.** It only organizes game files you
  already own. Only use ROMs of games you legally own.
- Games, saves and covers are never deleted by the reporting, checking
  and sorting tools. Sorting copies files and never overwrites.
- Remove Duplicates only deletes files whose content is byte-identical
  to another file in the same folder; the first copy always stays, and
  saves and covers are untouched.
- Clean Junk Files only removes known junk names (`.DS_Store`,
  `Thumbs.db`, `desktop.ini`, `._*` files).
- Name fixing can be previewed first, and skips any rename whose target
  already exists.
- Backups are written to timestamped folders in Documents, so rerunning
  a backup never overwrites an older one.
- Box art comes from the community libretro thumbnail repositories.
  Existing covers are skipped, so rerunning is safe and creates no
  duplicates.

## Supported systems

GBA, GBC, NES, SNES, N64, NDS, Mega Drive / Genesis, PlayStation (PSX)
and PSP, using the usual lowercase folder names on card 2.

## Tests

```bash
python3 -m unittest discover -s tests
```

## Contributing

Bug reports and small fixes are welcome, see
[CONTRIBUTING.md](CONTRIBUTING.md). If something misbehaves, run
**Doctor Report** in the app and paste the log into your issue.

## License

MIT, see [LICENSE](LICENSE). Made by Chief.
