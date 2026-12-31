# Changelog

## 1.3.2 - 2026-12-31

Bug fixes reported by itskenny0 (andr36oid). Thank you!

- Sort ROMs: .cue files are only copied as a set with every .bin
  they reference, multi-track included, and never split or taken
  out of a game's own folder. Ambiguous .chd/.pbp/.iso/.md files
  are skipped instead of guessed into psx/psp/megadrive, so
  Dreamcast/Saturn games and readme .md files stay safe.
- Remove Duplicates: only scans the card, so a copy in Download
  can never cause the EASYROMS copy to be deleted. The keeper is
  the copy with cover/save/state companions first, then the
  tidiest name; companions move to the keeper if free.
- Fix Names: multi-track cue sets are renamed as one unit and the
  .cue contents are updated for every track .bin, with rollback
  on failure.
- Install New Games: only renames files installed in that run,
  not the whole library.
- Renaming now also takes .state1, .state2, .state.auto and other
  state variants along, including saves/ and states/ subfolders.

## 1.3.1 - 2026-12-25

Bug-fix release after a full audit. No new tools.

- ADB tools no longer crash on multi-part log messages, and every
  adb call now has a timeout so a hung adb cannot freeze the app.
  Multiple connected devices, unauthorized and offline states get
  clear messages; protected apps can never be uninstalled.
- Remove Duplicates hashes in chunks (a 1.6 GB PSP ISO no longer
  loads into memory), never touches PS1 bin/cue pairs or empty files.
- Duplicate-cover cleanup never deletes a cover a game still uses.
- Sorting/installing skips ambiguous extensions (.iso, .bin without
  cue, .md) instead of guessing: PSP ISOs no longer land in psx.
  A .bin with a matching .cue sorts to psx. Copies are atomic, so an
  interrupted copy never leaves a half file that looks complete.
- Install New Games only scans zips it unpacked itself, checks zip
  paths and unpacked size, and creates destination folders.
- Fix Names and Rename One Game update the .cue reference after
  renaming a PS1 bin, rename states/covers along, handle case-only
  renames on Windows/macOS, and refuse reserved Windows names.
- Card detection never treats the filesystem root or your home
  folder as a card, handles uppercase system folders (GBA), and
  deduplicates mount points.
- Config writes are atomic; corrupt values, duplicate or oversized
  favorites/recent lists are sanitized; settings import caps list
  sizes and merges instead of wiping the other settings.
- Backups in the same minute no longer merge into each other.
- Wrong Folder Check no longer flags gamelist.xml or saves as
  duplicates; Find a Game with only symbols no longer matches all.
- Clear Cover Cache refuses to delete through a symlinked folder.
- UI: closing while a tool runs asks first; command palette cannot
  stack or open during setup; shortcuts do not fire while typing;
  saved window position is clamped to the visible screen; the log
  is capped so it cannot freeze the UI; sidebar scrolls on small
  windows; light theme keeps white text on accent buttons; Linux
  highlight borders and clipped sidebar labels fixed.
- Real screenshot in the README, regression tests in tests/.

## 1.3.0 - 2026-12-25

- Appearance: Dark / Light theme, Purple / Blue / Green accent,
  Grid / List view and Default / A-Z sort for All Tools. All apply
  instantly without restarting and persist in the config; both
  themes keep strong contrast and the Chief cloud identity.
- Command palette on Ctrl+K: type to filter, arrow keys + Enter to
  run, Esc to close; only tools for the current OS are listed.
- Recently Used sidebar group (last 8 tools, persisted), header
  stats line (OS, visible tools, favorites, appearance) and a
  toast banner when a tool finishes ok or error.
- New tools: Doctor Report (Python/adb/card/config/Documents),
  Orphan Saves Check (look only), Rename One Game and Move Game to
  Folder (cover/save/state follow, preview first, never overwrite),
  Export/Import Settings (validated JSON), Clear Cover Cache
  (only the tool's own cache, confirm first).

## 1.2.0 - 2026-12-25

- Favorites: star any tool card to pin it in the new Favorites group
  at the top of the sidebar (with an empty-state hint). Favorites,
  settings and window size persist in `~/.chief36s-tools.json`;
  Reset Setup now keeps them and only forgets the OS choice.
- Keyboard shortcuts: Ctrl+F focus search, Ctrl+L clear log,
  Ctrl+1 to Ctrl+8 switch sidebar group, Esc clears search. Shown in
  the sidebar footer and README.
- Settings in the sidebar: confirm before destructive actions
  (Remove Duplicates, Clean Junk Files, app removal, Restart R36S,
  Card Speed Test) and auto-save the log to
  `~/Documents/chief36s-log.txt`.
- Better feedback: tool counts per sidebar group, last-run tool with
  ok/error and time in the status line, log timestamps, errors in
  red and successes in green, card tooltips, window size/position
  remembered, larger minimum window size.
- New tools: Find a Game (search by name), Back Up Save States,
  BIOS Check, Ports & Tools Check (both look only), Card Speed Test
  (temp file always deleted, even on error), Open Downloads Folder.

## 1.1.0 - 2026-12-25

- First-run setup screen: choose dArkOS or andr36oid once; the choice
  is saved in `~/.chief36s-tools.json` in your home folder. A missing
  or corrupt config simply shows the setup screen again.
- Per-OS tool filtering: ADB cable tools, the andr36oid update check,
  Send Wallpaper and dashboard layout cards only appear for
  andr36oid; the new dArkOS group only appears for dArkOS. Everything
  else works on both. Search, group and OS filters combine, and
  hidden tools leave no empty gaps.
- New dArkOS-only tools (look only, never overwrite): Boot Logo Check
  (640x480 BMP verification), Theme Folder Check, and Custom Files
  Check (loading image, wallpaper, screensaver).
- Sidebar gains YOUR OS switch buttons (switch any time, saved
  instantly) and Reset Setup.

## 1.0.0 - 2026-12-25

First public release, ready for GitHub.

- Fully translated to English: interface, log messages, comments and
  docstrings.
- New sidebar interface with tool groups (All Tools, Games,
  Covers & Names, Card, Extra Tools, R36S via Cable (ADB)), the current
  group always highlighted, plus search filter, status and progress
  indicator, and a log panel with Copy Log and Clear Log.
- New tools: Largest Games, Recently Added, Games per System chart,
  Export Games CSV, Open Card Folder, Open Backups Folder, Card Health
  Report, and Verify Gamelists.
- Card detection now also scans `/Volumes` on macOS and `/media`,
  `/mnt` and `/run/media` on Linux, not just Windows drive letters.
- Mouse-wheel scrolling works on Windows, macOS and Linux.
- README with features, requirements, run instructions for Windows,
  macOS and Linux, and safety notes; MIT license.

## 0.9.0 - 2026-12-25

- Card-based interface with sections, search filter, progress indicator
  and log panel.
- Extra tools: Wrong Folder Check, Games Without Covers, Back Up Saves
  Only, Create Games Page (HTML), Clean Junk Files, Check andr36oid
  Update, Create Music Folder.
- List All Games button with per-system list, sizes, cover status and
  total; PS1 bin+cue counts as one game with combined size.

## 0.8.0 - 2026-12-25

- ADB tools: choose apps to remove with checkboxes, screenshot, screen
  recording, device info, install APK, send file, view errors, restart.
- Fixed a missing `threading` import that could break buttons.

## 0.7.0 - 2026-12-24

- Everything in one file with a UI: covers without ScreenScraper
  (libretro thumbnails, symlink following, no duplicates on rerun,
  `gamelist.xml` updates), name fixer with preview, ROM sorter,
  card backup, install new games from Downloads, card info,
  duplicate finder/remover, folder creation.
