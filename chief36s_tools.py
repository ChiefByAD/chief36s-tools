"""Chief36S Tools - all R36S tools in one file, with a UI.
Box art without ScreenScraper, no duplicates, R36S tools only.
Pure Python (standard library only), nothing to install.

This tool never downloads ROMs. It organizes game files you already
own, fetches box art, and talks to the console over ADB.
"""
import difflib
import unicodedata
import json
import os
import re
import string
import sys
import threading
import time
import xml.etree.ElementTree as ET
import urllib.parse
import urllib.request

SYSTEMS = {
    "gba": ("Nintendo - Game Boy Advance", {".gba"}),
    "gbc": ("Nintendo - Game Boy Color", {".gbc", ".gb"}),
    "nes": ("Nintendo - Nintendo Entertainment System", {".nes"}),
    "snes": ("Nintendo - Super Nintendo Entertainment System", {".sfc", ".smc"}),
    "n64": ("Nintendo - Nintendo 64", {".z64", ".n64", ".v64"}),
    "nds": ("Nintendo - Nintendo DS", {".nds"}),
    "megadrive": ("Sega - Mega Drive - Genesis", {".md", ".gen", ".smd", ".bin"}),
    "psx": ("Sony - PlayStation", {".chd", ".pbp", ".bin", ".iso", ".cue"}),
    "psp": ("Sony - PlayStation Portable", {".iso", ".cso"}),
}
CACHE = os.path.join(os.path.expanduser("~"), ".chief-boxarts-cache")
VERSION = "1.3.2"
OS_OPTIONS = ("darkos", "andr36oid")
OS_LABELS = {"darkos": "dArkOS", "andr36oid": "andr36oid"}


def config_path():
    """Config lives in the home folder, never next to the script:
    GitHub users may run the tool from a read-only place."""
    return os.path.join(os.path.expanduser("~"), ".chief36s-tools.json")


DEFAULT_SETTINGS = {"confirm_destructive": True, "log_autosave": False}
THEME_OPTIONS = ("dark", "light")
ACCENT_OPTIONS = ("purple", "blue", "green")
VIEW_OPTIONS = ("grid", "list")
SORT_OPTIONS = ("default", "az")
DEFAULT_APPEARANCE = {"theme": "dark", "accent": "purple",
                      "view": "grid", "sort": "default"}


def _read_config_raw():
    try:
        with open(config_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_config_raw(data):
    """Write config atomically (temp file + replace) so a crash or
    power loss mid-write can never corrupt the saved settings."""
    try:
        data = dict(data)
        data["version"] = VERSION
        path = config_path()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def load_config():
    """Return the saved config dict, or None when there is no usable
    OS choice yet (missing, corrupt, or an unknown OS value).
    None means: show the first-run setup screen. The dict always has
    os, favorites (list of tool titles), settings, window, appearance
    (theme/accent/view/sort) and recent (last tools run) keys."""
    data = _read_config_raw()
    if data.get("os") not in OS_OPTIONS:
        return None
    settings = dict(DEFAULT_SETTINGS)
    if isinstance(data.get("settings"), dict):
        for key in DEFAULT_SETTINGS:
            if isinstance(data["settings"].get(key), bool):
                settings[key] = data["settings"][key]
    favorites = data.get("favorites")
    if not isinstance(favorites, list):
        favorites = []
    favorites = list(dict.fromkeys(
        f[:100] for f in favorites
        if isinstance(f, str) and f.strip()))[:200]
    window = data.get("window") if isinstance(data.get("window"), str) else ""
    appearance = dict(DEFAULT_APPEARANCE)
    if isinstance(data.get("appearance"), dict):
        valid = {"theme": THEME_OPTIONS, "accent": ACCENT_OPTIONS,
                 "view": VIEW_OPTIONS, "sort": SORT_OPTIONS}
        for key, options in valid.items():
            if data["appearance"].get(key) in options:
                appearance[key] = data["appearance"][key]
    recent = data.get("recent")
    if not isinstance(recent, list):
        recent = []
    recent = list(dict.fromkeys(
        r[:100] for r in recent
        if isinstance(r, str) and r.strip()))[:8]
    return {"os": data["os"], "favorites": favorites,
            "settings": settings, "window": window,
            "appearance": appearance, "recent": recent}


def update_config(**changes):
    """Merge changes into the config file, keeping everything else
    (favorites, settings, window size) intact."""
    data = _read_config_raw()
    data.update(changes)
    return _write_config_raw(data)


def save_config(os_name):
    """Save the chosen OS, keeping favorites/settings/window."""
    if os_name not in OS_OPTIONS:
        return False
    return update_config(os=os_name)


def clear_config():
    """Forget the saved OS so the setup screen shows again.
    Favorites, settings and window size are kept."""
    data = _read_config_raw()
    data.pop("os", None)
    if data:
        _write_config_raw(data)
    else:
        try:
            os.remove(config_path())
        except Exception:
            pass


def clean(name):
    # Pokémon -> Pokemon, so accented names still match cover lists
    name = unicodedata.normalize("NFKD", str(name))
    name = "".join(c for c in name if not unicodedata.combining(c))
    name = re.sub(r"\(.*?\)|\[.*?\]", " ", name)
    name = name.replace("&", " and ")
    name = re.sub(r"[^a-z0-9]+", " ", name.lower())
    roman = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6"}
    words = [roman.get(w, w) for w in name.split()
             if w not in ("the", "a", "an", "version", "edition")]
    # strip leading ROM numbers, e.g. 1986 - Pokemon Emerald or 0033 - Tony Hawk
    while words and words[0].isdigit() and len(words[0]) >= 3:
        words.pop(0)
    return " ".join(words)


def _mount_roots():
    """Candidate drive roots: Windows letters, macOS /Volumes,
    Linux /media, /mnt and /run/media. Never the filesystem root or
    the home folder: a stray "gba" folder there must not make the
    whole disk look like a games card to destructive tools."""
    if sys.platform == "win32":
        return [d + ":\\" for d in string.ascii_uppercase
                if os.path.isdir(d + ":\\")]
    drives = []
    for base in ("/Volumes", "/media", "/mnt", "/run/media"):
        try:
            names = sorted(os.listdir(base))
        except Exception:
            continue
        for name in names:
            sub = os.path.join(base, name)
            drives.append(sub)
            try:
                for inner in sorted(os.listdir(sub)):
                    drives.append(os.path.join(sub, inner))
            except Exception:
                continue
    home = os.path.realpath(os.path.expanduser("~"))
    seen, unique = set(), []
    for drive in drives:
        real = os.path.realpath(drive)
        if real in seen or real == home or real == os.path.sep:
            continue
        seen.add(real)
        unique.append(drive)
    return unique


def folder_path(root, folder):
    """Path of a system folder on a card, matching the real case on
    disk (a card formatted on Windows may hold "GBA", not "gba")."""
    exact = os.path.join(root, folder)
    if os.path.isdir(exact):
        return exact
    try:
        for entry in os.listdir(root):
            if entry.lower() == folder:
                return os.path.join(root, entry)
    except Exception:
        pass
    return exact


def find_card():
    """Find drives that contain game folders. Returns [(root, folders)]
    with canonical lowercase folder names; use folder_path() to get
    the real on-disk path."""
    found = []
    for drive in _mount_roots():
        try:
            entries = {e.lower() for e in os.listdir(drive)
                       if os.path.isdir(os.path.join(drive, e))}
        except Exception:
            continue
        hits = [f for f in SYSTEMS if f in entries]
        if hits:
            found.append((drive, hits))
    return found


def fetch(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


TYPES = ("Named_Boxarts", "Named_Titles", "Named_Snaps")


def get_index(system_name):
    """Fetch cover names for box art, title screens and snaps.
    One GitHub tree listing, then cached for 30 days. A stale cache
    is refreshed, but kept as fallback when the network fails.
    Returns clean name -> (type, filename); box art wins."""
    os.makedirs(CACHE, exist_ok=True)
    cache_file = os.path.join(CACHE, system_name + ".all.txt")
    entries = None
    cache_fresh = False
    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 100:
        with open(cache_file, encoding="utf-8", errors="ignore") as f:
            entries = [line.split("\t", 1) for line in f.read().splitlines()
                       if "\t" in line]
        entries = [e for e in entries if e[0] in TYPES and e[1]]
        if not entries:
            entries = None
        else:
            try:
                cache_fresh = (time.time() - os.path.getmtime(cache_file)
                               < 30 * 24 * 3600)
            except Exception:
                cache_fresh = False
            print("  cover list from cache:" if cache_fresh
                  else "  cover list cache is old, refreshing:",
                  system_name)
    if entries is None or not cache_fresh:
        stale_entries = entries
        repo = system_name.replace(" ", "_")
        api = f"https://api.github.com/repos/libretro-thumbnails/{repo}/git/trees/master?recursive=1"
        print("  fetching cover list:", system_name)
        try:
            data = json.loads(fetch(api, timeout=120).decode("utf-8", "ignore"))
        except Exception:
            if not stale_entries:
                raise
            print("  refresh failed, using the cached cover list")
            data = None
            entries = stale_entries
        if data is not None:
            entries = []
            for item in data.get("tree", []):
                parts = str(item.get("path", "")).split("/")
                if len(parts) == 2 and parts[0] in TYPES and parts[1].lower().endswith(".png"):
                    entries.append([parts[0], parts[1]])
            if entries:
                tmp = cache_file + ".part"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write("\n".join(t + "\t" + n for t, n in entries))
                os.replace(tmp, cache_file)
            elif stale_entries:
                entries = stale_entries
    covers = {}
    for wanted in TYPES:
        for typ, base in entries or []:
            if typ == wanted:
                covers.setdefault(clean(os.path.splitext(base)[0]), (typ, base))
    if not covers:
        raise RuntimeError("no cover list found for " + system_name)
    print(f"  {len(covers)} covers known (box art, title or snap)")
    return covers


def download_cover(system_name, cover, out_path, depth=0):
    """Download one cover. Regional duplicates are git symlinks:
    the raw file is then just the target name as text, which we follow."""
    typ, filename = cover
    urls = [
        "https://thumbnails.libretro.com/" + urllib.parse.quote(system_name)
        + "/" + typ + "/" + urllib.parse.quote(filename),
        "https://media.githubusercontent.com/media/libretro-thumbnails/"
        + system_name.replace(" ", "_") + "/master/" + typ + "/"
        + urllib.parse.quote(filename),
        "https://raw.githubusercontent.com/libretro-thumbnails/"
        + system_name.replace(" ", "_") + "/master/" + typ + "/"
        + urllib.parse.quote(filename),
    ]
    last_err = None
    for url in urls:
        for attempt in range(2):
            try:
                data = fetch(url, timeout=60)
                if data.startswith(b"\x89PNG"):
                    # write to a temp file first: a half-written cover
                    # would look "already downloaded" forever
                    tmp = out_path + ".part"
                    with open(tmp, "wb") as f:
                        f.write(data)
                    os.replace(tmp, out_path)
                    return True
                # symlink: text holding the target file, e.g.
                # ../Named_Boxarts/Pokemon - Crystal Version (USA).png
                text = data.decode("utf-8", "ignore").strip()
                if depth < 3 and text.lower().endswith(".png") and len(text) < 300:
                    target = text.replace("\\", "/").split("/")[-1]
                    if target and target != filename:
                        print("  cover is a symlink to", target, "- fetching that")
                        if download_cover(system_name, (typ, target),
                                          out_path, depth + 1):
                            return True
                        raise RuntimeError("symlink target download failed")
                raise RuntimeError("did not get a real PNG back")
            except Exception as e:
                last_err = e
                time.sleep(1)
    print("  download failed for", filename, "-", last_err)
    return False


def match_cover(stem, covers):
    key = clean(stem)
    if key in covers:
        return covers[key]
    # same words in another order, or game name is part of the cover name
    key_words = frozenset(key.split())
    subset = []
    for cover_key, filename in covers.items():
        cover_words = frozenset(cover_key.split())
        if cover_words == key_words:
            return filename
        if key_words and key_words <= cover_words \
                and len(cover_words) - len(key_words) <= 2:
            subset.append((len(cover_words), filename))
    if subset:
        return min(subset)[1]
    # near-identical name, but digits must match (no Mario Kart 64 -> 8)
    key_nums = {w for w in key.split() if w.isdigit()}
    best, best_score = None, 0.0
    for cover_key, cover in covers.items():
        if {w for w in cover_key.split() if w.isdigit()} != key_nums:
            continue
        score = difflib.SequenceMatcher(None, key, cover_key).ratio()
        # prefer USA/Europe covers when scores tie
        if "(USA" in cover[1] or "(Europe" in cover[1]:
            score += 0.01
        if score > best_score:
            best, best_score = cover, score
    return best if best_score >= 0.78 else None



def write_gamelist(path, games):
    """Create/update gamelist.xml with a cover path per game.
    Extra metadata (name, description, ...) on existing entries is
    preserved; entries for games no longer present are dropped."""
    list_file = os.path.join(path, "gamelist.xml")
    entries = {}
    if os.path.exists(list_file):
        try:
            root_old = ET.parse(list_file).getroot()
            for game_el in root_old.findall("game"):
                p = game_el.findtext("path")
                if p:
                    entries[os.path.basename(p)] = game_el
        except Exception:
            entries = {}
            # never silently destroy a corrupt gamelist: keep a copy
            try:
                _copy_atomic(list_file, _unique_dest(list_file + ".corrupt.bak"))
            except Exception:
                pass
    root = ET.Element("gameList")
    for game in games:
        stem = os.path.splitext(game)[0]
        cover = None
        for ext in (".png", ".jpg", ".jpeg"):
            if os.path.exists(os.path.join(path, "images", stem + ext)):
                cover = "./images/" + stem + ext
                break
        old = entries.get(game)
        game_el = old if old is not None else ET.SubElement(root, "game")
        if old is not None:
            root.append(game_el)
        def set_tag(tag, value):
            el = game_el.find(tag)
            if el is None:
                el = ET.SubElement(game_el, tag)
            el.text = value
        set_tag("path", "./" + game)
        if game_el.findtext("name") is None:
            set_tag("name", stem)
        if cover:
            set_tag("image", cover)
        else:
            stale = game_el.find("image")
            if stale is not None:
                game_el.remove(stale)
    tmp = list_file + ".part"
    ET.ElementTree(root).write(tmp, encoding="utf-8", xml_declaration=True)
    os.replace(tmp, list_file)
    print("  gamelist.xml updated")

def process_folder(root, folder):
    system_name, exts = SYSTEMS[folder]
    path = folder_path(root, folder)
    games = sorted(
        f for f in os.listdir(path)
        if os.path.splitext(f)[1].lower() in exts
        and os.path.isfile(os.path.join(path, f))
        and not f.lower().endswith(".cue")  # cue belongs to its bin, no cover of its own
    )
    if not games:
        return [], []
    print(f"\n{folder}: {len(games)} games")
    covers = get_index(system_name)
    images = os.path.join(path, "images")
    os.makedirs(images, exist_ok=True)
    done, missed = [], []
    seen = {}
    for game in games:
        stem = os.path.splitext(game)[0]
        # duplicate game with the same name: fetch its cover once,
        # report the rest instead of creating duplicate covers
        key = clean(stem)
        if key in seen:
            done.append(game + f" (duplicate of {seen[key]}, skipped)")
            continue
        seen[key] = game
        out = os.path.join(images, stem + ".png")
        # cover already exists as png or jpg: do not download again
        existing = [out, os.path.join(images, stem + ".jpg"),
                    os.path.join(images, stem + ".jpeg")]
        if any(os.path.exists(p) and os.path.getsize(p) > 0 for p in existing):
            done.append(game + " (already had a cover)")
            continue
        filename = match_cover(stem, covers)
        if filename is None:
            missed.append(game)
            continue
        if download_cover(system_name, filename, out):
            done.append(game)
        else:
            missed.append(game + " (download failed)")
    for g in done:
        print("  +", g)
    for g in missed:
        print("  - no cover:", g)
    # remove duplicate cover files with identical content;
    # the first one always stays
    game_stems = {os.path.splitext(g)[0] for g in games}
    hashes = {}
    for name in sorted(os.listdir(images)):
        path_file = os.path.join(images, name)
        if not os.path.isfile(path_file) or name.startswith("."):
            continue
        if os.path.splitext(name)[1].lower() not in (".png", ".jpg", ".jpeg"):
            continue  # never delete non-cover files from images/
        try:
            digest = _hash_file(path_file)
        except Exception:
            continue
        if digest in hashes and os.path.splitext(name)[0] not in game_stems:
            # only remove identical covers no game points at; two games
            # may legitimately share the same cover image
            os.remove(path_file)
            print("  duplicate cover removed:", name, "(same as", hashes[digest] + ")")
        else:
            hashes.setdefault(digest, name)
    # update gamelist.xml: some launchers (Yasaburo/ES) only read
    # the cover location from here, not from the images folder itself
    write_gamelist(path, games)
    return done, missed




# ---------- extra tools ----------
EXT_TO_FOLDER = {}
for _folder, (_sys, _exts) in SYSTEMS.items():
    for _e in _exts:
        EXT_TO_FOLDER.setdefault(_e, _folder)
EXT_TO_FOLDER[".sfc"] = "snes"; EXT_TO_FOLDER[".smc"] = "snes"

def pretty_name(stem):
    """Tidy ROM name: numbers/tags removed, Pokemon Emerald style."""
    name = re.sub(r"\(.*?\)|\[.*?\]", " ", stem)
    name = re.sub(r"^\s*\d{3,}\s*-\s*", "", name)
    name = name.replace("_", " ").replace(".", " ")
    name = re.sub(r"\s+", " ", name).strip(" -")
    words = []
    for word in name.split(" "):
        if word.isupper() and len(word) <= 5:
            words.append(word)  # FIFA, NES, GTA, II stay as they are
        else:
            words.append(word.title())
    return re.sub(r"'S\b", "'s", " ".join(words))

def _rename_case_safe(old, new):
    """Rename, including case-only renames ("pokemon.gba" ->
    "Pokemon.gba") which Windows/macOS treat as the same file:
    go through a temp name so the rename really happens."""
    if os.path.normcase(old) == os.path.normcase(new) and old != new:
        tmp = new + ".chief36s-tmp"
        os.rename(old, tmp)
        os.rename(tmp, new)
    else:
        os.rename(old, new)


def _unique_dest(base):
    """base, or base-2, base-3... when it already exists, so a rerun
    in the same minute never merges into an older backup."""
    dest, n = base, 2
    while os.path.exists(dest):
        dest = f"{base}-{n}"
        n += 1
    return dest


def _copy_atomic(src, dest):
    """Copy via a temp name + replace: an interrupted copy (disk full,
    card pulled) never leaves a half file that looks complete."""
    tmp = dest + ".part"
    try:
        import shutil
        shutil.copy2(src, tmp)
        os.replace(tmp, dest)
    except Exception:
        try:
            os.remove(tmp)
        except Exception:
            pass
        raise


def _hash_file(path):
    """MD5 of a file in chunks: a 1.6 GB PSP ISO must not be loaded
    into memory whole."""
    import hashlib
    digest = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _update_cue_reference(cue_path, old_bin, new_bin):
    """A .cue file names its .bin inside; after renaming the pair the
    reference must follow or the PS1 game stops loading."""
    try:
        with open(cue_path, encoding="utf-8", errors="ignore") as f:
            text = f.read()
    except Exception:
        return False
    new_text = re.sub(re.escape(old_bin), new_bin.replace("\\", "\\\\"),
                      text, flags=re.I)
    if new_text == text:
        return False
    tmp = cue_path + ".chief36s-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(new_text)
    os.replace(tmp, cue_path)
    return True


# Extensions that belong to more than one system: sorting them by
# extension alone puts PSP ISOs in psx and PS1 bins in megadrive.
AMBIGUOUS_EXTS = {".bin", ".iso", ".md", ".chd", ".pbp", ".cue"}
# .chd/.pbp/.iso can be PS1, PSP, Dreamcast, Saturn... extension alone
# cannot tell, so they are never guessed into psx/psp.
# .md can be a readme. .cue is only sorted together with its .bin set.


def _cue_references(cue_path):
    """Bin file names a .cue points at (FILE "..." lines), in order."""
    refs = []
    try:
        with open(cue_path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                m = re.match(r'\s*FILE\s+"([^"]+)"', line, re.I)
                if m and m.group(1) not in refs:
                    refs.append(m.group(1))
    except Exception:
        pass
    return refs


def _sort_target(name, siblings):
    """System folder for a Downloads file, or None to skip it.
    Ambiguous extensions are skipped rather than guessed. A .cue/.bin
    set is handled as one unit by sort_roms, never file by file."""
    stem, ext = os.path.splitext(name)
    ext = ext.lower()
    if ext in AMBIGUOUS_EXTS:
        return None
    return EXT_TO_FOLDER.get(ext)



def _iter_games(root, folders):
    """Yield (folder, path, name, stem) once per game. PS1 bin+cue
    count as one game (the cue); a bin without cue still counts.
    Hidden files are ignored everywhere, consistently."""
    for folder in folders:
        path = folder_path(root, folder)
        try:
            names = sorted(os.listdir(path), key=str.lower)
        except Exception:
            continue
        cue_stems = {os.path.splitext(n)[0].lower() for n in names
                     if n.lower().endswith(".cue")}
        for name in names:
            stem, ext = os.path.splitext(name)
            if name.startswith(".") or ext.lower() not in SYSTEMS[folder][1]:
                continue
            if folder == "psx" and ext.lower() == ".bin" \
                    and stem.lower() in cue_stems:
                continue
            if os.path.isfile(os.path.join(path, name)):
                yield folder, path, name, stem


def _game_size(path, name):
    """Size of a game file; a PS1 cue includes its bin."""
    try:
        size = os.path.getsize(os.path.join(path, name))
    except Exception:
        return 0
    stem, ext = os.path.splitext(name)
    if ext.lower() == ".cue":
        try:
            for other in os.listdir(path):
                if other.lower() == (stem + ".bin").lower():
                    size += os.path.getsize(os.path.join(path, other))
                    break
        except Exception:
            pass
    return size


def _has_cover(path, stem):
    return any(os.path.isfile(os.path.join(path, "images", stem + e))
               for e in (".png", ".jpg", ".jpeg"))


def _write_manifest(dest, kind, files):
    """Small JSON manifest inside a backup so Verify Backup can
    compare without guessing what the backup should contain."""
    try:
        entries = []
        for full in files:
            try:
                entries.append({"path": os.path.relpath(full, dest),
                                "size": os.path.getsize(full)})
            except Exception:
                pass
        with open(os.path.join(dest, "chief36s-manifest.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"kind": kind, "files": entries}, f, indent=2)
    except Exception:
        pass


def fix_names(apply=False, log=print, only_paths=None):
    """Tidy game names. With only_paths, rename ONLY those files
    (Install New Games uses this so the whole library is never
    renamed). PS1 cue sets are renamed as one unit: cue + every
    referenced bin, and the cue contents are updated."""
    cards = find_card()
    if not cards:
        log("No card found."); return []
    root, folders = cards[0]
    only = None
    if only_paths is not None:
        only = {os.path.normcase(os.path.abspath(x)) for x in only_paths}
    changed, renamed = 0, []
    handled = set()
    for folder in folders:
        path = folder_path(root, folder)
        try:
            entries = sorted(os.listdir(path))
        except Exception:
            continue
        # First: PS1 cue sets (multi-track bins belong to the cue)
        for game in entries:
            if not game.lower().endswith(".cue"):
                continue
            cue_path = os.path.join(path, game)
            refs = [os.path.basename(r) for r in _cue_references(cue_path)]
            for ref in refs:
                handled.add(os.path.normcase(os.path.join(path, ref)))
            if only is not None and os.path.normcase(
                    os.path.abspath(cue_path)) not in only:
                continue
            stem = os.path.splitext(game)[0]
            new_stem = pretty_name(stem)
            if new_stem == stem or not new_stem:
                continue
            plan = [(cue_path, os.path.join(path, new_stem + ".cue"))]
            for ref in refs:
                ref_stem, ref_ext = os.path.splitext(ref)
                suffix = ref_stem[len(stem):] if ref_stem.lower().startswith(
                    stem.lower()) else " " + ref_stem
                plan.append((os.path.join(path, ref),
                             os.path.join(path, new_stem + suffix + ref_ext.lower())))
            for old, _k in _companions(cue_path):
                if os.path.normcase(old) in {os.path.normcase(o) for o, _ in plan}:
                    continue
                old_name = os.path.basename(old)
                save_stem = _save_stem(old_name)
                suffix = old_name[len(save_stem):] if save_stem else \
                    os.path.splitext(old_name)[1]
                plan.append((old, os.path.join(os.path.dirname(old),
                                               new_stem + suffix)))
            if any(not os.path.isfile(o) for o, _ in plan[:1 + len(refs)]):
                log(f"{folder}: {game} has a missing bin, skipped")
                continue
            if any(os.path.exists(n) and not os.path.samefile(o, n)
                   for o, n in plan if os.path.exists(o)):
                log(f"{folder}: {game} -> {new_stem}.cue already exists, skipped")
                continue
            log(f"{folder}: {game} -> {new_stem}.cue (+{len(plan)-1} files)"
                + ("" if apply else "  (preview)"))
            if apply:
                done = []
                try:
                    for old, new in plan:
                        if os.path.isfile(old):
                            _rename_case_safe(old, new); done.append((old, new))
                    new_cue = plan[0][1]
                    for (old, new) in plan[1:1 + len(refs)]:
                        _update_cue_reference(new_cue, os.path.basename(old),
                                              os.path.basename(new))
                except Exception as e:
                    log(f"{game}: rename failed ({e}), rolling back")
                    for old, new in reversed(done):
                        try: _rename_case_safe(new, old)
                        except Exception: pass
                    continue
                changed += 1; renamed.append(plan[0][1])
        # Then: normal single-file games
        for game in entries:
            full = os.path.join(path, game)
            if os.path.normcase(full) in handled:
                continue
            if only is not None and os.path.normcase(
                    os.path.abspath(full)) not in only:
                continue
            stem, ext = os.path.splitext(game)
            if ext.lower() not in SYSTEMS[folder][1] or \
                    ext.lower() in (".cue", ".bin"):
                continue
            if not os.path.isfile(full):
                continue
            new_stem = pretty_name(stem)
            if new_stem == stem or not new_stem:
                continue
            new_name = new_stem + ext.lower()
            target = os.path.join(path, new_name)
            if os.path.exists(target) and not os.path.samefile(full, target):
                log(f"{folder}: {game} -> {new_name} already exists, skipped")
                continue
            log(f"{folder}: {game} -> {new_name}" + ("" if apply else "  (preview)"))
            if apply:
                companions = _companions(full)
                _rename_case_safe(full, target)
                for old, _kind in companions:
                    old_name = os.path.basename(old)
                    save_stem = _save_stem(old_name)
                    suffix = old_name[len(save_stem):] if save_stem else \
                        os.path.splitext(old_name)[1]
                    new = os.path.join(os.path.dirname(old), new_stem + suffix)
                    if not os.path.exists(new):
                        _rename_case_safe(old, new)
                changed += 1; renamed.append(target)
    if apply:
        log(f"Names fixed: {changed}. Run Covers: All afterwards to refresh the gamelist.")
    else:
        log("This was a preview, nothing changed. Press Fix Names to apply.")
    return renamed


def _copy_cue_set(src_dir, cue_name, dest_dir, log):
    """Copy a .cue plus every .bin it references, or nothing.
    Returns True when copied. Never splits the set, never overwrites."""
    refs = _cue_references(os.path.join(src_dir, cue_name))
    if not refs:
        log(f"{cue_name}: cue lists no bin file, skipped")
        return False
    names = [cue_name] + [os.path.basename(r) for r in refs]
    for name in names:
        if not os.path.isfile(os.path.join(src_dir, name)):
            log(f"{cue_name}: {name} is missing next to the cue, "
                "whole set skipped")
            return False
        if os.path.exists(os.path.join(dest_dir, name)):
            log(f"{name} already in psx, whole cue set skipped")
            return False
    os.makedirs(dest_dir, exist_ok=True)
    copied = []
    try:
        for name in names:
            _copy_atomic(os.path.join(src_dir, name),
                         os.path.join(dest_dir, name))
            copied.append(name)
    except Exception as e:
        for name in copied:  # roll back: no half a game on the card
            try:
                os.remove(os.path.join(dest_dir, name))
            except Exception:
                pass
        log(f"{cue_name}: copy failed ({e}), set rolled back")
        return False
    log(f"{cue_name} + {len(names) - 1} bin file(s) -> psx")
    return True


def sort_roms(log=print, source=None):
    """Copy ROMs from Downloads to the right folder on card 2.
    Copy only: deletes nothing, overwrites nothing. Ambiguous
    extensions (.iso, .chd, .pbp, .md, .bin without cue) are skipped,
    not guessed. A .cue is copied only together with all its .bins.
    Returns list of destination paths copied."""
    cards = find_card()
    if not cards:
        log("No card found."); return []
    root, _ = cards[0]
    downloads = source or os.path.join(os.path.expanduser("~"), "Downloads")
    if not os.path.isdir(downloads):
        log("Downloads folder not found."); return []
    names = sorted(os.listdir(downloads))
    moved, skipped, copied_paths = 0, 0, []
    handled_bins = set()
    for name in names:
        if name.lower().endswith(".cue") and \
                os.path.isfile(os.path.join(downloads, name)):
            for ref in _cue_references(os.path.join(downloads, name)):
                handled_bins.add(os.path.basename(ref).lower())
    for name in names:
        src = os.path.join(downloads, name)
        if not os.path.isfile(src):
            continue
        if name.lower() in handled_bins:
            continue  # copied (or skipped) as part of its cue set
        if name.lower().endswith(".cue"):
            dest_dir = folder_path(root, "psx")
            if _copy_cue_set(downloads, name, dest_dir, log):
                moved += 1
                copied_paths.append(os.path.join(dest_dir, name))
            else:
                skipped += 1
            continue
        folder = _sort_target(name, names)
        if not folder:
            if os.path.splitext(name)[1].lower() in AMBIGUOUS_EXTS:
                log(f"{name}: ambiguous extension, skipped - move it "
                    "to the right folder yourself")
                skipped += 1
            continue
        dest_dir = folder_path(root, folder)
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, name)
        if os.path.exists(dest):
            log(f"{name} already in {folder}, skipped"); continue
        try:
            _copy_atomic(src, dest)
        except Exception as e:
            log(f"{name}: copy failed ({e})"); continue
        log(f"{name} -> {folder}"); moved += 1
        copied_paths.append(dest)
    log(f"Sorted: {moved} games copied, {skipped} ambiguous skipped. "
        "Downloads was not touched.")
    return copied_paths


def backup_card(log=print):
    """Copy games, covers and saves from card 2 to Documents."""
    import shutil, datetime
    cards = find_card()
    if not cards:
        log("No card found."); return
    root, folders = cards[0]
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M")
    dest = _unique_dest(os.path.join(os.path.expanduser("~"), "Documents", "Chief36S-backup-" + stamp))
    os.makedirs(dest, exist_ok=True)
    copied, failed = [], []
    for folder in folders:
        src_dir = folder_path(root, folder)
        for dirpath, _dirs, files in os.walk(src_dir):
            for name in files:
                src = os.path.join(dirpath, name)
                rel = os.path.relpath(src, root)
                target = os.path.join(dest, rel)
                try:
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    _copy_atomic(src, target)
                    copied.append(target)
                except Exception as e:
                    failed.append(f"{rel}: {e}")
        log(f"backup: {folder}")
    _write_manifest(dest, "card", copied)
    for item in failed:
        log("could not copy " + item)
    log(f"Backup done in Documents: {os.path.basename(dest)} "
        f"({len(copied)} files" + (f", {len(failed)} failed" if failed else "") + ")")
    return dest


# ---------- more R36S tools ----------
def card_info(log=print):
    import shutil
    cards = find_card()
    if not cards:
        log("No card found."); return
    root, folders = cards[0]
    total, used, free = shutil.disk_usage(root)
    log(f"Card {root}: {used//2**30} GB used, {free//2**30} GB free of {total//2**30} GB")
    for folder in folders:
        path = folder_path(root, folder)
        games = [name for _f, _p, name, _s in _iter_games(root, [folder])]
        covers = 0
        images = os.path.join(path, "images")
        if os.path.isdir(images):
            covers = len([f for f in os.listdir(images)
                          if f.lower().endswith((".png", ".jpg", ".jpeg"))])
        log(f"{folder}: {len(games)} games, {covers} covers")

def list_games(log=print, write_file=True):
    """All games on card 2 as a tidy list, per system, with a total.
    Also saves the same list as games-list.txt on the card.
    Changes or deletes nothing about the games themselves."""
    cards = find_card()
    if not cards:
        log("No card found. Insert card 2 into your computer and try again.")
        return []
    root, folders = cards[0]
    if len(cards) > 1:
        log(f"Note: {len(cards)} cards found, using {root}. "
            "Unplug the other card if this is the wrong one.")
    lines = [f"Games on card {root}", ""]
    total = 0
    total_bytes = 0
    result = []
    for folder in folders:
        path = folder_path(root, folder)
        exts = SYSTEMS[folder][1]
        try:
            names = sorted(os.listdir(path), key=str.lower)
        except Exception as e:
            log(f"{folder}: folder could not be read ({e})")
            continue
        stems_with_cue = {os.path.splitext(n)[0].lower() for n in names
                          if n.lower().endswith(".cue")}
        games = []
        for name in names:
            stem, ext = os.path.splitext(name)
            if ext.lower() not in exts or name.startswith("."):
                continue
            # PS1 bin+cue together are 1 game, count it once
            if folder == "psx" and ext.lower() == ".bin" and stem.lower() in stems_with_cue:
                continue
            full = os.path.join(path, name)
            if not os.path.isfile(full):
                continue
            try:
                size = os.path.getsize(full)
                # count the PS1 bin with its cue, otherwise it looks like 0 KB
                if folder == "psx" and ext.lower() == ".cue":
                    for other in names:
                        if other.lower() == (stem + ".bin").lower():
                            size += os.path.getsize(os.path.join(path, other))
                            break
            except Exception:
                size = 0
            cover = any(os.path.isfile(os.path.join(path, "images", stem + e))
                        for e in (".png", ".jpg", ".jpeg"))
            games.append((pretty_name(stem), name, size, cover))
        games.sort(key=lambda g: g[0].lower())
        lines.append(f"{folder.upper()} ({len(games)} games)")
        for i, (pretty, name, size, cover) in enumerate(games, 1):
            mb = size / (1024 * 1024)
            size_txt = f"{mb:.0f} MB" if mb >= 1 else f"{size // 1024} KB"
            lines.append(f"  {i}. {pretty}  [{size_txt}]" + ("" if cover else "  (no cover)"))
            result.append((folder, pretty, name, size, cover))
        if not games:
            lines.append("  (empty)")
        lines.append("")
        total += len(games)
        total_bytes += sum(g[2] for g in games)
    lines.append(f"Total: {total} games, {total_bytes / (1024 ** 3):.2f} GB")
    for line in lines:
        log(line)
    if not write_file:
        return result
    try:
        out = os.path.join(root, "games-list.txt")
        with open(out, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        log(f"List also saved on the card: {out}")
    except Exception as e:
        log(f"Showing the list worked, saving it to the card did not: {e}")
    return result


# ---------- extra tools ----------
def wrong_folder_check(log=print):
    """Find games in the wrong folder and duplicates across folders.
    Look only: moves and deletes nothing."""
    cards = find_card()
    if not cards:
        log("No card found."); return []
    root, folders = cards[0]
    ext_to_folder = {}
    for folder, (_name, exts) in SYSTEMS.items():
        for e in exts:
            ext_to_folder.setdefault(e, []).append(folder)
    problems = []
    seen = {}
    for folder in folders:
        path = folder_path(root, folder)
        for name in sorted(os.listdir(path)):
            stem, ext = os.path.splitext(name)
            if not os.path.isfile(os.path.join(path, name)):
                continue
            if ext.lower() not in {e for _n, exts in SYSTEMS.values()
                                   for e in exts}:
                continue  # gamelist.xml, saves, covers: not games
            if ext.lower() == ".cue":
                continue  # belongs to its bin
            key = clean(stem)
            if not key:
                continue
            if key in seen and seen[key][0] != folder:
                problems.append(f"duplicate across folders: {name} is in {folder} and also in {seen[key][0]}")
            else:
                seen.setdefault(key, (folder, name))
            # a PSP iso/cso in psx is always wrong, so is GBA in gbc
            if folder == "psx" and ext.lower() in (".iso", ".cso") and os.path.getsize(os.path.join(path, name)) > 100 * 1024 * 1024:
                problems.append(f"wrong folder: {name} in psx is probably a PSP game, it belongs in psp")
            elif ext.lower() in ext_to_folder and folder not in ext_to_folder[ext.lower()]:
                problems.append(f"wrong folder: {name} in {folder}, it belongs in {' or '.join(ext_to_folder[ext.lower()])}")
    if problems:
        for pr in problems:
            log(pr)
        log(f"{len(problems)} problems found. Nothing was changed.")
    else:
        log("Everything is in the right folder, no duplicates across folders.")
    return problems

def missing_covers(log=print):
    """List games without a cover, per system. PS1 bin+cue count
    as one game and are checked like every other game."""
    cards = find_card()
    if not cards:
        log("No card found."); return []
    root, folders = cards[0]
    missing = [(folder, pretty_name(stem))
               for folder, path, _name, stem in _iter_games(root, folders)
               if not _has_cover(path, stem)]
    if missing:
        for folder, name in missing:
            log(f"no cover: {folder} - {name}")
        log(f"Total without a cover: {len(missing)}. Press Covers: All to fetch them.")
    else:
        log("All games have a cover.")
    return missing

def backup_saves(log=print):
    """Back up saves only: small and fast."""
    import datetime
    cards = find_card()
    if not cards:
        log("No card found."); return None
    root, folders = cards[0]
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M")
    dest = _unique_dest(os.path.join(os.path.expanduser("~"), "Documents", f"Chief36S-saves-{stamp}"))
    copied = []
    for folder in folders:
        path = folder_path(root, folder)
        places = [(path, folder)]
        for sub in ("saves", "states"):
            if os.path.isdir(os.path.join(path, sub)):
                places.append((os.path.join(path, sub), os.path.join(folder, sub)))
        for place, rel_dir in places:
            try:
                names = os.listdir(place)
            except Exception:
                continue
            for name in names:
                if _save_stem(name) is None:
                    continue
                src = os.path.join(place, name)
                if not os.path.isfile(src):
                    continue
                target = os.path.join(dest, rel_dir, name)
                try:
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    _copy_atomic(src, target)
                    copied.append(target)
                except Exception as e:
                    log(f"Could not copy {name}: {e}")
    if not copied:
        log("No saves found on the card yet, so no backup was made.")
        return None
    _write_manifest(dest, "saves", copied)
    log(f"{len(copied)} saves backed up to Documents: {os.path.basename(dest)}")
    return dest


def export_games_html(log=print):
    """Games list as a tidy HTML page on the card and in Documents."""
    games = list_games(lambda *_: None, write_file=False)
    if not games:
        log("No games found."); return
    import html as html_mod
    rows = ""
    current = None
    for folder, pretty, name, size, cover in games:
        if folder != current:
            current = folder
            rows += f"<h2>{folder.upper()}</h2>"
        rows += f"<div class='game'><span>{html_mod.escape(pretty)}</span><small>{size/(1024*1024):.0f} MB{' · cover' if cover else ' · no cover'}</small></div>"
    page = ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<title>My R36S Games</title><style>body{background:#100b1d;color:#fff;"
            "font-family:system-ui,sans-serif;padding:24px}h1{color:#c9a7ff}"
            "h2{color:#9B5CE8;margin-top:28px}.game{background:#241a42;border-radius:12px;"
            "padding:12px 16px;margin:6px 0;display:flex;justify-content:space-between}"
            "small{color:#a99bc9}</style></head><body>"
            f"<h1>My R36S Games ({len(games)})</h1>{rows}</body></html>")
    cards = find_card()
    dests = [os.path.join(os.path.expanduser("~"), "Documents", "my-r36s-games.html")]
    if cards:
        dests.append(os.path.join(cards[0][0], "my-r36s-games.html"))
    for dest in dests:
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8") as f:
                f.write(page)
            log(f"Games page saved: {dest}")
        except Exception as e:
            log(f"Saving failed for {dest}: {e}")

def clean_junk(log=print):
    """Remove junk files from the card: .DS_Store, Thumbs.db and friends.
    Never touches games, saves or covers."""
    cards = find_card()
    if not cards:
        log("No card found."); return
    root, _folders = cards[0]
    junk_names = {".ds_store", "thumbs.db", "desktop.ini", ".spotlight-v100"}
    removed = 0
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if name.lower() in junk_names or name.startswith("._") \
                    or name.endswith(".part"):
                try:
                    os.remove(os.path.join(dirpath, name))
                    removed += 1
                except Exception:
                    pass
    log(f"{removed} junk files removed (including leftover .part temp "
        "files). Games and saves untouched.")

def check_andr36oid_update(log=print):
    """Show the latest andr36oid release on GitHub."""
    try:
        data = fetch("https://api.github.com/repos/andr36oid/releases/releases/latest", timeout=20)
        info = json.loads(data)
        tag = info.get("tag_name", "?")
        log(f"Latest andr36oid release: {tag}")
        log("Compare with the version on your console "
            "(andr36oid tab shows it).")
        log(info.get("html_url", ""))
    except Exception as e:
        log(f"Update check failed, no internet? {e}")

def make_music_folder(log=print):
    """Create a Music folder on card 2 for Auxio."""
    cards = find_card()
    if not cards:
        log("No card found."); return
    root, _folders = cards[0]
    os.makedirs(os.path.join(root, "Music"), exist_ok=True)
    log("Music folder is ready on card 2. Put your mp3 files in it for Auxio.")




# ---------- v1.2.0 tools ----------
def find_game(query, log=print):
    """Search the games on card 2 by name. Look only."""
    query = (query or "").strip()
    if not query:
        log("Type part of a game name first.")
        return []
    cards = find_card()
    if not cards:
        log("No card found. Insert card 2 into your computer and try again.")
        return []
    root, folders = cards[0]
    needle = clean(query)
    if not needle:
        log("Type letters or numbers from a game name.")
        return []
    hits = []
    for folder in folders:
        path = folder_path(root, folder)
        try:
            names = sorted(os.listdir(path), key=str.lower)
        except Exception:
            continue
        for name in names:
            stem, ext = os.path.splitext(name)
            if ext.lower() not in SYSTEMS[folder][1] or name.startswith("."):
                continue
            if folder == "psx" and ext.lower() == ".bin":
                continue
            if needle in clean(stem) or query.lower() in name.lower():
                try:
                    size = os.path.getsize(os.path.join(path, name))
                except Exception:
                    size = 0
                hits.append((folder, pretty_name(stem), name, size))
    if hits:
        log(f"Found {len(hits)} game(s) matching '{query}':")
        for folder, pretty, name, size in hits:
            log(f"  {folder.upper()} - {pretty} [{size / (1024 * 1024):.0f} MB] ({name})")
    else:
        log(f"No game found matching '{query}'. Check the spelling, or "
            "press List All Games to see everything.")
    return hits


def backup_save_states(log=print):
    """Back up save states (and a states/ folder if present) to Documents.
    Copy only; nothing on the card is changed."""
    import shutil, datetime
    cards = find_card()
    if not cards:
        log("No card found."); return 0
    root, folders = cards[0]
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M")
    dest = _unique_dest(os.path.join(os.path.expanduser("~"), "Documents",
                                     f"Chief36S-states-{stamp}"))
    count = 0
    copied = []
    for folder in folders:
        path = folder_path(root, folder)
        try:
            names = os.listdir(path)
        except Exception:
            continue
        for name in names:
            low = name.lower()
            if ".state" in low or low.endswith((".sav", ".srm")):
                src = os.path.join(path, name)
                if os.path.isfile(src):
                    target = os.path.join(dest, folder, name)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    try:
                        _copy_atomic(src, target)
                        copied.append(target)
                        count += 1
                    except Exception as e:
                        log(f"Could not copy {name}: {e}")
    for extra in ("states", "saves"):
        src_dir = os.path.join(root, extra)
        if os.path.isdir(src_dir):
            for dirpath, _dirs, files in os.walk(src_dir):
                for name in files:
                    rel = os.path.relpath(os.path.join(dirpath, name), root)
                    target = os.path.join(dest, rel)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    try:
                        _copy_atomic(os.path.join(dirpath, name), target)
                        copied.append(target)
                        count += 1
                    except Exception as e:
                        log(f"Could not copy {name}: {e}")
    if count:
        _write_manifest(dest, "states", copied)
        log(f"{count} save state / save files backed up to Documents: "
            f"{os.path.basename(dest)}")
    else:
        log("No save states found on the card yet. Play a game and make "
            "a save state first.")
    return count


def bios_check(log=print):
    """List the bios folder on card 2. Look only, deletes nothing."""
    cards = find_card()
    if not cards:
        log("No card found."); return []
    root, _folders = cards[0]
    found = []
    for name in ("bios", "BIOS", "system"):
        path = os.path.join(root, name)
        if os.path.isdir(path):
            try:
                entries = sorted(os.listdir(path), key=str.lower)
            except Exception:
                continue
            for entry in entries:
                full = os.path.join(path, entry)
                if os.path.isfile(full):
                    try:
                        found.append((name, entry, os.path.getsize(full)))
                    except Exception:
                        pass
    if found:
        log(f"BIOS files found ({len(found)}):")
        for folder, entry, size in found:
            log(f"  {folder}/{entry} [{size // 1024} KB]")
        log("Some systems need a BIOS file to run well. This tool only "
            "looks; it never adds or removes BIOS files.")
    else:
        log("No bios folder with files found on card 2. Most games still "
            "run without one; a few systems (like PS1) work better with it.")
    present = {entry.lower() for _f, entry, _s in found}
    _root, folders = cards[0]
    for folder in folders:
        expected = EXPECTED_BIOS.get(folder)
        if not expected:
            continue
        if any(name.lower() in present for name in expected):
            log(f"{folder}: a commonly expected BIOS file is present.")
        else:
            log(f"{folder}: no BIOS found. Commonly expected name(s): "
                + ", ".join(expected)
                + " (in the bios folder; only use files you dumped yourself).")
    return found


def ports_tools_check(log=print):
    """List the ports and tools folders on card 2. Look only."""
    cards = find_card()
    if not cards:
        log("No card found."); return {}
    root, _folders = cards[0]
    result = {}
    for name in ("ports", "tools"):
        path = os.path.join(root, name)
        entries = []
        if os.path.isdir(path):
            try:
                entries = sorted((e for e in os.listdir(path)
                                  if not e.startswith(".")), key=str.lower)
            except Exception:
                entries = []
        result[name] = entries
        if entries:
            log(f"{name}/ ({len(entries)} items):")
            for entry in entries:
                kind = "folder" if os.path.isdir(os.path.join(path, entry)) else "file"
                log(f"  {entry} ({kind})")
        else:
            log(f"{name}/ is empty or does not exist yet.")
    return result


def card_speed_test(log=print, size_mb=16):
    """Measure card write/read speed with one temp file that is always
    deleted afterwards, even when something goes wrong."""
    cards = find_card()
    if not cards:
        log("No card found."); return None
    root, _folders = cards[0]
    size_mb = max(1, min(int(size_mb), 256))
    tmp = os.path.join(root, ".chief36s-speedtest.tmp")
    chunk = os.urandom(1024 * 1024)
    total = size_mb * 1024 * 1024
    try:
        start = time.time()
        with open(tmp, "wb") as f:
            for _ in range(size_mb):
                f.write(chunk)
            f.flush()
            os.fsync(f.fileno())
        write_s = max(time.time() - start, 0.001)
        start = time.time()
        read_bytes = 0
        with open(tmp, "rb") as f:
            while True:
                data = f.read(1024 * 1024)
                if not data:
                    break
                read_bytes += len(data)
        read_s = max(time.time() - start, 0.001)
        result = {"write_mbps": total / (1024 * 1024) / write_s,
                  "read_mbps": read_bytes / (1024 * 1024) / read_s}
        log(f"Card speed test ({size_mb} MB): write "
            f"{result['write_mbps']:.1f} MB/s, read "
            f"{result['read_mbps']:.1f} MB/s.")
        log("Faster cards load games quicker. Under 5 MB/s write usually "
            "means an old or fake card.")
        return result
    except Exception as e:
        log(f"Speed test failed: {e}")
        return None
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def open_downloads_folder(log=print):
    """Open your Downloads folder in your file manager."""
    downloads = os.path.join(os.path.expanduser("~"), "Downloads")
    os.makedirs(downloads, exist_ok=True)
    return _open_folder(downloads, log)



# ---------- more tools: reports and shortcuts ----------
def _open_folder(path, log=print):
    """Open a folder in Explorer / Finder / the Linux file manager."""
    import subprocess
    if not os.path.isdir(path):
        log(f"Folder does not exist yet: {path}")
        return False
    try:
        if sys.platform == "win32":
            os.startfile(path)  # noqa: S606 - opening a folder for the user
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        log(f"Opened: {path}")
        return True
    except Exception as e:
        log(f"Could not open {path}: {e}")
        return False

def open_card_folder(log=print):
    """Open card 2 in your file manager."""
    cards = find_card()
    if not cards:
        log("No card found. Insert card 2 into your computer and try again.")
        return
    _open_folder(cards[0][0], log)

def open_backups_folder(log=print):
    """Open the Documents folder where backups are saved."""
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    os.makedirs(docs, exist_ok=True)
    _open_folder(docs, log)
    backups = sorted(n for n in os.listdir(docs) if n.startswith("Chief36S-"))
    if backups:
        log("Backups found:")
        for name in backups:
            log("  " + name)
    else:
        log("No Chief36S backups yet. Press Back Up Card 2 or Back Up Saves Only first.")

def largest_games(log=print, top=15):
    """The biggest games on the card, largest first. Look only."""
    games = list_games(lambda *_: None, write_file=False)
    if not games:
        log("No games found.")
        return []
    ranked = sorted(games, key=lambda g: g[3], reverse=True)[:top]
    log(f"Largest {len(ranked)} games:")
    for i, (folder, pretty, _name, size, _cover) in enumerate(ranked, 1):
        log(f"  {i}. {pretty} ({folder}) - {size / (1024 * 1024):.0f} MB")
    total = sum(g[3] for g in games)
    log(f"All {len(games)} games together: {total / (1024 ** 3):.2f} GB")
    return ranked

def recently_added(log=print, top=15):
    """Most recently added games, newest first. Look only."""
    cards = find_card()
    if not cards:
        log("No card found.")
        return []
    root, folders = cards[0]
    found = []
    for folder, path, name, stem in _iter_games(root, folders):
        try:
            found.append((os.path.getmtime(os.path.join(path, name)),
                          folder, pretty_name(stem)))
        except Exception:
            continue
    if not found:
        log("No games found.")
        return []
    import datetime
    found.sort(reverse=True)
    log(f"Recently added (newest {min(top, len(found))}):")
    for mtime, folder, pretty in found[:top]:
        when = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        log(f"  {when}  {pretty} ({folder})")
    return found[:top]

def export_games_csv(log=print):
    """Export the games list as CSV to Documents and the card."""
    import csv
    games = list_games(lambda *_: None, write_file=False)
    if not games:
        log("No games found.")
        return
    dests = [os.path.join(os.path.expanduser("~"), "Documents", "my-r36s-games.csv")]
    cards = find_card()
    if cards:
        dests.append(os.path.join(cards[0][0], "my-r36s-games.csv"))
    for dest in dests:
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["system", "game", "file", "size_mb", "has_cover"])
                for folder, pretty, name, size, cover in games:
                    writer.writerow([folder, pretty, name,
                                     f"{size / (1024 * 1024):.1f}",
                                     "yes" if cover else "no"])
            log(f"CSV saved: {dest}")
        except Exception as e:
            log(f"Saving failed for {dest}: {e}")

def card_health(log=print):
    """Free-space and per-system size report. Look only."""
    import shutil
    cards = find_card()
    if not cards:
        log("No card found.")
        return
    root, folders = cards[0]
    total, used, free = shutil.disk_usage(root)
    pct_free = (free / total * 100) if total else 0
    log(f"Card {root}")
    log(f"  Total {total / 2**30:.1f} GB, used {used / 2**30:.1f} GB, "
        f"free {free / 2**30:.1f} GB ({pct_free:.0f}% free)")
    if pct_free < 10:
        log("  Warning: less than 10% free. Consider removing duplicates or big games.")
    elif pct_free < 25:
        log("  Note: space is getting tight for big PSP games.")
    else:
        log("  Space looks healthy.")
    for folder in folders:
        path = folder_path(root, folder)
        size = 0
        count = len(list(_iter_games(root, [folder])))
        for dirpath, _dirs, files in os.walk(path):
            for name in files:
                try:
                    size += os.path.getsize(os.path.join(dirpath, name))
                except Exception:
                    pass
                pass
        log(f"  {folder}: {count} games, {size / (1024 * 1024):.0f} MB on the card")

def games_per_system_chart(log=print):
    """Simple text bar chart of games per system."""
    games = list_games(lambda *_: None, write_file=False)
    if not games:
        log("No games found.")
        return
    counts = {}
    for folder, *_rest in games:
        counts[folder] = counts.get(folder, 0) + 1
    biggest = max(counts.values())
    log(f"Games per system ({len(games)} total):")
    for folder in SYSTEMS:
        if folder not in counts:
            continue
        bar = "█" * max(1, round(counts[folder] / biggest * 30))
        log(f"  {folder:<10} {counts[folder]:>3}  {bar}")

def verify_gamelists(log=print):
    """Check every gamelist.xml: valid XML, games and covers exist."""
    cards = find_card()
    if not cards:
        log("No card found.")
        return []
    root, folders = cards[0]
    problems = []
    for folder in folders:
        path = folder_path(root, folder)
        list_file = os.path.join(path, "gamelist.xml")
        if not os.path.isfile(list_file):
            problems.append(f"{folder}: no gamelist.xml yet (run Covers: All)")
            continue
        try:
            tree = ET.parse(list_file)
        except Exception as e:
            problems.append(f"{folder}: gamelist.xml is not valid XML ({e})")
            continue
        entries = tree.getroot().findall("game")
        for entry in entries:
            rel = entry.findtext("path") or ""
            name = os.path.basename(rel)
            if name and not os.path.isfile(os.path.join(path, name)):
                problems.append(f"{folder}: gamelist lists a missing game: {name}")
            image = entry.findtext("image") or ""
            if image:
                img_path = os.path.normpath(os.path.join(path, image))
                if not os.path.isfile(img_path):
                    problems.append(f"{folder}: cover in gamelist is missing: {image}")
        log(f"{folder}: gamelist.xml OK, {len(entries)} entries")
    if problems:
        for problem in problems:
            log("  " + problem)
        log(f"{len(problems)} gamelist problems found. Nothing was changed.")
    else:
        log("All gamelist.xml files are valid and complete.")
    return problems



# ---------- dArkOS-only tools (look only, never overwrite) ----------
def _candidate_roots():
    """Drive roots that might be card 1 (BOOT) or card 2 (EASYROMS).
    Card 1 has no game folders, so scan drives directly as well."""
    roots = [root for root, _folders in find_card()]
    if sys.platform == "win32":
        drives = [d + ":\\" for d in string.ascii_uppercase
                  if os.path.isdir(d + ":\\")]
    else:
        drives = []
        for base in ("/Volumes", "/media", "/mnt", "/run/media"):
            if os.path.isdir(base):
                for name in sorted(os.listdir(base)):
                    drives.append(os.path.join(base, name))
                    sub = os.path.join(base, name)
                    if os.path.isdir(sub):
                        for inner in sorted(os.listdir(sub)):
                            drives.append(os.path.join(sub, inner))
    for drive in drives:
        if drive not in roots:
            roots.append(drive)
    return roots


def _bmp_info(path):
    """Read width/height/bit depth from a BMP header, or None."""
    try:
        with open(path, "rb") as f:
            header = f.read(54)
    except Exception:
        return None
    if len(header) < 30 or header[:2] != b"BM":
        return None
    width = int.from_bytes(header[18:22], "little", signed=True)
    height = abs(int.from_bytes(header[22:26], "little", signed=True))
    bpp = int.from_bytes(header[28:30], "little")
    return width, height, bpp


def boot_logo_check(log=print, roots=None):
    """dArkOS: find logo.bmp (card 1 BOOT root) and check it.
    The boot logo must be a 640x480 BMP. Look only."""
    found = []
    for root in (roots if roots is not None else _candidate_roots()):
        for rel in ("logo.bmp", os.path.join("BOOT", "logo.bmp")):
            path = os.path.join(root, rel)
            if os.path.isfile(path):
                found.append(path)
    if not found:
        log("No logo.bmp found. Insert card 1 (the BOOT partition) "
            "into your computer and try again.")
        log("A custom boot logo must be a 640x480 BMP named logo.bmp "
            "in the root of the BOOT partition.")
        return []
    for path in found:
        size = os.path.getsize(path)
        info = _bmp_info(path)
        if info is None:
            log(f"{path}: {size} bytes, but not a readable BMP file.")
            continue
        width, height, bpp = info
        ok = (width, height) == (640, 480)
        log(f"{path}: {width}x{height}, {bpp}-bit, {size} bytes - "
            + ("perfect boot logo size." if ok
               else "wrong size, the boot logo must be 640x480."))
    log("Nothing was changed.")
    return found


def theme_folder_check(log=print, roots=None):
    """dArkOS: find the themes folder and list installed themes.
    Look only."""
    found = []
    for root in (roots if roots is not None else _candidate_roots()):
        for rel in ("themes", os.path.join("EASYROMS", "themes")):
            path = os.path.join(root, rel)
            if os.path.isdir(path):
                found.append(path)
    if not found:
        log("No themes folder found. Insert card 2 (EASYROMS) into "
            "your computer and try again.")
        return []
    for path in found:
        try:
            themes = sorted(n for n in os.listdir(path)
                            if os.path.isdir(os.path.join(path, n)))
        except Exception as e:
            log(f"{path}: could not be read ({e})")
            continue
        log(f"Themes in {path}: {len(themes)}")
        for theme in themes:
            log("  " + theme)
        if not themes:
            log("  (empty - no themes installed yet)")
    log("Nothing was changed.")
    return found


def chiefos_files_check(log=print, roots=None):
    """dArkOS: check custom loading image, wallpaper and screensaver
    files exist where EmulationStation expects them. Look only."""
    checks = (
        ("Loading image", ("launchimages/loading.jpg",
                           "launchimages/loading.png",
                           "launchimages/loading.ascii",
                           "EASYROMS/launchimages/loading.jpg",
                           "EASYROMS/launchimages/loading.ascii")),
        ("Screensaver image", ("screensaver.png", "screensaver.jpg",
                               "EASYROMS/screensaver.png")),
        ("Theme wallpapers", ("themes/es-theme-switch/_art/wallpapers",
                              "EASYROMS/themes/es-theme-switch/_art/wallpapers")),
    )
    search_roots = roots if roots is not None else _candidate_roots()
    results = {}
    for label, rels in checks:
        hit = None
        for root in search_roots:
            for rel in rels:
                path = os.path.join(root, *rel.split("/"))
                if os.path.exists(path):
                    hit = path
                    break
            if hit:
                break
        results[label] = hit
        log(f"{label}: " + (f"found - {hit}" if hit else "not found"))
    if not any(results.values()):
        log("Insert card 2 (EASYROMS) into your computer and try again.")
    log("Nothing was changed.")
    return results


# ---------- v1.3.0 tools ----------
def doctor_report(log=print):
    """One copyable health report: Python, adb, card, config, Documents."""
    import platform
    lines = [f"Chief36S Tools Doctor Report (v{VERSION})"]
    lines.append(f"Python: {platform.python_version()} on {platform.system()} "
                 f"{platform.release()} ({platform.machine()})")
    adb = find_adb()
    lines.append(f"adb: {'found - ' + adb if adb else 'not found (only needed for ADB tools)'}")
    cards = find_card()
    if cards:
        root, folders = cards[0]
        lines.append(f"Card: found - {root} ({', '.join(folders)})")
        if len(cards) > 1:
            lines.append(f"Warning: {len(cards)} cards found; tools use "
                         "the first one. Unplug the other if wrong.")
    else:
        lines.append("Card: not found (insert card 2 into your computer)")
    config = load_config()
    if config:
        lines.append(f"Config: ok - OS {OS_LABELS[config['os']]}, "
                     f"{len(config['favorites'])} favorites, "
                     f"theme {config['appearance']['theme']}, "
                     f"accent {config['appearance']['accent']}")
    else:
        lines.append("Config: no saved OS choice yet (setup screen will show)")
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    writable = False
    try:
        os.makedirs(docs, exist_ok=True)
        probe = _unique_dest(os.path.join(docs, ".chief36s-doctor-probe.tmp"))
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        writable = True
    except Exception:
        writable = False
    lines.append(f"Documents: {'writable' if writable else 'NOT writable'} - {docs}")
    cache_bytes = 0
    if os.path.isdir(CACHE):
        for dirpath, _dirs, files in os.walk(CACHE):
            for name in files:
                try:
                    cache_bytes += os.path.getsize(os.path.join(dirpath, name))
                except Exception:
                    pass
    lines.append(f"Cover cache: {cache_bytes / (1024 * 1024):.1f} MB")
    for line in lines:
        log(line)
    log("Copy this report with Copy Log if you ask for help.")
    return lines


def _save_stem(name):
    """Game stem for a save/state file name, or None if not a save."""
    low = name.lower()
    m = re.search(r"\.state(\d+|\.auto)?$", low)
    if m:
        return name[:m.start()]
    if low.endswith((".sav", ".srm", ".rtc")):
        return os.path.splitext(name)[0]
    return None


def orphan_saves(log=print):
    """Saves/states whose game file no longer exists. Look only."""
    cards = find_card()
    if not cards:
        log("No card found."); return []
    root, folders = cards[0]
    orphans = []
    for folder in folders:
        path = folder_path(root, folder)
        try:
            names = os.listdir(path)
        except Exception:
            continue
        game_stems = {os.path.splitext(n)[0].lower() for n in names
                      if os.path.splitext(n)[1].lower() in SYSTEMS[folder][1]}
        places = [(path, names)]
        for sub in ("saves", "states"):
            sub_path = os.path.join(path, sub)
            if os.path.isdir(sub_path):
                try:
                    places.append((sub_path, os.listdir(sub_path)))
                except Exception:
                    pass
        for place, entries in places:
            for name in sorted(entries, key=str.lower):
                stem = _save_stem(name)
                if stem is not None and stem.lower() not in game_stems:
                    orphans.append(os.path.join(place, name))
    if orphans:
        log(f"Orphan saves found ({len(orphans)}):")
        for path in orphans:
            log("  " + path)
        log("These saves belong to games that are no longer on the card. "
            "Nothing was deleted.")
    else:
        log("No orphan saves. Every save belongs to a game on the card.")
    return orphans


def _companions(path):
    """Files that belong with a game: cover, saves, states (including
    .state1/.state2/.state.auto, also in saves/ and states/
    subfolders), and every bin a cue references."""
    folder = os.path.dirname(path)
    stem, ext = os.path.splitext(os.path.basename(path))
    found, seen = [], set()
    def add(full, kind):
        key = os.path.normcase(full)
        if key not in seen and os.path.isfile(full):
            seen.add(key); found.append((full, kind))
    places = [folder] + [os.path.join(folder, sub)
                         for sub in ("saves", "states")]
    for place in places:
        try:
            names = os.listdir(place)
        except Exception:
            continue
        for name in names:
            full = os.path.join(place, name)
            if os.path.normcase(full) == os.path.normcase(path):
                continue
            save_stem = _save_stem(name)
            if save_stem is not None and save_stem.lower() == stem.lower():
                add(full, "same")
    if ext.lower() == ".cue":
        for ref in _cue_references(path):
            add(os.path.join(folder, os.path.basename(ref)), "same")
    elif ext.lower() == ".bin":
        try:
            for name in os.listdir(folder):
                if name.lower().endswith(".cue"):
                    refs = [os.path.basename(r).lower()
                            for r in _cue_references(os.path.join(folder, name))]
                    if os.path.basename(path).lower() in refs:
                        add(os.path.join(folder, name), "same")
        except Exception:
            pass
    images = os.path.join(folder, "images")
    if os.path.isdir(images):
        for name in os.listdir(images):
            if os.path.splitext(name)[0].lower() == stem.lower():
                add(os.path.join(images, name), "cover")
    return found


def plan_rename(path, new_stem):
    """Preview renaming a game plus cover/save/state together.
    Returns [(old, new)] or raises ValueError with the reason."""
    new_stem = (new_stem or "").strip()
    if not new_stem or any(c in new_stem for c in '/\\:*?"<>|'):
        raise ValueError("The new name is empty or contains characters "
                         "that are not allowed in a file name.")
    if new_stem.endswith((".", " ")) or new_stem.startswith("."):
        raise ValueError("The new name cannot start or end with a dot "
                         "or space.")
    if new_stem.split(".")[0].upper() in (
            "CON", "PRN", "AUX", "NUL",
            *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10))):
        raise ValueError("That name is reserved by Windows.")
    if len(new_stem) > 200:
        raise ValueError("That name is too long (max 200 characters).")
    if not os.path.isfile(path):
        raise ValueError("That game file does not exist.")
    folder = os.path.dirname(path)
    stem, ext = os.path.splitext(os.path.basename(path))
    if new_stem == stem:
        raise ValueError("That is already the name.")
    plan = [(path, os.path.join(folder, new_stem + ext))]
    for old, kind in _companions(path):
        old_dir = os.path.dirname(old)
        old_name = os.path.basename(old)
        save_stem = _save_stem(old_name)
        old_stem, old_ext = os.path.splitext(old_name)
        if save_stem is not None and save_stem.lower() == stem.lower():
            suffix = old_name[len(save_stem):]
        elif old_stem.lower().startswith(stem.lower()):
            suffix = old_stem[len(stem):] + old_ext
        else:
            suffix = " " + old_name
        plan.append((old, os.path.join(old_dir, new_stem + suffix)))
    targets = [os.path.normcase(new) for _old, new in plan]
    if len(set(targets)) != len(targets):
        raise ValueError("Two files would end up with the same name.")
    for old, new in plan:
        if os.path.exists(new) and not os.path.samefile(old, new):
            raise ValueError(f"Refusing to overwrite: {new} already exists.")
    return plan


def rename_one_game(path, new_stem, log=print):
    """Rename one game with its cover/save/state. Never overwrites."""
    try:
        plan = plan_rename(path, new_stem)
    except ValueError as e:
        log(str(e))
        return []
    done = []
    try:
        for old, new in plan:
            _rename_case_safe(old, new)
            done.append((old, new))
            log(f"Renamed: {os.path.basename(old)} -> {os.path.basename(new)}")
        # PS1: the cue must point at the renamed bin
        for old, new in plan:
            if new.lower().endswith(".cue"):
                for old_bin, new_bin in plan:
                    if old_bin.lower().endswith(".bin"):
                        _update_cue_reference(
                            new, os.path.basename(old_bin),
                            os.path.basename(new_bin))
    except Exception as e:
        log(f"Rename failed halfway ({e}); rolling back.")
        for old, new in reversed(done):
            try:
                _rename_case_safe(new, old)
            except Exception:
                pass
        return []
    log("Rename done. Run Covers: All afterwards to refresh the gamelist.")
    return plan


def plan_move(path, target_folder):
    """Preview moving a game plus cover/save/state to another system
    folder on the same card. Returns [(old, new)] or raises ValueError."""
    if target_folder not in SYSTEMS:
        raise ValueError("Choose a system folder: " + ", ".join(SYSTEMS))
    if not os.path.isfile(path):
        raise ValueError("That game file does not exist.")
    folder = os.path.dirname(path)
    if os.path.basename(folder).lower() in SYSTEMS:
        base = os.path.dirname(folder)
    else:
        base = folder
    dest_dir = folder_path(base, target_folder)
    if os.path.normpath(dest_dir) == os.path.normpath(folder):
        raise ValueError("That game is already in " + target_folder + ".")
    name = os.path.basename(path)
    plan = [(path, os.path.join(dest_dir, name))]
    for old, kind in _companions(path):
        old_name = os.path.basename(old)
        if kind == "cover":
            plan.append((old, os.path.join(dest_dir, "images", old_name)))
        else:
            plan.append((old, os.path.join(dest_dir, old_name)))
    targets = [os.path.normcase(new) for _old, new in plan]
    if len(set(targets)) != len(targets):
        raise ValueError("Two files would end up with the same name.")
    for old, new in plan:
        if os.path.exists(new) and not os.path.samefile(old, new):
            raise ValueError(f"Refusing to overwrite: {new} already exists.")
    return plan


def move_game(path, target_folder, log=print):
    """Move one game with its cover/save/state. Never overwrites."""
    import shutil
    try:
        plan = plan_move(path, target_folder)
    except ValueError as e:
        log(str(e))
        return []
    done = []
    try:
        for old, new in plan:
            os.makedirs(os.path.dirname(new), exist_ok=True)
            shutil.move(old, new)
            done.append((old, new))
            log(f"Moved: {os.path.basename(old)} -> {target_folder}/")
    except Exception as e:
        log(f"Move failed halfway ({e}); rolling back.")
        for old, new in reversed(done):
            try:
                shutil.move(new, old)
            except Exception:
                pass
        return []
    log("Move done. Run Covers: All afterwards to refresh the gamelist.")
    return plan


def export_settings(log=print, dest=None):
    """Export the config JSON to Documents. Never overwrites an
    earlier export: a timestamp is added when the name is taken."""
    import datetime
    data = _read_config_raw()
    if not data:
        log("Nothing to export yet. Choose your OS in setup first.")
        return None
    if dest is None:
        docs = os.path.join(os.path.expanduser("~"), "Documents")
        os.makedirs(docs, exist_ok=True)
        dest = os.path.join(docs, "chief36s-settings.json")
        if os.path.exists(dest):
            stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M%S")
            dest = _unique_dest(
                os.path.join(docs, f"chief36s-settings-{stamp}.json"))
    try:
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        log(f"Settings exported: {dest}")
        return dest
    except Exception as e:
        log(f"Export failed: {e}")
        return None


def import_settings(path, log=print):
    """Import a settings JSON file after validating every value.
    Returns the merged config dict, or None when rejected."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        log(f"Import failed, not a readable JSON file: {e}")
        return None
    if not isinstance(data, dict):
        log("Import failed: the file does not contain settings.")
        return None
    clean_data = {}
    if "os" in data:
        if data["os"] not in OS_OPTIONS:
            log("Import failed: unknown OS value.")
            return None
        clean_data["os"] = data["os"]
    if "favorites" in data:
        if not isinstance(data["favorites"], list) or \
                not all(isinstance(x, str) for x in data["favorites"]):
            log("Import failed: favorites must be a list of tool names.")
            return None
        clean_data["favorites"] = list(dict.fromkeys(
            f[:100] for f in data["favorites"] if f.strip()))[:200]
    if "recent" in data:
        if not isinstance(data["recent"], list) or \
                not all(isinstance(x, str) for x in data["recent"]):
            log("Import failed: recent must be a list of tool names.")
            return None
        clean_data["recent"] = list(dict.fromkeys(
            r[:100] for r in data["recent"] if r.strip()))[:8]
    if "settings" in data:
        if not isinstance(data["settings"], dict):
            log("Import failed: settings must be an object.")
            return None
        settings = {}
        for key, value in data["settings"].items():
            if key in DEFAULT_SETTINGS:
                if not isinstance(value, bool):
                    log(f"Import failed: setting {key} must be true or false.")
                    return None
                settings[key] = value
        clean_data["settings"] = settings
    if "appearance" in data:
        if not isinstance(data["appearance"], dict):
            log("Import failed: appearance must be an object.")
            return None
        valid = {"theme": THEME_OPTIONS, "accent": ACCENT_OPTIONS,
                 "view": VIEW_OPTIONS, "sort": SORT_OPTIONS}
        appearance = {}
        for key, value in data["appearance"].items():
            if key in valid:
                if value not in valid[key]:
                    log(f"Import failed: unknown {key} value.")
                    return None
                appearance[key] = value
        clean_data["appearance"] = appearance
    if not clean_data:
        log("Import failed: no recognizable settings in that file.")
        return None
    existing = _read_config_raw()
    for key in ("settings", "appearance"):
        if key in clean_data and isinstance(existing.get(key), dict):
            merged = dict(existing[key])
            merged.update(clean_data[key])
            clean_data[key] = merged
    update_config(**clean_data)
    log("Settings imported and saved.")
    return load_config()


def clear_cover_cache(log=print):
    """Delete only this tool's own cover thumbnail cache folder.
    Returns bytes freed. Games, saves and covers on the card stay."""
    cache = os.path.normpath(CACHE)
    if os.path.islink(cache):
        log("Cache folder is a link; refusing to delete through it.")
        return 0
    if os.path.basename(cache) != ".chief-boxarts-cache":
        log("Cache path looks wrong; refusing to delete anything.")
        return 0
    if not os.path.isdir(cache):
        log("Cover cache is already empty.")
        return 0
    freed = 0
    removed = 0
    for dirpath, _dirs, files in os.walk(cache):
        for name in files:
            full = os.path.join(dirpath, name)
            try:
                freed += os.path.getsize(full)
                os.remove(full)
                removed += 1
            except Exception:
                pass
    log(f"Cover cache cleared: {removed} files, "
        f"{freed / (1024 * 1024):.1f} MB freed. "
        "Covers on the card are untouched; lists re-download next time.")
    return freed



def find_duplicates(log=print):
    cards = find_card()
    if not cards:
        log("No card found."); return
    root, folders = cards[0]
    found = 0
    for folder in folders:
        seen = {}
        for _f, _p, game, stem in _iter_games(root, [folder]):
            ext = os.path.splitext(game)[1]
            key = clean(stem)
            if not key:
                continue
            if key in seen:
                log(f"duplicate in {folder}: {game}  (same as {seen[key]})")
                found += 1
            else:
                seen[key] = game
    log(f"Duplicate games found: {found}. Nothing was deleted.")

def make_folders(log=print):
    cards = find_card()
    if not cards:
        log("No card found."); return
    root, _ = cards[0]
    for folder in list(SYSTEMS) + ["ports", "tools", "apk", "bios"]:
        os.makedirs(folder_path(root, folder), exist_ok=True)
    log("All folders are ready: " + ", ".join(list(SYSTEMS) + ["ports", "tools", "apk", "bios"]))

def install_new_games(log=print):
    """Install new games from Downloads: unzip new zips, copy loose
    new games and unpacked games onto card 2, rename ONLY the files
    this run installed, fetch covers for affected systems.
    The existing library is never renamed or re-sorted."""
    import zipfile
    downloads = os.path.join(os.path.expanduser("~"), "Downloads")
    if not os.path.isdir(downloads):
        log("Downloads folder not found."); return []
    cards = find_card()
    if not cards:
        log("No card found. Insert card 2 into your computer and try again.")
        return []
    root, _ = cards[0]
    unpacked_dirs = []
    for name in sorted(os.listdir(downloads)):
        if not name.lower().endswith(".zip"):
            continue
        target = os.path.join(downloads, os.path.splitext(name)[0])
        if os.path.isdir(target):
            continue
        try:
            with zipfile.ZipFile(os.path.join(downloads, name)) as z:
                total = sum(i.file_size for i in z.infolist())
                if total > 8 * 1024 ** 3:
                    log(f"{name}: unpacked size looks wrong, skipped for safety")
                    continue
                target_real = os.path.realpath(target)
                for info in z.infolist():
                    dest = os.path.realpath(os.path.join(target, info.filename))
                    if dest != target_real and not dest.startswith(target_real + os.sep):
                        raise ValueError(f"unsafe path in zip: {info.filename}")
                z.extractall(target)
            unpacked_dirs.append(target)
            log(f"unzipped: {name}")
        except Exception as e:
            log(f"unzipping failed for {name}: {e}")
    installed = []
    # Loose files in Downloads root (not old subfolders)
    installed += sort_roms(log, source=downloads)
    # Games inside zips unpacked by THIS run, cue sets kept together
    for base in unpacked_dirs:
        for dirpath, _dirs, files in os.walk(base):
            handled = set()
            for name in files:
                if name.lower().endswith(".cue"):
                    dest_dir = folder_path(root, "psx")
                    if _copy_cue_set(dirpath, name, dest_dir, log):
                        installed.append(os.path.join(dest_dir, name))
                    for ref in _cue_references(os.path.join(dirpath, name)):
                        handled.add(os.path.basename(ref).lower())
            for name in files:
                if name.lower() in handled or name.lower().endswith(".cue"):
                    continue
                folder = _sort_target(name, files)
                if not folder:
                    continue
                dest_dir = folder_path(root, folder)
                os.makedirs(dest_dir, exist_ok=True)
                dest = os.path.join(dest_dir, name)
                if os.path.exists(dest):
                    continue
                try:
                    _copy_atomic(os.path.join(dirpath, name), dest)
                    log(f"{name} -> {folder}")
                    installed.append(dest)
                except Exception as e:
                    log(f"{name}: copy failed ({e})")
    if installed:
        # Rename ONLY what this run installed, never the whole library
        fix_names(True, log, only_paths=installed)
        affected = sorted({os.path.basename(os.path.dirname(x))
                           for x in installed})
        for folder in affected:
            run_boxarts(folder, log)
    else:
        log("No new games installed, library untouched.")
    log("Install done. Eject the card safely and play.")
    return installed


def remove_duplicates(log=print):
    """Remove byte-identical duplicate games ON THE CARD only.
    Downloads/internal storage are never scanned, so an EASYROMS
    copy can never be deleted because a copy exists elsewhere.
    Keeper priority: copy with cover/save/state companions first,
    then the tidiest name. PS1 bin/cue pairs are never touched.
    Companions of a removed copy move to the keeper if missing."""
    cards = find_card()
    if not cards:
        log("No card found."); return 0
    root, folders = cards[0]
    removed = 0
    for folder in folders:
        path = folder_path(root, folder)
        groups = {}
        try:
            entries = sorted(os.listdir(path), key=str.lower)
        except Exception:
            continue
        for game in entries:
            stem, ext = os.path.splitext(game)
            if ext.lower() not in SYSTEMS[folder][1] or \
                    ext.lower() in (".cue", ".bin"):
                continue
            full = os.path.join(path, game)
            if not os.path.isfile(full) or os.path.getsize(full) == 0:
                continue
            try:
                digest = _hash_file(full)
            except Exception as e:
                log(f"Could not read {game}: {e}")
                continue
            groups.setdefault((os.path.getsize(full), digest), []).append(game)
        for (_size, _digest), games in groups.items():
            if len(games) < 2:
                continue
            def keeper_key(game):
                stem = os.path.splitext(game)[0]
                companions = len(_companions(os.path.join(path, game)))
                tidy = 0 if pretty_name(stem) == stem else 1
                return (-companions, tidy, len(game), game.lower())
            games.sort(key=keeper_key)
            keeper = games[0]
            keeper_stem = os.path.splitext(keeper)[0]
            for game in games[1:]:
                # keep saves/states/covers: move to keeper stem if free
                for old, _kind in _companions(os.path.join(path, game)):
                    old_name = os.path.basename(old)
                    save_stem = _save_stem(old_name)
                    suffix = old_name[len(save_stem):] if save_stem else \
                        os.path.splitext(old_name)[1]
                    new = os.path.join(os.path.dirname(old),
                                       keeper_stem + suffix)
                    if not os.path.exists(new):
                        try:
                            _rename_case_safe(old, new)
                            log(f"kept {old_name} -> {keeper_stem + suffix}")
                        except Exception:
                            pass
                try:
                    os.remove(os.path.join(path, game))
                    log(f"duplicate removed in {folder}: {game} "
                        f"(kept {keeper})")
                    removed += 1
                except Exception as e:
                    log(f"Could not remove {game}: {e}")
    log(f"Done: {removed} duplicate games removed. "
        "The best copy on the card always stays.")
    return removed


# ---------- save manager, cover quality, repair, backup verify ----------
EXPECTED_BIOS = {
    "psx": ("scph1001.bin", "scph5501.bin", "scph7001.bin"),
    "gba": ("gba_bios.bin",),
    "nds": ("bios7.bin", "bios9.bin", "firmware.bin"),
    "megadrive": ("bios_MD.bin",),
}


def save_manager(log=print):
    """Every save on the card, grouped per game, newest first.
    Also lists games that have no save yet. Look only."""
    import datetime
    cards = find_card()
    if not cards:
        log("No card found."); return {}
    root, folders = cards[0]
    games = {}
    for folder, path, _name, stem in _iter_games(root, folders):
        games.setdefault((folder, stem.lower()), (folder, stem, []))
    total_saves = 0
    for folder in folders:
        path = folder_path(root, folder)
        places = [path] + [os.path.join(path, sub) for sub in ("saves", "states")
                           if os.path.isdir(os.path.join(path, sub))]
        for place in places:
            try:
                names = os.listdir(place)
            except Exception:
                continue
            for name in names:
                stem = _save_stem(name)
                full = os.path.join(place, name)
                if stem is None or not os.path.isfile(full):
                    continue
                key = (folder, stem.lower())
                if key not in games:
                    games[key] = (folder, stem + " (game missing)", [])
                try:
                    games[key][2].append((os.path.getmtime(full), name,
                                           os.path.getsize(full)))
                    total_saves += 1
                except Exception:
                    continue
    with_save = [g for g in games.values() if g[2]]
    without = [g for g in games.values() if not g[2]]
    log(f"Saves: {total_saves} save files for {len(with_save)} games.")
    for folder, stem, saves in sorted(with_save, key=lambda g: -max(s[0] for s in g[2])):
        newest = max(saves)
        when = datetime.datetime.fromtimestamp(newest[0]).strftime("%Y-%m-%d %H:%M")
        log(f"  {folder} - {pretty_name(stem)}: {len(saves)} save(s), "
            f"newest {when} ({newest[1]})")
    if without:
        log(f"Games without any save ({len(without)}):")
        for folder, stem, _s in sorted(without):
            log(f"  {folder} - {pretty_name(stem)}")
    log("Nothing was changed. Use Back Up Saves Only to keep them safe.")
    return {"with_save": len(with_save), "without_save": len(without),
            "total_saves": total_saves}


def duplicate_saves_check(log=print):
    """Save files with identical content under different names.
    Look only; identical saves can be intentional backups."""
    cards = find_card()
    if not cards:
        log("No card found."); return []
    root, folders = cards[0]
    seen, dupes = {}, []
    for folder in folders:
        path = folder_path(root, folder)
        places = [path] + [os.path.join(path, sub) for sub in ("saves", "states")
                           if os.path.isdir(os.path.join(path, sub))]
        for place in places:
            try:
                names = sorted(os.listdir(place), key=str.lower)
            except Exception:
                continue
            for name in names:
                full = os.path.join(place, name)
                if _save_stem(name) is None or not os.path.isfile(full):
                    continue
                try:
                    if os.path.getsize(full) == 0:
                        continue
                    digest = _hash_file(full)
                except Exception:
                    continue
                if digest in seen:
                    dupes.append((seen[digest], full))
                else:
                    seen[digest] = full
    if dupes:
        log(f"Identical save files ({len(dupes)} pairs):")
        for first, second in dupes:
            log(f"  {second}  (same content as {first})")
        log("Nothing was deleted. Keep them if they are your backups.")
    else:
        log("No identical save files found.")
    return dupes


def _image_info(path):
    """(format, width, height) for PNG/JPEG from the header, or
    (None, 0, 0) when the file is not a real image."""
    try:
        with open(path, "rb") as f:
            head = f.read(64 * 1024)
    except Exception:
        return None, 0, 0
    if head.startswith(b"\x89PNG\r\n\x1a\n") and len(head) >= 24:
        return ("PNG", int.from_bytes(head[16:20], "big"),
                int.from_bytes(head[20:24], "big"))
    if head.startswith(b"\xff\xd8"):
        i = 2
        while i + 9 < len(head):
            if head[i] != 0xFF:
                break
            marker = head[i + 1]
            length = int.from_bytes(head[i + 2:i + 4], "big")
            if marker in (0xC0, 0xC1, 0xC2):
                return ("JPEG", int.from_bytes(head[i + 7:i + 9], "big"),
                        int.from_bytes(head[i + 5:i + 7], "big"))
            if length < 2:
                break
            i += 2 + length
        return ("JPEG", 0, 0)
    return None, 0, 0


def cover_quality_check(log=print):
    """Broken, tiny, huge or orphan covers. Look only."""
    cards = find_card()
    if not cards:
        log("No card found."); return []
    root, folders = cards[0]
    problems = []
    checked = 0
    for folder in folders:
        path = folder_path(root, folder)
        game_stems = {stem.lower()
                      for _f, _p, _n, stem in _iter_games(root, [folder])}
        images = os.path.join(path, "images")
        if not os.path.isdir(images):
            continue
        try:
            names = sorted(os.listdir(images), key=str.lower)
        except Exception:
            continue
        for name in names:
            full = os.path.join(images, name)
            stem, ext = os.path.splitext(name)
            if not os.path.isfile(full) or name.startswith("."):
                continue
            if ext.lower() not in (".png", ".jpg", ".jpeg"):
                continue
            checked += 1
            try:
                size = os.path.getsize(full)
            except Exception:
                continue
            fmt, width, height = _image_info(full)
            if fmt is None:
                problems.append(f"{folder}/{name}: not a real image file "
                                "(broken download?)")
            elif size < 2048:
                problems.append(f"{folder}/{name}: only {size} bytes, "
                                "probably a broken or empty cover")
            elif width and (width < 100 or height < 100):
                problems.append(f"{folder}/{name}: very small image "
                                f"({width}x{height}), will look blurry")
            if size > 2 * 1024 * 1024:
                problems.append(f"{folder}/{name}: {size // 1024 // 1024} MB, "
                                "much bigger than a cover needs to be")
            if stem.lower() not in game_stems:
                problems.append(f"{folder}/{name}: no game with this name "
                                "(orphan cover)")
    log(f"Covers checked: {checked}.")
    if problems:
        for problem in problems:
            log("  " + problem)
        log(f"{len(problems)} cover problems. Nothing was changed; "
            "Covers: All re-fetches missing covers.")
    else:
        log("All covers look healthy.")
    return problems


def game_file_check(log=print):
    """Zero-byte games, broken PS1 pairs, leftover temp files and
    odd file names. Look only."""
    cards = find_card()
    if not cards:
        log("No card found."); return []
    root, folders = cards[0]
    problems = []
    for folder in folders:
        path = folder_path(root, folder)
        real = os.path.basename(path)
        if real != folder:
            problems.append(f"folder is named {real!r} instead of "
                            f"{folder!r} (some launchers want lowercase)")
        try:
            names = sorted(os.listdir(path), key=str.lower)
        except Exception:
            continue
        lower = {n.lower() for n in names}
        for name in names:
            full = os.path.join(path, name)
            if not os.path.isfile(full) or name.startswith("."):
                continue
            stem, ext = os.path.splitext(name)
            if name.endswith(".part"):
                problems.append(f"{folder}/{name}: leftover temp file "
                                "from an interrupted copy")
                continue
            if ext.lower() not in SYSTEMS[folder][1]:
                continue
            try:
                if os.path.getsize(full) == 0:
                    problems.append(f"{folder}/{name}: empty file (0 bytes), "
                                    "this game cannot start")
            except Exception:
                continue
            if name != name.strip() or "  " in name:
                problems.append(f"{folder}/{name!r}: odd spaces in the name")
            if ext.lower() == ".cue" and (stem + ".bin").lower() not in lower:
                problems.append(f"{folder}/{name}: cue without its bin, "
                                "the PS1 game will not load")
            if ext.lower() == ".bin" and folder == "psx" \
                    and (stem + ".cue").lower() not in lower:
                problems.append(f"{folder}/{name}: bin without its cue, "
                                "the PS1 game may not load")
    if problems:
        for problem in problems:
            log("  " + problem)
        log(f"{len(problems)} game file problems. Nothing was changed.")
    else:
        log("All game files look healthy.")
    return problems


def repair_gamelists(log=print):
    """Rebuild every gamelist.xml from the games and covers that are
    really on the card. Valid metadata is kept; a corrupt gamelist
    is backed up first, never silently destroyed."""
    cards = find_card()
    if not cards:
        log("No card found."); return []
    root, folders = cards[0]
    repaired = []
    for folder in folders:
        path = folder_path(root, folder)
        try:
            os.listdir(path)
        except Exception as e:
            log(f"{folder}: folder could not be read ({e}), skipped - "
                "gamelist left untouched.")
            continue
        games = [name for _f, _p, name, _s in _iter_games(root, [folder])]
        before = os.path.join(path, "gamelist.xml")
        if not games and os.path.isfile(before):
            try:
                _copy_atomic(before, _unique_dest(before + ".bak"))
                log(f"{folder}: no games found; old gamelist backed up "
                    "before rebuilding.")
            except Exception:
                pass
        had = os.path.isfile(before)
        try:
            write_gamelist(path, games)
        except Exception as e:
            log(f"{folder}: repair failed ({e})")
            continue
        repaired.append(folder)
        log(f"{folder}: gamelist.xml {'rebuilt' if had else 'created'} "
            f"with {len(games)} games.")
    log("Gamelist repair done. Eject safely and check the library "
        "on your R36S.")
    return repaired


def cleanup_empty_folders(log=print, apply=False):
    """Empty folders inside system folders (and empty extra folders
    on the card). System folders themselves always stay."""
    cards = find_card()
    if not cards:
        log("No card found."); return []
    root, folders = cards[0]
    empty = []
    for folder in folders:
        path = folder_path(root, folder)
        # repeat: removing a deep empty folder can empty its parent
        changed = True
        while changed:
            changed = False
            for dirpath, dirs, files in os.walk(path, topdown=False):
                if os.path.normpath(dirpath) == os.path.normpath(path):
                    continue
                remaining = [d for d in dirs
                             if os.path.join(dirpath, d) not in empty]
                if not remaining and not files and dirpath not in empty:
                    empty.append(dirpath)
                    changed = True
    for extra in ("ports", "tools", "apk", "bios", "Music"):
        path = os.path.join(root, extra)
        if os.path.isdir(path) and not os.listdir(path):
            empty.append(path)
    if not empty:
        log("No empty folders found.")
        return []
    for path in empty:
        log(("removed empty folder: " if apply else "empty folder: ")
            + os.path.relpath(path, root))
        if apply:
            try:
                os.rmdir(path)
            except Exception as e:
                log(f"  could not remove: {e}")
    log(f"{len(empty)} empty folders " + ("removed." if apply
        else "found. This was a preview; use the confirm button to remove."))
    return empty


def _latest_backup():
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    try:
        names = [n for n in os.listdir(docs)
                 if n.startswith("Chief36S-")
                 and os.path.isdir(os.path.join(docs, n))]
    except Exception:
        return None
    if not names:
        return None
    return os.path.join(docs, max(names, key=lambda n: os.path.getmtime(
        os.path.join(docs, n))))


def verify_backup(log=print, backup_dir=None):
    """Compare the newest backup in Documents with the card:
    missing files and files whose content differs. Look only."""
    cards = find_card()
    if not cards:
        log("No card found."); return None
    root, _folders = cards[0]
    backup = backup_dir or _latest_backup()
    if not backup or not os.path.isdir(backup):
        log("No Chief36S backup found in Documents yet. "
            "Press Back Up Card 2 first.")
        return None
    manifest = os.path.join(backup, "chief36s-manifest.json")
    rel_files = []
    if os.path.isfile(manifest):
        try:
            with open(manifest, encoding="utf-8") as f:
                rel_files = [e["path"] for e in json.load(f).get("files", [])
                             if isinstance(e, dict) and e.get("path")]
        except Exception:
            rel_files = []
    if not rel_files:
        for dirpath, _dirs, files in os.walk(backup):
            for name in files:
                if name != "chief36s-manifest.json":
                    rel_files.append(os.path.relpath(
                        os.path.join(dirpath, name), backup))
    safe_files = []
    for rel in rel_files:
        norm = os.path.normpath(str(rel))
        if os.path.isabs(norm) or norm.startswith(".." + os.sep) or norm == "..":
            log(f"  ignoring unsafe path in backup manifest: {rel}")
            continue
        safe_files.append(norm)
    rel_files = safe_files
    missing, different, same = [], [], 0
    for rel in rel_files:
        backed = os.path.join(backup, rel)
        on_card = os.path.join(root, rel)
        if not os.path.isfile(on_card):
            missing.append(rel)
            continue
        try:
            if os.path.getsize(backed) != os.path.getsize(on_card) or \
                    _hash_file(backed) != _hash_file(on_card):
                different.append(rel)
            else:
                same += 1
        except Exception:
            different.append(rel)
    log(f"Backup checked: {backup}")
    log(f"  {same} files identical, {len(different)} different on the "
        f"card, {len(missing)} no longer on the card.")
    for rel in different[:20]:
        log(f"  different: {rel}")
    for rel in missing[:20]:
        log(f"  missing on card: {rel}")
    if different or missing:
        log("Different/missing usually just means you played or added "
            "games after the backup. Make a fresh backup to be safe.")
    else:
        log("Backup matches the card exactly.")
    return {"same": same, "different": different, "missing": missing}


def plan_restore_saves(backup_dir):
    """Preview restoring saves from a backup folder to the card.
    Returns [(backup_file, card_file, action)] where action is
    'copy', 'same' or 'replace' (existing card save is kept as .bak)."""
    cards = find_card()
    if not cards:
        raise ValueError("No card found.")
    root, _folders = cards[0]
    if not backup_dir or not os.path.isdir(backup_dir):
        raise ValueError("That backup folder does not exist.")
    plan = []
    for dirpath, _dirs, files in os.walk(backup_dir):
        for name in sorted(files, key=str.lower):
            if _save_stem(name) is None:
                continue
            src = os.path.join(dirpath, name)
            rel = os.path.relpath(src, backup_dir)
            dest = os.path.join(root, rel)
            if not os.path.isfile(dest):
                plan.append((src, dest, "copy"))
            else:
                try:
                    same = _hash_file(src) == _hash_file(dest)
                except Exception:
                    same = False
                plan.append((src, dest, "same" if same else "replace"))
    return plan


def restore_saves(backup_dir, log=print):
    """Restore saves from a backup. A different save already on the
    card is first kept as a .bak copy, never silently overwritten."""
    try:
        plan = plan_restore_saves(backup_dir)
    except ValueError as e:
        log(str(e)); return []
    done = []
    for src, dest, action in plan:
        if action == "same":
            log(f"already the same, skipped: {os.path.basename(dest)}")
            continue
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if action == "replace":
                kept = _unique_dest(dest + ".bak")
                _copy_atomic(dest, kept)
                log(f"kept current save as {os.path.basename(kept)}")
            _copy_atomic(src, dest)
            done.append(dest)
            log(f"restored: {os.path.relpath(dest, os.path.dirname(os.path.dirname(dest)))}")
        except Exception as e:
            log(f"Could not restore {os.path.basename(src)}: {e}")
    log(f"Restore done: {len(done)} saves restored.")
    return done



def wishlist_check(path, log=print):
    """Compare a wishlist text file (one game per line) with the
    card. Look only; downloads nothing."""
    cards = find_card()
    if not cards:
        log("No card found."); return None
    root, folders = cards[0]
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            wanted = [line.strip() for line in f
                      if line.strip() and not line.strip().startswith("#")]
    except Exception as e:
        log(f"Wishlist could not be read: {e}")
        return None
    have = {}
    for folder, _path, _name, stem in _iter_games(root, folders):
        have.setdefault(clean(stem), (folder, pretty_name(stem)))
    owned, missing = [], []
    for wish in wanted:
        key = clean(wish)
        hit = have.get(key)
        if hit is None and key:
            for game_key, value in have.items():
                if key in game_key or game_key in key:
                    hit = value
                    break
        (owned if hit else missing).append((wish, hit))
    log(f"Wishlist: {len(owned)} of {len(wanted)} already on the card.")
    for wish, hit in owned:
        log(f"  have it: {wish} ({hit[0]} - {hit[1]})")
    for wish, _hit in missing:
        log(f"  missing: {wish}")
    log("Nothing was changed or downloaded.")
    return {"owned": [w for w, _h in owned],
            "missing": [w for w, _h in missing]}


def storage_forecast(log=print):
    """How much room is left, in games you can still add."""
    import shutil
    cards = find_card()
    if not cards:
        log("No card found."); return None
    root, folders = cards[0]
    _total, _used, free = shutil.disk_usage(root)
    sizes = {}
    for folder, path, name, _stem in _iter_games(root, folders):
        sizes.setdefault(folder, []).append(_game_size(path, name))
    log(f"Free space: {free / 2**30:.2f} GB.")
    result = {"free_bytes": free}
    for folder in folders:
        games = sizes.get(folder, [])
        if games:
            avg = sum(games) / len(games)
            fits = int(free // avg) if avg else 0
            result[folder] = fits
            log(f"  {folder}: average game {avg / 1024**2:.0f} MB, "
                f"about {fits} more would fit.")
    log("Estimate only: one big PSP game can use as much as "
        "hundreds of NES games.")
    return result


# ---------- app cleanup via ADB ----------
KEEP_APPS = ("retroarch", "ppsspp", "installer", "thorium",
             "settings", "yasaburo", "files", "android", "google")
REMOVE_HINTS = ("2048", "anarch", "andors", "antimine", "frozenbubble",
                "luanti", "shattered", "tetris", "xeonjia", "flycast",
                "lemuroid", "mupen", "easyrpg", "droidify", "mitch",
                "moonlight", "newpipe", "syncthing", "vlc", "waterfox",
                "ppsspp2", "ppsspp_2")

def find_adb():
    """Find adb on PATH, or in Downloads/home (platform-tools unzip).
    The home walk is depth-limited and skips hidden/system folders so
    it can never crawl a whole disk."""
    import shutil
    adb = shutil.which("adb")
    if adb:
        return adb
    names = ("adb.exe", "adb") if sys.platform == "win32" else ("adb",)
    skip = {"AppData", "Library", ".cache", ".local", "node_modules"}
    for base in (os.path.expanduser("~/Downloads"), os.path.expanduser("~")):
        if not os.path.isdir(base):
            continue
        base_depth = base.rstrip(os.sep).count(os.sep)
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs
                       if not d.startswith(".") and d not in skip]
            if dirpath.rstrip(os.sep).count(os.sep) > base_depth + 3:
                dirs[:] = []
                continue
            for name in names:
                if name in files:
                    return os.path.join(dirpath, name)
    return None


def _adb_run(adb, args, timeout=30):
    """Run adb with a timeout: a hung adb must never freeze the tool.
    Returns the CompletedProcess, or None on timeout/failure."""
    import subprocess
    try:
        return subprocess.run([adb] + args, capture_output=True,
                              text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    except Exception:
        return None


def _adb_device_state(adb):
    """Parse `adb devices`: returns (ready_serials, other_states)."""
    result = _adb_run(adb, ["devices"], timeout=15)
    if result is None:
        return [], ["timeout"]
    ready, other = [], []
    for line in result.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            if parts[1] == "device":
                ready.append(parts[0])
            else:
                other.append(parts[1])
    return ready, other


def adb_ready(log=print):
    """Return the adb path when exactly one R36S is connected and
    authorized, else None with a helpful message."""
    adb = find_adb()
    if not adb:
        log("adb not found. Download platform-tools from Google,")
        log("unzip it into Downloads and press again.")
        return None
    ready, other = _adb_device_state(adb)
    if len(ready) > 1:
        log("More than one Android device is connected. Unplug the "
            "others so only the R36S stays, then try again.")
        return None
    if not ready:
        if "unauthorized" in other:
            log("The R36S has not allowed this computer yet. "
                "Tap Allow on the R36S screen, then try again.")
        elif "offline" in other:
            log("The R36S shows as offline. Unplug the cable, plug it "
                "back into the right port, and try again.")
        elif "timeout" in other:
            log("adb did not answer in time. Unplug the cable and "
                "try again.")
        else:
            log("No R36S via ADB. Check: USB cable in the right port,")
            log("andr36oid tab > USB > Connect to a computer ON,")
            log("USB debugging on and Allow on the screen.")
        return None
    return adb


def list_apps_adb(log=print):
    """Fetch all user-installed apps via ADB."""
    adb = adb_ready(log)
    if not adb:
        return []
    result = _adb_run(adb, ["shell", "pm", "list", "packages", "-3"],
                      timeout=30)
    if result is None:
        log("Loading apps timed out. Check the cable and try again.")
        return []
    return sorted(line.replace("package:", "").strip()
                  for line in result.stdout.splitlines() if line.strip())


def uninstall_selected(packages, log=print):
    adb = adb_ready(log)
    if not adb:
        return
    removed = 0
    for pkg in packages:
        # never uninstall protected apps, even if asked
        low = pkg.lower()
        if any(k in low for k in KEEP_APPS) and "ppsspp2" not in low:
            log(f"kept (protected): {pkg}")
            continue
        result = _adb_run(adb, ["uninstall", pkg], timeout=60)
        if result is None:
            log(f"removing {pkg} timed out")
            continue
        out = (result.stdout or result.stderr).strip()
        log(f"removed: {pkg} {out}")
        if "Success" in out:
            removed += 1
    log(f"Done: {removed} of {len(packages)} apps removed.")


def adb_screenshot(log=print):
    import subprocess, datetime
    adb = adb_ready(log)
    if not adb:
        return
    name = "r36s-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + ".png"
    dest = _unique_dest(os.path.join(os.path.expanduser("~/Pictures"), name))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    try:
        with open(dest, "wb") as f:
            r = subprocess.run([adb, "exec-out", "screencap", "-p"],
                               stdout=f, stderr=subprocess.PIPE, timeout=30)
    except subprocess.TimeoutExpired:
        r = None
    if r is not None and r.returncode == 0 and os.path.getsize(dest) > 1000:
        log(f"Screenshot saved: {dest}")
    else:
        try:
            os.remove(dest)  # never leave a broken half screenshot
        except Exception:
            pass
        detail = r.stderr.decode(errors="ignore").strip() if r else "timed out"
        log(f"Screenshot failed: {detail}")


def adb_record(log=print, seconds=15):
    import datetime
    adb = adb_ready(log)
    if not adb:
        return
    seconds = max(1, min(int(seconds), 180))
    log(f"Recording {seconds} seconds, play now...")
    if _adb_run(adb, ["shell", "screenrecord", "--time-limit",
                      str(seconds), "/sdcard/chief36s-recording.mp4"],
                timeout=seconds + 30) is None:
        log("Recording timed out.")
        return
    name = "r36s-recording-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + ".mp4"
    dest = _unique_dest(os.path.join(os.path.expanduser("~/Videos"), name))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    result = _adb_run(adb, ["pull", "/sdcard/chief36s-recording.mp4", dest],
                      timeout=180)
    if result is not None and result.returncode == 0:
        log(f"Video saved: {dest}")
    else:
        detail = result.stderr.strip() if result else "timed out"
        log(f"Video failed: {detail}")


def adb_install_apk(path, log=print):
    adb = adb_ready(log)
    if not adb or not path:
        return
    log(f"Installing: {os.path.basename(path)}")
    result = _adb_run(adb, ["install", "-r", path], timeout=300)
    if result is None:
        log("Install timed out.")
        return
    log((result.stdout or result.stderr).strip())


def adb_send_file(path, log=print):
    adb = adb_ready(log)
    if not adb or not path:
        return
    ext = os.path.splitext(path)[1].lower()
    folder = "/sdcard/Pictures/" if ext in (".png", ".jpg", ".jpeg") else "/sdcard/Download/"
    result = _adb_run(adb, ["push", path, folder], timeout=300)
    if result is not None and result.returncode == 0:
        log(f"Sent to {folder}: {os.path.basename(path)}")
    else:
        detail = result.stderr.strip() if result else "timed out"
        log(f"Sending failed: {detail}")


def adb_info(log=print):
    adb = adb_ready(log)
    if not adb:
        return
    for label, cmd in (
        ("Model", ["shell", "getprop", "ro.product.model"]),
        ("Android", ["shell", "getprop", "ro.build.version.release"]),
        ("Battery", ["shell", "dumpsys", "battery"]),
        ("Storage", ["shell", "df", "-h", "/sdcard"]),
    ):
        result = _adb_run(adb, cmd, timeout=20)
        out = result.stdout.strip() if result else "(timed out)"
        if label == "Battery":
            out = "\n".join(l.strip() for l in out.splitlines()
                            if any(k in l for k in ("level", "status", "temperature")))
        log(f"{label}: {out}")


def adb_errors(log=print):
    adb = adb_ready(log)
    if not adb:
        return
    result = _adb_run(adb, ["logcat", "-d", "-t", "300", "*:E"], timeout=30)
    if result is None:
        log("Reading errors timed out.")
        return
    lines = [l for l in result.stdout.splitlines() if l.strip()][-30:]
    log("Latest errors on the R36S:")
    for line in lines or ["no errors found"]:
        log(line)


def adb_reboot(log=print):
    adb = adb_ready(log)
    if not adb:
        return
    if _adb_run(adb, ["reboot"], timeout=20) is None:
        log("Restart command timed out.")
        return
    log("R36S is restarting.")

# ---------- Chief36S Tools UI ----------



def run_boxarts(only=None, log=print):
    cards = find_card()
    if not cards:
        log("No card found. Insert card 2 into your computer and try again.")
        return
    root, folders = cards[0]
    log(f"Card: {root}  folders: {', '.join(folders)}")
    todo = [only] if only else folders
    total_done = total_missed = 0
    report = []
    for folder in todo:
        if folder not in SYSTEMS:
            continue
        try:
            done, missed = process_folder(root, folder)
        except Exception as e:
            log(f"{folder}: error - {e}")
            continue
        total_done += len(done); total_missed += len(missed)
        report.append(f"{folder}: {len(done)} with cover, {len(missed)} without")
        for g in missed:
            report.append("  no cover: " + g)
    with open(os.path.join(root, "boxarts-report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(report))
    log(f"Done: {total_done} with cover, {total_missed} without. No duplicates.")
    log("Eject the card safely and test on the R36S.")

def main_ui():
    """Sidebar UI, following Apple HIG principles as design guidance:
    sidebar navigation with at most two levels and the current location
    always visible, clear hierarchy, readable type, strong contrast,
    every control labeled, feedback inside the interface, destructive
    actions clearly marked, consistent title-case button labels."""
    import tkinter as tk
    from tkinter import ttk, scrolledtext, filedialog, messagebox, simpledialog

    # Color tokens. Dark: secondary text #b8a9dd on #100b1d is about
    # 8:1 contrast. Light: #5b4a7a on #f4f0fb is about 7:1. The accent
    # (purple/blue/green) drives highlights, buttons and progress;
    # the purple Chief cloud keeps its identity in both themes.
    FONT = "Segoe UI"
    ACCENTS = {
        "dark": {"purple": ("#9B5CE8", "#c9a7ff"),
                 "blue": ("#3b82f6", "#93c5fd"),
                 "green": ("#1faa59", "#86efac")},
        "light": {"purple": ("#7c3aed", "#6d28c9"),
                  "blue": ("#2563eb", "#1d4ed8"),
                  "green": ("#15803d", "#166534")},
    }
    THEMES = {
        "dark": {"BG": "#100b1d", "SIDEBAR": "#17102b", "PANEL": "#1b1430",
                 "CARD": "#241a42", "CARD_HOVER": "#32215c",
                 "TEXT": "#ffffff", "MUTED": "#b8a9dd",
                 "GREEN": "#3ddc84", "RED": "#ff8fa0",
                 "BORDER": "#3a2a66", "STAR": "#ffd166"},
        "light": {"BG": "#f4f0fb", "SIDEBAR": "#ece4fa", "PANEL": "#ffffff",
                  "CARD": "#fbf9ff", "CARD_HOVER": "#e7ddf9",
                  "TEXT": "#1d1430", "MUTED": "#5b4a7a",
                  "GREEN": "#0f7a3d", "RED": "#c81e3a",
                  "BORDER": "#cbbce8", "STAR": "#b7791f"},
    }

    initial_config = load_config()
    favorites = set(initial_config["favorites"]) if initial_config else set()
    settings = dict(initial_config["settings"]) if initial_config else dict(DEFAULT_SETTINGS)
    appearance = dict(initial_config["appearance"]) if initial_config \
        else dict(DEFAULT_APPEARANCE)
    recent = list(initial_config["recent"]) if initial_config else []

    def palette():
        colors = dict(THEMES[appearance["theme"]])
        accent, light = ACCENTS[appearance["theme"]][appearance["accent"]]
        colors["PURPLE"] = accent
        colors["LIGHT"] = light
        return colors

    _pal = palette()
    BG = _pal["BG"]; SIDEBAR = _pal["SIDEBAR"]; PANEL = _pal["PANEL"]
    CARD = _pal["CARD"]; CARD_HOVER = _pal["CARD_HOVER"]
    PURPLE = _pal["PURPLE"]; LIGHT = _pal["LIGHT"]
    TEXT = _pal["TEXT"]; MUTED = _pal["MUTED"]; GREEN = _pal["GREEN"]
    RED = _pal["RED"]; BORDER = _pal["BORDER"]; STAR = _pal["STAR"]

    root = tk.Tk()
    root.title("Chief36S Tools")
    running = {"busy": False}
    saved_window = initial_config["window"] if initial_config else ""
    match = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)?([+-]\d+)?", saved_window)
    if match:
        width, height = int(match.group(1)), int(match.group(2))
        x = int(match.group(3)) if match.group(3) else 60
        y = int(match.group(4)) if match.group(4) else 40
        # clamp to the visible screen: a saved position on a monitor
        # that is no longer connected must not hide the window
        x = max(-width + 160, min(x, root.winfo_screenwidth() - 160))
        y = max(0, min(y, root.winfo_screenheight() - 120))
        root.geometry(f"{width}x{height}{x:+d}{y:+d}")
    else:
        root.geometry("1120x920")
    root.minsize(940, 720)

    def on_close():
        if running.get("busy"):
            if not messagebox.askyesno(
                    "Task still running",
                    "A tool is still working. Closing now can leave "
                    "files half-copied. Close anyway?", parent=root):
                return
        try:
            update_config(window=root.geometry())
        except Exception:
            pass
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", on_close)
    root.configure(bg=BG)
    # no default highlight borders (they show as white boxes on Linux)
    for widget_class in ("Button", "Checkbutton", "Entry", "Listbox",
                         "Canvas", "Frame", "Label"):
        root.option_add(f"*{widget_class}.highlightThickness", 0)

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TCombobox", fieldbackground=CARD, background=CARD,
                    foreground=TEXT, arrowcolor=LIGHT, padding=8)
    style.configure("Vertical.TScrollbar", background=CARD, troughcolor=BG,
                    arrowcolor=LIGHT, borderwidth=0)
    style.configure("TProgressbar", background=PURPLE, troughcolor=PANEL,
                    borderwidth=0)

    # ---------- layout: sidebar | main ----------
    sidebar_outer = tk.Frame(root, bg=SIDEBAR, width=232)
    sidebar_outer.pack(side="left", fill="y")
    sidebar_outer.pack_propagate(False)
    sidebar_canvas = tk.Canvas(sidebar_outer, bg=SIDEBAR,
                               highlightthickness=0, width=232)
    sidebar_scroll = ttk.Scrollbar(sidebar_outer, orient="vertical",
                                   command=sidebar_canvas.yview)
    sidebar_canvas.configure(yscrollcommand=sidebar_scroll.set)
    sidebar_canvas.pack(side="left", fill="both", expand=True)
    sidebar_scroll.pack(side="right", fill="y")
    sidebar = tk.Frame(sidebar_canvas, bg=SIDEBAR, width=214)
    sidebar_canvas.create_window((0, 0), window=sidebar,
                                 anchor="nw", width=214)
    sidebar.bind("<Configure>", lambda _e: sidebar_canvas.configure(
        scrollregion=sidebar_canvas.bbox("all")))
    main = tk.Frame(root, bg=BG)
    main.pack(side="left", fill="both", expand=True)

    # Sidebar header: Chief cloud identity
    brand = tk.Frame(sidebar, bg=SIDEBAR)
    brand.pack(fill="x", padx=20, pady=(22, 4))
    cloud = tk.Canvas(brand, width=64, height=48, bg=SIDEBAR, highlightthickness=0)
    cloud.pack(anchor="w")
    cloud.create_oval(6, 20, 42, 46, fill=PURPLE, outline="")
    cloud.create_oval(24, 6, 58, 44, fill=PURPLE, outline="")
    cloud.create_oval(40, 22, 62, 46, fill=PURPLE, outline="")
    cloud.create_oval(26, 27, 33, 36, fill="white", outline="")
    cloud.create_oval(41, 27, 48, 36, fill="white", outline="")
    tk.Label(brand, text="Chief36S Tools", bg=SIDEBAR, fg=TEXT,
             font=(FONT, 17, "bold")).pack(anchor="w", pady=(8, 0))
    tk.Label(brand, text="Everything for your R36S", bg=SIDEBAR, fg=MUTED,
             font=(FONT, 10)).pack(anchor="w", pady=(0, 14))

    tk.Label(sidebar, text="LIBRARY", bg=SIDEBAR, fg=MUTED,
             font=(FONT, 9, "bold")).pack(anchor="w", padx=20, pady=(6, 6))

    GROUPS = ["All Tools", "Favorites", "Recently Used", "Games",
              "Covers & Names", "Card",
              "Extra Tools", "dArkOS", "R36S via Cable (ADB)"]
    group_icons = {"All Tools": "▦", "Favorites": "★", "Recently Used": "◷",
                   "Games": "◎",
                   "Covers & Names": "▣", "Card": "▤", "Extra Tools": "✦",
                   "dArkOS": "◐", "R36S via Cable (ADB)": "⇪"}
    # Which OS each sidebar group belongs to. Groups for the other OS
    # are hidden, so you only ever see tools that work on your system.
    group_os = {"All Tools": "both", "Favorites": "both",
                "Recently Used": "both", "Games": "both",
                "Covers & Names": "both", "Card": "both",
                "Extra Tools": "both", "dArkOS": "darkos",
                "R36S via Cable (ADB)": "andr36oid"}
    current_os = {"name": "andr36oid"}  # replaced by config/setup below
    sidebar_buttons = {}
    sidebar_anchor = {}    # widget the group buttons pack before
    sections = {}          # group name -> (container, grid, os tag)
    current_group = {"name": "All Tools"}
    empty_favorites = None  # built with the content area below
    empty_recent = None
    empty_search = None
    stats_var = None        # header stats line, built below
    tool_commands = {}      # title -> command (command palette + recent)
    tool_meta = {}          # title -> (group, os tag, description)
    card_buttons = {}       # title -> main button (list-view wrap)

    def os_matches(tag):
        return tag == "both" or tag == current_os["name"]

    def refresh_visibility():
        """One place that applies group + OS + search + favorites filters
        together. Visible cards are re-gridded 3 per row so hidden tools
        and hidden sections never leave empty gaps. Sidebar buttons show
        how many tools each group has for the current OS."""
        query = search_var.get().strip().lower()
        for container, _grid, _tag in sections.values():
            container.pack_forget()
        if empty_favorites is not None:
            empty_favorites.pack_forget()
        if empty_recent is not None:
            empty_recent.pack_forget()
        if empty_search is not None:
            empty_search.pack_forget()
        any_visible = False
        visible_count = 0
        for group_name, (container, grid, tag) in sections.items():
            if current_group["name"] in ("All Tools", "Favorites",
                                         "Recently Used"):
                group_ok = True
            else:
                group_ok = group_name == current_group["name"]
            visible = []
            for btn, text, card_tag, card_group, title in all_cards:
                if card_group != group_name:
                    continue
                fav_ok = (current_group["name"] != "Favorites"
                          or title in favorites)
                recent_ok = (current_group["name"] != "Recently Used"
                             or title in recent)
                if fav_ok and recent_ok and os_matches(card_tag) \
                        and (not query or query in text.lower()):
                    visible.append((btn, title))
                else:
                    btn.grid_remove()
            if current_group["name"] == "Recently Used":
                visible.sort(key=lambda item: recent.index(item[1]))
            elif appearance["sort"] == "az" \
                    and current_group["name"] == "All Tools":
                visible.sort(key=lambda item: item[1].lower())
            list_view = appearance["view"] == "list"
            for c in range(3):
                grid.columnconfigure(c, weight=1 if (not list_view or c == 0)
                                     else 0,
                                     uniform="cards" if not list_view else "")
            for i, (btn, _title) in enumerate(visible):
                if list_view:
                    btn.grid(row=i, column=0, sticky="nsew", padx=5, pady=3)
                else:
                    btn.grid(row=i // 3, column=i % 3, sticky="nsew",
                             padx=5, pady=5)
            if group_ok and os_matches(tag):
                visible_count += len(visible)
            if group_ok and os_matches(tag) and visible:
                container.pack(fill="x")
                any_visible = True
        if current_group["name"] == "Favorites" and not any_visible \
                and empty_favorites is not None:
            empty_favorites.pack(fill="x", pady=24)
        if current_group["name"] == "Recently Used" and not any_visible \
                and empty_recent is not None:
            empty_recent.pack(fill="x", pady=24)
        if query and not any_visible and empty_search is not None:
            empty_search.pack(fill="x", pady=24)
        if stats_var is not None:
            stats_var.set(
                f"{OS_LABELS[current_os['name']]} · {visible_count} tools shown"
                f" · {len(favorites)} favorites · {appearance['theme']} theme"
                f" · {appearance['accent']} accent · {appearance['view']} view")
        # sidebar counts for the current OS
        for group_name in GROUPS:
            if group_name == "All Tools":
                count = sum(1 for _b, _t, tag, _g, _title in all_cards
                            if os_matches(tag))
            elif group_name == "Favorites":
                count = sum(1 for _b, _t, tag, _g, title in all_cards
                            if os_matches(tag) and title in favorites)
            elif group_name == "Recently Used":
                count = sum(1 for _b, _t, tag, _g, title in all_cards
                            if os_matches(tag) and title in recent)
            else:
                count = sum(1 for _b, _t, tag, g, _title in all_cards
                            if g == group_name and os_matches(tag))
            display = {"R36S via Cable (ADB)": "R36S via Cable"}.get(
                group_name, group_name)
            sidebar_buttons[group_name].configure(
                text=f"{group_icons[group_name]}  {display} ({count})")
        anchor = sidebar_anchor.get("os")
        for group_name in GROUPS:
            sidebar_buttons[group_name].pack_forget()
        for group_name in GROUPS:
            if os_matches(group_os[group_name]):
                if anchor is not None:
                    sidebar_buttons[group_name].pack(
                        fill="x", padx=10, pady=2, before=anchor)
                else:
                    sidebar_buttons[group_name].pack(fill="x", padx=10, pady=2)

    def show_group(name):
        current_group["name"] = name
        for group_name, btn in sidebar_buttons.items():
            selected = group_name == name
            btn.configure(bg=PURPLE if selected else SIDEBAR,
                          fg="white" if selected else TEXT,
                          activebackground=PURPLE if selected else CARD_HOVER)
        refresh_visibility()
        canvas.yview_moveto(0)

    for name in GROUPS:
        btn = tk.Button(sidebar, text=f"{group_icons[name]}   {name}",
                        command=lambda n=name: show_group(n),
                        bg=SIDEBAR, fg=TEXT, anchor="w", justify="left",
                        activebackground=CARD_HOVER, activeforeground="white",
                        borderwidth=0, cursor="hand2",
                        font=(FONT, 11), padx=12, pady=11)
        btn.pack(fill="x", padx=10, pady=2)
        sidebar_buttons[name] = btn

    # Your OS: switch any time, tools re-filter instantly
    os_label = tk.Label(sidebar, text="YOUR OS", bg=SIDEBAR, fg=MUTED,
                        font=(FONT, 9, "bold"))
    os_label.pack(anchor="w", padx=20, pady=(18, 6))
    sidebar_anchor["os"] = os_label
    os_buttons = {}

    def apply_os(name, save=True):
        current_os["name"] = name
        if save:
            save_config(name)
        for os_name, btn in os_buttons.items():
            selected = os_name == name
            btn.configure(bg=PURPLE if selected else CARD,
                          fg="white" if selected else TEXT,
                          activebackground=PURPLE if selected else CARD_HOVER)
        # if the open group belongs to the other OS, fall back to All Tools
        if not os_matches(group_os[current_group["name"]]):
            show_group("All Tools")
        else:
            refresh_visibility()

    for os_name in OS_OPTIONS:
        btn = tk.Button(sidebar, text=OS_LABELS[os_name],
                        command=lambda n=os_name: apply_os(n),
                        bg=CARD, fg=TEXT, anchor="w", justify="left",
                        activebackground=CARD_HOVER, activeforeground="white",
                        borderwidth=0, cursor="hand2",
                        font=(FONT, 12, "bold"), padx=16, pady=11)
        btn.pack(fill="x", padx=12, pady=2)
        os_buttons[os_name] = btn

    def reset_setup():
        if running.get("busy"):
            log("Please wait, a task is already running.")
            return
        clear_config()
        show_setup()

    tk.Label(sidebar, text="SETTINGS", bg=SIDEBAR, fg=MUTED,
             font=(FONT, 9, "bold")).pack(anchor="w", padx=20, pady=(16, 6))
    confirm_var = tk.BooleanVar(value=settings["confirm_destructive"])
    autosave_var = tk.BooleanVar(value=settings["log_autosave"])

    def save_settings():
        settings["confirm_destructive"] = bool(confirm_var.get())
        settings["log_autosave"] = bool(autosave_var.get())
        update_config(settings=settings)
        log("Settings saved.")

    for text, var in (("Confirm removals", confirm_var),
                      ("Auto-save log", autosave_var)):
        tk.Checkbutton(sidebar, text=text, variable=var, command=save_settings,
                       bg=SIDEBAR, fg=TEXT, selectcolor=CARD,
                       activebackground=SIDEBAR, activeforeground="white",
                       font=(FONT, 10), anchor="w", cursor="hand2").pack(
                           fill="x", padx=16, pady=2)

    tk.Button(sidebar, text="Reset Setup", command=reset_setup,
              bg=SIDEBAR, fg=MUTED, anchor="w", justify="left",
              activebackground=CARD_HOVER, activeforeground="white",
              borderwidth=0, cursor="hand2", font=(FONT, 11),
              padx=16, pady=8).pack(fill="x", padx=12, pady=(10, 2))
    tk.Label(sidebar, text="Ctrl+K command palette · Ctrl+F search\n"
                           "Ctrl+L clear log · Ctrl+1-9 groups\n"
                           "Esc clear search",
             bg=SIDEBAR, fg=MUTED, font=(FONT, 9), justify="left").pack(
                 side="bottom", anchor="w", padx=20, pady=(0, 4))
    tk.Label(sidebar, text=f"Made by Chief · v{VERSION}", bg=SIDEBAR,
             fg=MUTED, font=(FONT, 10)).pack(side="bottom", anchor="w",
                                              padx=20, pady=(0, 18))

    # ---------- main header ----------
    header = tk.Frame(main, bg=BG)
    header.pack(fill="x", padx=28, pady=(22, 2))
    tk.Label(header, text="Tools", bg=BG, fg=TEXT,
             font=(FONT, 24, "bold")).pack(side="left")
    status_var = tk.StringVar(value="● Ready")
    status_label = tk.Label(header, textvariable=status_var, bg=BG, fg=GREEN,
                            font=(FONT, 12, "bold"))
    status_label.pack(side="right")
    progress = ttk.Progressbar(header, mode="indeterminate", length=180)
    stats_var = tk.StringVar(value="Insert card 2 into your computer, or "
                                   "connect the R36S with a USB cable.")
    tk.Label(main, textvariable=stats_var, bg=BG, fg=MUTED,
             font=(FONT, 11)).pack(anchor="w", padx=28, pady=(0, 4))

    # Appearance controls: theme, accent, view, sort. All apply
    # instantly (no restart) and persist in the config file.
    appearance_buttons = {}

    def _segment(parent, label, options, key, on_pick):
        tk.Label(parent, text=label, bg=BG, fg=MUTED,
                 font=(FONT, 10, "bold")).pack(side="left", padx=(0, 6))
        buttons = {}
        for value, text in options:
            btn = tk.Button(parent, text=text,
                            command=lambda v=value: on_pick(v),
                            bg=CARD, fg=TEXT, borderwidth=0, cursor="hand2",
                            activebackground=CARD_HOVER,
                            activeforeground=TEXT, font=(FONT, 10, "bold"),
                            padx=12, pady=6)
            btn.pack(side="left", padx=2)
            buttons[value] = btn
        appearance_buttons[key] = buttons
        tk.Label(parent, text="", bg=BG).pack(side="left", padx=6)

    def _mark_appearance():
        for key, buttons in appearance_buttons.items():
            for value, btn in buttons.items():
                selected = appearance[key] == value
                btn.configure(bg=PURPLE if selected else CARD,
                              fg="white" if selected else TEXT,
                              activebackground=PURPLE if selected
                              else CARD_HOVER)

    def save_appearance():
        update_config(appearance=dict(appearance))

    def set_theme(value):
        appearance["theme"] = value
        save_appearance()
        apply_palette()

    def set_accent(value):
        appearance["accent"] = value
        save_appearance()
        apply_palette()

    def set_view(value):
        appearance["view"] = value
        save_appearance()
        for btn in card_buttons.values():
            btn.configure(wraplength=760 if value == "list" else 220)
        _mark_appearance()
        refresh_visibility()

    def set_sort(value):
        appearance["sort"] = value
        save_appearance()
        _mark_appearance()
        refresh_visibility()

    appearance_row = tk.Frame(main, bg=BG)
    appearance_row.pack(fill="x", padx=28, pady=(2, 0))
    _segment(appearance_row, "Theme",
             (("dark", "Dark"), ("light", "Light")), "theme", set_theme)
    _segment(appearance_row, "Accent",
             (("purple", "Purple"), ("blue", "Blue"), ("green", "Green")),
             "accent", set_accent)
    appearance_row2 = tk.Frame(main, bg=BG)
    appearance_row2.pack(fill="x", padx=28, pady=(0, 6))
    _segment(appearance_row2, "View",
             (("grid", "Grid"), ("list", "List")), "view", set_view)
    _segment(appearance_row2, "Sort",
             (("default", "Default"), ("az", "A-Z")), "sort", set_sort)
    _mark_appearance()

    # Toast: small temporary banner when a tool finishes. Never blocks.
    toast_label = tk.Label(root, text="", bg=PURPLE, fg="white",
                           font=(FONT, 11, "bold"), padx=18, pady=10)
    toast_state = {"after": None}

    def show_toast(text, ok=True):
        def _show():
            toast_label.configure(text=text, bg=PURPLE if ok else RED,
                                  fg="white")
            toast_label.place(relx=0.5, rely=0.015, anchor="n")
            toast_label.lift()
            if toast_state["after"]:
                root.after_cancel(toast_state["after"])
            toast_state["after"] = root.after(
                2600, toast_label.place_forget)
        root.after(0, _show)

    def apply_palette():
        """Re-color every widget instantly for the new theme/accent by
        remapping the old palette values to the new ones, then update
        the token variables so new windows (setup, palette, tooltips)
        use the new colors too."""
        nonlocal BG, SIDEBAR, PANEL, CARD, CARD_HOVER, PURPLE, LIGHT
        nonlocal TEXT, MUTED, GREEN, RED, BORDER, STAR
        old = {"BG": BG, "SIDEBAR": SIDEBAR, "PANEL": PANEL, "CARD": CARD,
               "CARD_HOVER": CARD_HOVER, "PURPLE": PURPLE, "LIGHT": LIGHT,
               "TEXT": TEXT, "MUTED": MUTED, "GREEN": GREEN, "RED": RED,
               "BORDER": BORDER, "STAR": STAR}
        new = palette()
        remap = {}
        for key, value in old.items():
            # white text on accent stays white in both themes; only
            # remap a value once so collisions cannot flip colors
            remap.setdefault(value.lower(), new[key])
        BG = new["BG"]; SIDEBAR = new["SIDEBAR"]; PANEL = new["PANEL"]
        CARD = new["CARD"]; CARD_HOVER = new["CARD_HOVER"]
        PURPLE = new["PURPLE"]; LIGHT = new["LIGHT"]; TEXT = new["TEXT"]
        MUTED = new["MUTED"]; GREEN = new["GREEN"]; RED = new["RED"]
        BORDER = new["BORDER"]; STAR = new["STAR"]
        root.configure(bg=BG)
        style.configure("TCombobox", fieldbackground=CARD, background=CARD,
                        foreground=TEXT, arrowcolor=LIGHT)
        style.configure("Vertical.TScrollbar", background=CARD,
                        troughcolor=BG, arrowcolor=LIGHT)
        style.configure("TProgressbar", background=PURPLE, troughcolor=PANEL)
        log_box.tag_configure("error", foreground=RED)
        log_box.tag_configure("success", foreground=GREEN)
        log_box.tag_configure("time", foreground=MUTED)
        options = ("bg", "fg", "activebackground", "activeforeground",
                   "selectcolor", "insertbackground", "highlightbackground",
                   "troughcolor", "disabledforeground")
        def walk(widget):
            for option in options:
                try:
                    value = str(widget.cget(option)).lower()
                except Exception:
                    continue
                if value in remap:
                    try:
                        widget.configure(**{option: remap[value]})
                    except Exception:
                        pass
            if isinstance(widget, tk.Canvas):
                for item in widget.find_all():
                    for option in ("fill", "outline"):
                        try:
                            value = str(widget.itemcget(item, option)).lower()
                        except Exception:
                            continue
                        if value in remap:
                            try:
                                widget.itemconfigure(item, **{option: remap[value]})
                            except Exception:
                                pass
            for child in widget.winfo_children():
                walk(child)
        # white text sitting on the accent color must stay white in
        # both themes (the generic remap turns it into body text)
        accent_widgets = []
        def collect(widget):
            try:
                if str(widget.cget("bg")).lower() == old["PURPLE"].lower() \
                        and str(widget.cget("fg")).lower() in ("white", "#ffffff"):
                    accent_widgets.append(widget)
            except Exception:
                pass
            for child in widget.winfo_children():
                collect(child)
        collect(root)
        walk(root)
        for widget in accent_widgets:
            try:
                widget.configure(fg="white")
            except Exception:
                pass
        for eye in cloud.find_all()[3:]:
            cloud.itemconfigure(eye, fill="white")
        # selection states use the accent; re-mark them explicitly
        show_group(current_group["name"])
        apply_os(current_os["name"], save=False)
        _mark_appearance()
        toast_label.configure(bg=PURPLE, fg="white")

    # ---------- search ----------
    search_row = tk.Frame(main, bg=BG)
    search_row.pack(fill="x", padx=28, pady=(2, 4))
    tk.Label(search_row, text="Search Tools:", bg=BG, fg=MUTED,
             font=(FONT, 11)).pack(side="left", padx=(0, 10))
    search_var = tk.StringVar()
    search_entry = tk.Entry(search_row, textvariable=search_var, bg=CARD, fg=TEXT,
                            insertbackground=TEXT, borderwidth=0, font=(FONT, 12))
    search_entry.pack(side="left", fill="x", expand=True, ipady=8)
    all_cards = []  # (widget, search text, os tag, group name)
    search_var.trace_add("write", lambda *_: refresh_visibility())

    # ---------- log panel ----------
    log_frame = tk.Frame(main, bg=PANEL, highlightbackground=BORDER,
                         highlightthickness=1)
    log_frame.pack(side="bottom", fill="x", padx=28, pady=(8, 22))
    log_head = tk.Frame(log_frame, bg=PANEL)
    log_head.pack(fill="x", padx=16, pady=(10, 0))
    tk.Label(log_head, text="Log", bg=PANEL, fg=LIGHT,
             font=(FONT, 12, "bold")).pack(side="left")
    log_box = scrolledtext.ScrolledText(log_frame, height=10, bg=PANEL, fg=TEXT,
                                        font=("Consolas", 10), borderwidth=0,
                                        insertbackground=TEXT)
    log_box.pack(fill="both", expand=True, padx=16, pady=(4, 12))

    log_box.tag_configure("error", foreground=RED)
    log_box.tag_configure("success", foreground=GREEN)
    log_box.tag_configure("time", foreground=MUTED)

    def _log_tag(text):
        low = text.lower()
        if any(k in low for k in ("error", "failed", "no card found",
                                  "not found", "could not", "no game found",
                                  "no save states", "nothing selected",
                                  "please wait")):
            return "error"
        if any(k in low for k in ("done", "saved", "ready", "backed up",
                                  "copied", "removed", "perfect",
                                  "all games have", "settings saved",
                                  "system set", "opened:", "found ",
                                  "is ready", "complete", "success")):
            return "success"
        return None

    def log(*args):
        import datetime
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        text = " ".join(str(a) for a in args)
        if running.get("busy") and _log_tag(text) == "error":
            running["saw_error"] = True
        def _write():
            log_box.insert("end", f"[{stamp}] ", "time")
            tag = _log_tag(text)
            log_box.insert("end", text + "\n", tag or ())
            # keep the log bounded: thousands of lines freeze the UI
            lines = int(log_box.index("end-1c").split(".")[0])
            if lines > 3000:
                log_box.delete("1.0", f"{lines - 2000}.0")
            log_box.see("end")
            if settings.get("log_autosave"):
                try:
                    docs = os.path.join(os.path.expanduser("~"), "Documents")
                    os.makedirs(docs, exist_ok=True)
                    with open(os.path.join(docs, "chief36s-log.txt"), "a",
                              encoding="utf-8") as f:
                        f.write(f"[{stamp}] {text}\n")
                except Exception:
                    pass
        try:
            root.after(0, _write)
        except Exception:
            pass  # window already closed; the tool thread finishes quietly

    def clear_log():
        log_box.delete("1.0", "end")

    def copy_log():
        root.clipboard_clear()
        root.clipboard_append(log_box.get("1.0", "end"))
        log("Log copied.")

    for label, command in (("Copy Log", copy_log), ("Clear Log", clear_log)):
        tk.Button(log_head, text=label, command=command, bg=CARD, fg=TEXT,
                  activebackground=CARD_HOVER, activeforeground=TEXT, borderwidth=0,
                  font=(FONT, 10), padx=14, pady=5, cursor="hand2").pack(
                      side="right", padx=(8, 0))

    import builtins
    builtins.print = lambda *a, **k: log(k.get("sep", " ").join(
        str(x) for x in a))

    def busy(fn, label="Working"):
        def wrap():
            if running["busy"]:
                log("Please wait, a task is already running.")
                return
            running["busy"] = True
            running["saw_error"] = False
            root.after(0, lambda: (status_var.set("● " + label + "..."),
                                   status_label.configure(fg=LIGHT),
                                   progress.pack(side="right", padx=14),
                                   progress.start(12)))
            def run():
                import datetime
                ok = True
                try:
                    fn()
                except Exception as e:
                    ok = False
                    log(f"Error: {e}")
                finally:
                    if running.get("saw_error"):
                        ok = False
                    running["busy"] = False
                    when = datetime.datetime.now().strftime("%H:%M:%S")
                    result = "ok" if ok else "error"
                    try:
                        root.after(0, lambda: (
                            status_var.set(f"● Ready · Last: {label} {result} {when}"),
                            status_label.configure(fg=GREEN if ok else RED),
                            progress.stop(), progress.pack_forget()))
                    except Exception:
                        pass
                    show_toast(f"{label}: {'done' if ok else 'error'}", ok)
            threading.Thread(target=run, daemon=True).start()
        return wrap

    def confirm_then(title, message, fn, label):
        """Run a destructive tool, asking first when the setting is on."""
        def wrap():
            if settings.get("confirm_destructive"):
                if not messagebox.askyesno(title, message, parent=root):
                    log(f"{title} cancelled. Nothing was changed.")
                    return
            if getattr(wrap, "record_title", None):
                record_recent(wrap.record_title)
            busy(fn, label)()
        wrap.defer_record = True
        wrap.record_title = None
        return wrap

    # ---------- scrollable content ----------
    outer = tk.Frame(main, bg=BG)
    outer.pack(fill="both", expand=True, padx=28)
    canvas = tk.Canvas(outer, bg=BG, highlightthickness=0)
    scroll = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=scroll.set)
    canvas.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    content = tk.Frame(canvas, bg=BG)
    win_id = canvas.create_window((0, 0), window=content, anchor="nw")
    content.bind("<Configure>",
                 lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>",
                lambda e: canvas.itemconfigure(win_id, width=e.width))

    def _on_wheel(event):
        # scroll whichever pane the pointer is over
        target = canvas
        widget = event.widget
        while widget is not None:
            if widget is sidebar_canvas or widget is sidebar:
                target = sidebar_canvas
                break
            widget = getattr(widget, "master", None)
        # Windows/macOS report delta in multiples of 120; Linux uses buttons
        if getattr(event, "delta", 0):
            target.yview_scroll(int(-event.delta / 120) or (-1 if event.delta > 0 else 1),
                                "units")
        elif getattr(event, "num", None) == 4:
            target.yview_scroll(-1, "units")
        elif getattr(event, "num", None) == 5:
            target.yview_scroll(1, "units")
    root.bind_all("<MouseWheel>", _on_wheel)
    root.bind_all("<Button-4>", _on_wheel)
    root.bind_all("<Button-5>", _on_wheel)

    # Friendly empty state for Favorites (shown by refresh_visibility)
    empty_favorites = tk.Frame(content, bg=BG)
    tk.Label(empty_favorites, text="★  No favorites yet", bg=BG, fg=LIGHT,
             font=(FONT, 16, "bold")).pack(anchor="w", pady=(18, 4))
    tk.Label(empty_favorites,
             text="Tap the star on any tool card to pin it here. "
                  "Your favorites are remembered.",
             bg=BG, fg=MUTED, font=(FONT, 11)).pack(anchor="w")

    empty_search = tk.Frame(content, bg=BG)
    tk.Label(empty_search, text="⌕  No tools found", bg=BG, fg=LIGHT,
             font=(FONT, 16, "bold")).pack(anchor="w", pady=(18, 4))
    tk.Label(empty_search,
             text="Try a shorter word, or press Esc to clear the search.",
             bg=BG, fg=MUTED, font=(FONT, 11)).pack(anchor="w")

    empty_recent = tk.Frame(content, bg=BG)
    tk.Label(empty_recent, text="◷  Nothing here yet", bg=BG, fg=LIGHT,
             font=(FONT, 16, "bold")).pack(anchor="w", pady=(18, 4))
    tk.Label(empty_recent,
             text="Tools you run appear here, most recent first (last 8).",
             bg=BG, fg=MUTED, font=(FONT, 11)).pack(anchor="w")

    # Simple tooltip (stdlib only): shows after a short hover delay
    tooltip = {"win": None, "after": None}
    def show_tooltip(widget, text):
        def _show():
            x = min(widget.winfo_rootx() + 12,
                    root.winfo_screenwidth() - 320)
            y = min(widget.winfo_rooty() + widget.winfo_height() + 6,
                    root.winfo_screenheight() - 80)
            win = tk.Toplevel(root)
            win.wm_overrideredirect(True)
            win.wm_geometry(f"+{x}+{y}")
            tk.Label(win, text=text, bg=CARD, fg=TEXT,
                     font=(FONT, 10), padx=10, pady=6,
                     highlightbackground=PURPLE, highlightthickness=1).pack()
            tooltip["win"] = win
        hide_tooltip()
        tooltip["after"] = root.after(650, _show)
    def hide_tooltip():
        if tooltip["after"]:
            root.after_cancel(tooltip["after"])
            tooltip["after"] = None
        if tooltip["win"] is not None:
            tooltip["win"].destroy()
            tooltip["win"] = None

    star_buttons = {}
    def toggle_favorite(title):
        if title in favorites:
            favorites.discard(title)
            log(f"Removed from Favorites: {title}")
        else:
            favorites.add(title)
            log(f"Added to Favorites: {title}")
        update_config(favorites=sorted(favorites))
        for name, btn in star_buttons.items():
            pinned = name in favorites
            btn.configure(text="★" if pinned else "☆",
                          fg=STAR if pinned else MUTED)
        refresh_visibility()

    current_section = {"name": None}

    def section(group, subtitle, os_tag="both"):
        container = tk.Frame(content, bg=BG)
        container.pack(fill="x")
        current_section["name"] = group
        tk.Label(container, text=group, bg=BG, fg=LIGHT,
                 font=(FONT, 16, "bold")).pack(anchor="w", pady=(18, 0))
        tk.Label(container, text=subtitle, bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(anchor="w", pady=(0, 8))
        grid = tk.Frame(container, bg=BG)
        grid.pack(fill="x")
        for c in range(3):
            grid.columnconfigure(c, weight=1, uniform="cards")
        sections[group] = (container, grid, os_tag)
        return grid

    def record_recent(title):
        if title in recent:
            recent.remove(title)
        recent.insert(0, title)
        del recent[8:]
        update_config(recent=list(recent))
        refresh_visibility()

    def card(grid, row, col, icon, title, desc, command, danger=False,
             os_tag=None):
        if os_tag is None:
            os_tag = sections[current_section["name"]][2]
        if getattr(command, "defer_record", False):
            command.record_title = title
        def wrapped(t=title, c=command):
            if not getattr(c, "defer_record", False):
                record_recent(t)
            c()
        tool_commands[title] = wrapped
        tool_meta[title] = (current_section["name"], os_tag, desc)
        frame = tk.Frame(grid, bg=CARD)
        frame.grid(row=row, column=col, sticky="nsew", padx=5, pady=5)
        btn = tk.Button(frame, text=f"{icon}  {title}\n{desc}", command=wrapped,
                        bg=CARD, fg=RED if danger else TEXT, justify="left",
                        anchor="w", activebackground=CARD_HOVER,
                        activeforeground=TEXT, borderwidth=0, cursor="hand2",
                        highlightthickness=2, highlightbackground=CARD,
                        highlightcolor=PURPLE,
                        font=(FONT, 12, "bold"), padx=16, pady=14,
                        wraplength=760 if appearance["view"] == "list" else 220)
        btn.pack(side="left", fill="both", expand=True)
        card_buttons[title] = btn
        pinned = title in favorites
        star = tk.Button(frame, text="★" if pinned else "☆",
                         command=lambda t=title: toggle_favorite(t),
                         bg=CARD, fg=STAR if pinned else MUTED,
                         activebackground=CARD_HOVER, activeforeground=STAR,
                         borderwidth=0, cursor="hand2", font=(FONT, 14),
                         highlightthickness=2, highlightbackground=CARD,
                         highlightcolor=PURPLE,
                         padx=8, pady=4)
        star.pack(side="right", anchor="n")
        star_buttons[title] = star
        all_cards.append((frame, f"{title} {desc}", os_tag,
                          current_section["name"], title))
        def _enter(_e):
            btn.configure(bg=CARD_HOVER); frame.configure(bg=CARD_HOVER)
            star.configure(bg=CARD_HOVER)
            show_tooltip(frame, f"{title} - {desc}")
        def _leave(_e):
            btn.configure(bg=CARD); frame.configure(bg=CARD)
            star.configure(bg=CARD)
            hide_tooltip()
        for widget in (frame, btn, star):
            widget.bind("<Enter>", _enter)
            widget.bind("<Leave>", _leave)
        return frame

    # ---------- file pickers (used by several groups) ----------
    def pick_apk():
        path = filedialog.askopenfilename(title="Choose APK",
                                          filetypes=[("APK", "*.apk")])
        if path:
            busy(lambda: adb_install_apk(path, log), "Installing APK")()

    def pick_file():
        path = filedialog.askopenfilename(title="Choose a File for the R36S")
        if path:
            busy(lambda: adb_send_file(path, log), "Sending File")()


    # ---------- v1.3.0 tool dialogs ----------
    def rename_game_prompt():
        path = filedialog.askopenfilename(title="Choose a Game to Rename")
        if not path:
            return
        stem = os.path.splitext(os.path.basename(path))[0]
        new_stem = simpledialog.askstring(
            "Rename One Game", "New name (without extension):",
            initialvalue=stem, parent=root)
        if not new_stem:
            return
        try:
            plan = plan_rename(path, new_stem)
        except ValueError as e:
            messagebox.showwarning("Rename One Game", str(e), parent=root)
            log(str(e))
            return
        preview = "\n".join(
            f"{os.path.basename(old)} -> {os.path.basename(new)}"
            for old, new in plan)
        if not messagebox.askyesno(
                "Rename One Game",
                "Rename these files together?\n\n" + preview, parent=root):
            log("Rename One Game cancelled. Nothing was changed.")
            return
        busy(lambda: rename_one_game(path, new_stem, log),
             "Renaming Game")()

    def move_game_prompt():
        path = filedialog.askopenfilename(title="Choose a Game to Move")
        if not path:
            return
        win = tk.Toplevel(root)
        win.title("Move Game to Folder")
        win.geometry("420x520")
        win.configure(bg=BG)
        tk.Label(win, text="Move to which system folder?", bg=BG, fg=LIGHT,
                 font=(FONT, 14, "bold")).pack(pady=(18, 4))
        tk.Label(win, text=os.path.basename(path), bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(pady=(0, 12))
        choices = tk.Listbox(win, bg=CARD, fg=TEXT, borderwidth=0,
                             font=(FONT, 12), selectbackground=PURPLE,
                             selectforeground="white", height=10)
        for folder in SYSTEMS:
            choices.insert("end", folder)
        choices.pack(fill="both", expand=True, padx=24)
        def do_move():
            selection = choices.curselection()
            if not selection:
                return
            target = choices.get(selection[0])
            try:
                plan = plan_move(path, target)
            except ValueError as e:
                messagebox.showwarning("Move Game to Folder", str(e),
                                       parent=win)
                log(str(e))
                return
            preview = "\n".join(
                f"{os.path.basename(old)} -> {target}/"
                + ("images/" if os.path.basename(
                    os.path.dirname(new)) == "images" else "")
                + os.path.basename(new) for old, new in plan)
            if not messagebox.askyesno(
                    "Move Game to Folder",
                    "Move these files together?\n\n" + preview, parent=win):
                log("Move Game to Folder cancelled. Nothing was changed.")
                return
            win.destroy()
            busy(lambda: move_game(path, target, log), "Moving Game")()
        btns = tk.Frame(win, bg=BG)
        btns.pack(side="bottom", pady=16)
        tk.Button(btns, text="Move", command=do_move, bg=PURPLE, fg="white",
                  borderwidth=0, cursor="hand2", font=(FONT, 11, "bold"),
                  padx=20, pady=10).pack(side="left", padx=6)
        tk.Button(btns, text="Cancel", command=win.destroy, bg=CARD, fg=TEXT,
                  borderwidth=0, cursor="hand2", font=(FONT, 11),
                  padx=20, pady=10).pack(side="left", padx=6)

    def import_settings_prompt():
        path = filedialog.askopenfilename(
            title="Choose Settings File",
            filetypes=[("JSON", "*.json")])
        if not path:
            return
        config = import_settings(path, log)
        if not config:
            show_toast("Import Settings: error", ok=False)
            return
        favorites.clear()
        favorites.update(config["favorites"])
        settings.update(config["settings"])
        confirm_var.set(settings["confirm_destructive"])
        autosave_var.set(settings["log_autosave"])
        appearance.update(config["appearance"])
        recent[:] = config["recent"]
        for name, btn in star_buttons.items():
            pinned = name in favorites
            btn.configure(text="★" if pinned else "☆",
                          fg=STAR if pinned else MUTED)
        for btn in card_buttons.values():
            btn.configure(wraplength=760 if appearance["view"] == "list"
                          else 220)
        apply_os(config["os"], save=False)
        apply_palette()
        show_toast("Import Settings: done", ok=True)

    def wishlist_prompt():
        path = filedialog.askopenfilename(
            title="Choose Wishlist Text File",
            filetypes=[("Text", "*.txt"), ("All files", "*.*")])
        if path:
            busy(lambda: wishlist_check(path, log),
                 "Checking Wishlist")()

    def restore_saves_prompt():
        folder = filedialog.askdirectory(
            title="Choose a Chief36S Backup Folder")
        if not folder:
            return
        try:
            plan = plan_restore_saves(folder)
        except ValueError as e:
            messagebox.showwarning("Restore Saves", str(e), parent=root)
            log(str(e))
            return
        todo = [item for item in plan if item[2] != "same"]
        if not todo:
            log("Restore Saves: every save in that backup is already "
                "the same on the card. Nothing to do.")
            return
        preview = "\n".join(
            f"{os.path.basename(dest)} ({action})"
            for _src, dest, action in todo[:12])
        if not messagebox.askyesno(
                "Restore Saves",
                f"Restore {len(todo)} save(s) from this backup?\n\n"
                + preview
                + "\n\nA different save already on the card is first "
                  "kept as a .bak copy.", parent=root):
            log("Restore Saves cancelled. Nothing was changed.")
            return
        busy(lambda: restore_saves(folder, log), "Restoring Saves")()

    # ---------- Games ----------
    g = section("Games", "Card 2 in your computer, then choose")
    card(g, 0, 0, "▦", "List All Games", "Every game per system, plus a total",
         busy(lambda: list_games(log), "Listing Games"))
    card(g, 0, 1, "◎", "Card Info", "Space, games and covers per folder",
         busy(lambda: card_info(log), "Reading Card"))
    card(g, 0, 2, "⌕", "Find Card", "Which drive is card 2?",
         lambda: log(str(find_card()) or "No card found"))
    card(g, 1, 0, "+", "Install New Games", "From Downloads: unzip, sort, covers",
         busy(lambda: install_new_games(log), "Installing"))
    card(g, 1, 1, "⇩", "Sort ROMs", "Sort from Downloads only",
         busy(lambda: sort_roms(log), "Sorting"))
    card(g, 2, 0, "▥", "Largest Games", "Your biggest games, largest first",
         busy(lambda: largest_games(log), "Measuring Games"))
    card(g, 2, 1, "◷", "Recently Added", "Newest games on the card first",
         busy(lambda: recently_added(log), "Checking Dates"))
    card(g, 2, 2, "▤", "Games per System", "Text chart of games per system",
         busy(lambda: games_per_system_chart(log), "Counting Games"))

    def find_game_prompt():
        query = simpledialog.askstring(
            "Find a Game", "Type part of a game name:", parent=root)
        if query:
            busy(lambda: find_game(query, log), "Searching Games")()
    card(g, 3, 0, "⌕", "Find a Game", "Search your card by game name",
         find_game_prompt)
    card(g, 3, 1, "Aa", "Rename One Game", "Game, cover and save renamed together",
         rename_game_prompt)
    card(g, 3, 2, "⇪", "Move Game to Folder", "Game, cover and save moved together",
         move_game_prompt)
    card(g, 4, 0, "✓", "Game File Check", "Empty games, broken PS1 pairs, odd names",
         busy(lambda: game_file_check(log), "Checking Game Files"))
    card(g, 4, 1, "♥", "Wishlist Check", "Which wishlist games are already on the card?",
         wishlist_prompt)
    card(g, 4, 2, "▥", "Storage Forecast", "How many more games fit on the card?",
         busy(lambda: storage_forecast(log), "Measuring Space"))

    # ---------- Covers & Names ----------
    g = section("Covers & Names", "No ScreenScraper needed, no duplicates")
    card(g, 0, 0, "▣", "Covers: All", "Every system in one go",
         busy(lambda: run_boxarts(None, log), "Fetching Covers"))
    folder_box = tk.Frame(g, bg=CARD)
    folder_box.grid(row=0, column=1, sticky="nsew", padx=5, pady=5)
    all_cards.append((folder_box, "Covers: One Folder choose a system folder",
                      "both", current_section["name"], "Covers: One Folder"))
    folder_head = tk.Frame(folder_box, bg=CARD)
    folder_head.pack(fill="x")
    tk.Label(folder_head, text="▣  Covers: One Folder", bg=CARD, fg=TEXT,
             font=(FONT, 12, "bold")).pack(side="left", padx=16, pady=(14, 6))
    _pinned = "Covers: One Folder" in favorites
    _star = tk.Button(folder_head, text="★" if _pinned else "☆",
                      command=lambda: toggle_favorite("Covers: One Folder"),
                      bg=CARD, fg=STAR if _pinned else MUTED,
                      activebackground=CARD_HOVER, activeforeground=STAR,
                      borderwidth=0, cursor="hand2", font=(FONT, 14), padx=8)
    _star.pack(side="right", anchor="n")
    star_buttons["Covers: One Folder"] = _star
    tool_meta["Covers: One Folder"] = (current_section["name"], "both",
                                       "Fetch covers for one system folder")
    folder_var = tk.StringVar(value="gba")
    ttk.Combobox(folder_box, textvariable=folder_var, values=list(SYSTEMS.keys()),
                 state="readonly").pack(fill="x", padx=16)
    _covers_one = busy(lambda: run_boxarts(folder_var.get(), log),
                       "Fetching Covers")
    tool_commands["Covers: One Folder"] = lambda: (
        record_recent("Covers: One Folder"), _covers_one())
    tk.Button(folder_box, text="Start This Folder",
              command=tool_commands["Covers: One Folder"],
              bg=PURPLE, fg="white", activebackground=CARD_HOVER, borderwidth=0,
              font=(FONT, 11, "bold"), pady=8, cursor="hand2").pack(
                  fill="x", padx=16, pady=12)
    card(g, 0, 2, "Aa", "Preview Name Fixes", "See what would change first",
         busy(lambda: fix_names(False, log), "Previewing"))
    card(g, 1, 0, "Aa", "Fix Names", "Rename for real; saves and covers follow",
         busy(lambda: fix_names(True, log), "Fixing Names"))
    card(g, 1, 1, "⧉", "Find Duplicates", "Look only, removes nothing",
         busy(lambda: find_duplicates(log), "Finding Duplicates"))
    card(g, 1, 2, "✕", "Remove Duplicates", "Only byte-identical files; first copy stays",
         confirm_then("Remove Duplicates",
                      "Delete byte-identical duplicate games?\n"
                      "The first copy always stays. Saves and covers are untouched.",
                      lambda: remove_duplicates(log), "Removing Duplicates"),
         danger=True)
    card(g, 2, 0, "▣", "Games Without Covers", "List what is still missing a cover",
         busy(lambda: missing_covers(log), "Checking Covers"))
    card(g, 2, 1, "✓", "Verify Gamelists", "Check gamelist.xml files are valid and complete",
         busy(lambda: verify_gamelists(log), "Verifying Gamelists"))
    card(g, 2, 2, "⚠", "Wrong Folder Check", "Games in the wrong folder, duplicates across folders",
         busy(lambda: wrong_folder_check(log), "Checking Folders"))
    card(g, 3, 0, "▣", "Cover Quality Check", "Broken, tiny, huge or orphan covers",
         busy(lambda: cover_quality_check(log), "Checking Covers"))
    card(g, 3, 1, "↻", "Repair Gamelists", "Rebuild gamelist.xml from real games and covers",
         confirm_then("Repair Gamelists",
                      "Rebuild every gamelist.xml from the games and covers "
                      "on the card?\nValid metadata is kept and a corrupt "
                      "gamelist is backed up first.",
                      lambda: repair_gamelists(log), "Repairing Gamelists"))

    # ---------- Card ----------
    g = section("Card", "Backups, folders and space")
    card(g, 0, 0, "⛨", "Back Up Card 2", "Copy games to Documents",
         busy(lambda: backup_card(log), "Backing Up"))
    card(g, 0, 1, "⛨", "Back Up Saves Only", "Fast: only your save files",
         busy(lambda: backup_saves(log), "Backing Up Saves"))
    card(g, 0, 2, "▤", "Create Folders", "Set up every system folder",
         busy(lambda: make_folders(log), "Creating Folders"))
    card(g, 1, 0, "♥", "Card Health Report", "Free space and size per system",
         busy(lambda: card_health(log), "Checking Card"))
    card(g, 1, 1, "▦", "Open Card Folder", "Open card 2 in your file manager",
         busy(lambda: open_card_folder(log), "Opening Folder"))
    card(g, 1, 2, "▦", "Open Backups Folder", "Where your backups are saved",
         busy(lambda: open_backups_folder(log), "Opening Folder"))
    card(g, 2, 0, "☁", "ChiefDroid Layout", "Dashboard layout: 3 wide by 4 tall",
         lambda: log("Row 1: battery 2 wide + Surprise. Row 2: small clock + "
                     "recent games large. Row 3: free space. "
                     "Row 4: RetroArch, PPSSPP, Thorium."),
         os_tag="andr36oid")
    card(g, 3, 0, "⛨", "Back Up Save States", "Save states and saves to Documents",
         busy(lambda: backup_save_states(log), "Backing Up States"))
    card(g, 3, 1, "▣", "BIOS Check", "Which BIOS files are on card 2? Look only",
         busy(lambda: bios_check(log), "Checking BIOS"))
    card(g, 3, 2, "▤", "Ports & Tools Check", "What is in ports/ and tools/? Look only",
         busy(lambda: ports_tools_check(log), "Checking Folders"))
    card(g, 4, 0, "⚡", "Card Speed Test", "Write/read speed; temp file is deleted after",
         confirm_then("Card Speed Test",
                      "Write a 16 MB temp file to the card and read it back?\n"
                      "The temp file is always deleted afterwards.",
                      lambda: card_speed_test(log), "Testing Card Speed"))
    card(g, 4, 1, "⚠", "Orphan Saves Check", "Saves whose game is gone. Look only",
         busy(lambda: orphan_saves(log), "Checking Saves"))
    card(g, 4, 2, "♥", "Save Manager", "Every save per game, newest first",
         busy(lambda: save_manager(log), "Reading Saves"))
    card(g, 5, 0, "✓", "Verify Backup", "Does the newest backup match the card?",
         busy(lambda: verify_backup(log), "Verifying Backup"))
    card(g, 5, 1, "⇩", "Restore Saves", "Saves back from a backup; current kept as .bak",
         restore_saves_prompt)
    card(g, 5, 2, "⧉", "Duplicate Saves Check", "Identical save files. Look only",
         busy(lambda: duplicate_saves_check(log), "Checking Saves"))
    g = section("Extra Tools", "Check, clean up and export")
    card(g, 0, 0, "▤", "Create Games Page", "Tidy HTML list of all your games",
         busy(lambda: export_games_html(log), "Creating Page"))
    card(g, 0, 1, "▤", "Export Games CSV", "Spreadsheet of all your games",
         busy(lambda: export_games_csv(log), "Exporting CSV"))
    card(g, 0, 2, "✕", "Clean Junk Files", ".DS_Store and Thumbs.db out; games stay safe",
         confirm_then("Clean Junk Files",
                      "Remove junk files like .DS_Store and Thumbs.db from the card?\n"
                      "Games, saves and covers are never touched.",
                      lambda: clean_junk(log), "Cleaning Up"))
    card(g, 1, 0, "↻", "Check andr36oid Update", "Newer than 2026-12-15?",
         busy(lambda: check_andr36oid_update(log), "Checking for Updates"),
         os_tag="andr36oid")
    card(g, 1, 1, "♪", "Create Music Folder", "For Auxio music on your R36S",
         busy(lambda: make_music_folder(log), "Creating Folder"))
    card(g, 1, 2, "☁", "Send Wallpaper", "Send a wallpaper to the R36S by cable",
         pick_file, os_tag="andr36oid")
    card(g, 2, 1, "▦", "Open Downloads Folder", "Where new games land first",
         busy(lambda: open_downloads_folder(log), "Opening Folder"))
    card(g, 3, 0, "♥", "Doctor Report", "Python, adb, card and config health",
         busy(lambda: doctor_report(log), "Running Doctor"))
    card(g, 3, 1, "⇪", "Export Settings", "Save your settings JSON to Documents",
         busy(lambda: export_settings(log), "Exporting Settings"))
    card(g, 3, 2, "⇩", "Import Settings", "Load a settings JSON file",
         import_settings_prompt)
    card(g, 4, 1, "✕", "Remove Empty Folders", "Empty folders out; system folders stay",
         confirm_then("Remove Empty Folders",
                      "Remove empty folders inside the system folders?\n"
                      "System folders themselves always stay.",
                      lambda: cleanup_empty_folders(log, apply=True),
                      "Removing Empty Folders"))
    card(g, 4, 0, "✕", "Clear Cover Cache", "Only this tool's cache; card covers stay",
         confirm_then("Clear Cover Cache",
                      "Delete this tool's cover thumbnail cache?\n"
                      "Covers on the card are untouched; lists re-download "
                      "next time.",
                      lambda: clear_cover_cache(log), "Clearing Cache"))
    card(g, 2, 0, "▦", "Dashboard Layout", "3 wide by 4 tall, small clock",
         lambda: log("Row 1: battery 2 wide + Surprise. Row 2: small clock + "
                     "recent games large. Row 3: free space. "
                     "Row 4: RetroArch, PPSSPP, Thorium."),
         os_tag="andr36oid")

    # ---------- R36S via Cable (ADB) ----------
    def open_app_picker():
        pkgs = list_apps_adb(log)
        if not pkgs:
            return
        def build():
            win = tk.Toplevel(root)
            win.title("Choose Apps to Remove")
            win.geometry("560x660")
            win.configure(bg=BG)
            tk.Label(win, text="Choose which apps to remove", bg=BG, fg=LIGHT,
                     font=(FONT, 15, "bold")).pack(pady=(16, 4))
            tk.Label(win, text="Greyed-out apps always stay", bg=BG, fg=MUTED,
                     font=(FONT, 10)).pack(pady=(0, 10))
            c = tk.Canvas(win, bg=BG, highlightthickness=0)
            frame = tk.Frame(c, bg=BG)
            sb = ttk.Scrollbar(win, orient="vertical", command=c.yview)
            c.configure(yscrollcommand=sb.set)
            c.pack(side="left", fill="both", expand=True, padx=(18, 0))
            sb.pack(side="right", fill="y")
            c.create_window((0, 0), window=frame, anchor="nw")
            vars_ = {}
            for pkg in pkgs:
                low = pkg.lower()
                protected = any(k in low for k in KEEP_APPS) and "ppsspp2" not in low
                suggested = any(h in low for h in REMOVE_HINTS)
                var = tk.BooleanVar(value=suggested and not protected)
                vars_[pkg] = var
                tk.Checkbutton(frame, text=pkg + ("  (kept)" if protected else ""),
                               variable=var, bg=BG, fg=MUTED if protected else TEXT,
                               selectcolor=CARD, activebackground=BG,
                               activeforeground=TEXT, font=(FONT, 10),
                               state="disabled" if protected else "normal").pack(
                                   anchor="w", pady=2)
            frame.update_idletasks()
            c.configure(scrollregion=c.bbox("all"))
            def do_remove():
                chosen = [pkg for pkg, var in vars_.items() if var.get()]
                if not chosen:
                    log("Nothing selected.")
                    return
                if settings.get("confirm_destructive") and not messagebox.askyesno(
                        "Remove Apps",
                        f"Remove {len(chosen)} app(s) from the R36S?\n"
                        + "\n".join(chosen[:8])
                        + ("\n..." if len(chosen) > 8 else ""),
                        parent=win):
                    log("Remove Apps cancelled. Nothing was changed.")
                    return
                win.destroy()
                busy(lambda: uninstall_selected(chosen, log), "Removing Apps")()
            btns = tk.Frame(win, bg=BG)
            btns.pack(side="bottom", pady=14)
            tk.Button(btns, text="Remove Selected Apps", command=do_remove,
                      bg=PURPLE, fg="white", borderwidth=0, cursor="hand2",
                      font=(FONT, 11, "bold"), padx=16, pady=10).pack(side="left", padx=6)
            tk.Button(btns, text="Cancel", command=win.destroy, bg=CARD, fg=TEXT,
                      borderwidth=0, cursor="hand2", font=(FONT, 11),
                      padx=16, pady=10).pack(side="left", padx=6)
        root.after(0, build)

    # ---------- dArkOS (only shown for dArkOS) ----------
    g = section("dArkOS", "Boot logo, themes and custom files - look only",
                os_tag="darkos")
    card(g, 0, 0, "◐", "Boot Logo Check", "Is logo.bmp on card 1 a 640x480 BMP?",
         busy(lambda: boot_logo_check(log), "Checking Boot Logo"),
         os_tag="darkos")
    card(g, 0, 1, "▣", "Theme Folder Check", "Which themes are on card 2?",
         busy(lambda: theme_folder_check(log), "Checking Themes"),
         os_tag="darkos")
    card(g, 0, 2, "☁", "Custom Files Check", "Loading image, wallpaper, screensaver",
         busy(lambda: chiefos_files_check(log), "Checking Files"),
         os_tag="darkos")

    g = section("R36S via Cable (ADB)",
                "Connect to a computer on, USB cable in the right port",
                os_tag="andr36oid")
    card(g, 0, 0, "▦", "Choose Apps to Remove", "Pick exactly which apps go",
         busy(open_app_picker, "Loading Apps"))
    card(g, 0, 1, "◎", "Take Screenshot", "Photo of your R36S screen to this computer",
         busy(lambda: adb_screenshot(log), "Taking Screenshot"))
    card(g, 0, 2, "●", "Record Screen 15s", "Video to this computer",
         busy(lambda: adb_record(log), "Recording"))
    card(g, 1, 0, "i", "R36S Info", "Model, Android, battery, storage",
         busy(lambda: adb_info(log), "Reading Info"))
    card(g, 1, 1, "+", "Install APK", "Put an app from this computer on the R36S",
         pick_apk)
    card(g, 1, 2, "⇪", "Send File to R36S", "Send a photo or file",
         pick_file)
    card(g, 2, 0, "!", "View Errors", "Latest errors from the R36S",
         busy(lambda: adb_errors(log), "Reading Errors"))
    card(g, 2, 1, "↻", "Restart R36S", "Restart over the cable",
         confirm_then("Restart R36S", "Restart the R36S now?",
                      lambda: adb_reboot(log), "Restarting"), danger=True)
    card(g, 2, 2, "☁", "About Chief", "Made by Chief",
         lambda: log("Chief36S Tools is ready. Choose a tool above."))


    # ---------- command palette (Ctrl+K) ----------
    palette_state = {"open": False}
    def open_command_palette(_event=None):
        if palette_state["open"] or root.state() == "withdrawn":
            return "break"
        palette_state["open"] = True
        win = tk.Toplevel(root)
        win.bind("<Destroy>", lambda _e: palette_state.update(open=False))
        win.title("Command Palette")
        win.configure(bg=PANEL, highlightbackground=BORDER,
                      highlightthickness=1)
        win.transient(root)
        width, height = 560, 420
        x = root.winfo_rootx() + max(0, (root.winfo_width() - width) // 2)
        y = root.winfo_rooty() + 90
        win.geometry(f"{width}x{height}+{x}+{y}")
        entry_var = tk.StringVar()
        entry = tk.Entry(win, textvariable=entry_var, bg=CARD, fg=TEXT,
                         insertbackground=TEXT, borderwidth=0,
                         font=(FONT, 14))
        entry.pack(fill="x", padx=16, pady=(16, 10), ipady=10)
        results = tk.Listbox(win, bg=PANEL, fg=TEXT, borderwidth=0,
                             font=(FONT, 12), selectbackground=PURPLE,
                             selectforeground="white", activestyle="none")
        results.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        tk.Label(win, text="Arrow keys to choose · Enter to run · Esc to close",
                 bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(pady=(0, 12))
        shown = []

        def refill(*_args):
            query = entry_var.get().strip().lower()
            shown.clear()
            results.delete(0, "end")
            for title in sorted(tool_commands, key=str.lower):
                group, tag, desc = tool_meta.get(title, ("", "both", ""))
                if not os_matches(tag):
                    continue
                if query and query not in f"{title} {group} {desc}".lower():
                    continue
                shown.append(title)
                star = "★ " if title in favorites else ""
                results.insert("end", f"{star}{title}  ·  {group}")
            if shown:
                results.selection_clear(0, "end")
                results.selection_set(0)
                results.activate(0)
        entry_var.trace_add("write", refill)
        refill()

        def move(delta):
            if not shown:
                return "break"
            current = results.curselection()
            index = current[0] if current else 0
            index = max(0, min(len(shown) - 1, index + delta))
            results.selection_clear(0, "end")
            results.selection_set(index)
            results.activate(index)
            results.see(index)
            return "break"

        def run_selected(_event=None):
            current = results.curselection()
            if not current or not shown:
                return "break"
            title = shown[current[0]]
            win.destroy()
            tool_commands[title]()
            return "break"

        entry.bind("<Down>", lambda _e: move(1))
        entry.bind("<Up>", lambda _e: move(-1))
        entry.bind("<Return>", run_selected)
        entry.bind("<Escape>", lambda _e: (win.destroy(), "break")[1])
        results.bind("<Double-Button-1>", run_selected)
        results.bind("<Return>", run_selected)
        results.bind("<Escape>", lambda _e: (win.destroy(), "break")[1])
        win.lift()
        entry.focus_force()
        return "break"

    # ---------- keyboard shortcuts ----------
    def _focus_search(_e=None):
        search_entry.focus_set()
        search_entry.select_range(0, "end")
        return "break"
    def _clear_search(_e=None):
        search_var.set("")
        return "break"
    root.bind_all("<Control-k>", open_command_palette)
    root.bind_all("<Control-K>", open_command_palette)
    root.bind_all("<Control-f>", _focus_search)
    root.bind_all("<Control-F>", _focus_search)
    def _typing():
        focus = root.focus_get()
        return isinstance(focus, (tk.Entry, tk.Text)) \
            and focus is not search_entry
    root.bind_all("<Control-l>",
                  lambda _e: None if _typing() else (clear_log(), "break")[1])
    root.bind_all("<Control-L>",
                  lambda _e: None if _typing() else (clear_log(), "break")[1])
    root.bind_all("<Escape>",
                  lambda _e: None if _typing() else _clear_search())
    for i, group_name in enumerate(GROUPS, 1):
        root.bind_all(f"<Control-Key-{i}>",
                      lambda _e, n=group_name: None if _typing() else
                      ((show_group(n), "break")[1]
                       if os_matches(group_os[n]) else "break"))

    def show_setup():
        """First-run setup: choose your OS. One question, one primary
        action, large hit targets. Shown before the main window and
        again after Reset Setup."""
        root.withdraw()
        win = tk.Toplevel(root)
        win.title("Welcome to Chief36S Tools")
        win.geometry("560x620")
        win.minsize(480, 560)
        win.configure(bg=BG)
        win.protocol("WM_DELETE_WINDOW", root.destroy)
        chosen = {"os": None}
        cloud2 = tk.Canvas(win, width=96, height=72, bg=BG,
                           highlightthickness=0)
        cloud2.pack(pady=(36, 6))
        cloud2.create_oval(9, 30, 63, 69, fill=PURPLE, outline="")
        cloud2.create_oval(36, 9, 87, 66, fill=PURPLE, outline="")
        cloud2.create_oval(60, 33, 93, 69, fill=PURPLE, outline="")
        cloud2.create_oval(39, 41, 50, 54, fill="white", outline="")
        cloud2.create_oval(62, 41, 73, 54, fill="white", outline="")
        tk.Label(win, text="Welcome to Chief36S Tools", bg=BG, fg=TEXT,
                 font=(FONT, 22, "bold")).pack(pady=(4, 6))
        tk.Label(win, text="Which system runs on your R36S?\n"
                           "You only see tools that work on your system. "
                           "You can switch any time in the sidebar.",
                 bg=BG, fg=MUTED, font=(FONT, 11), justify="center",
                 wraplength=460).pack(pady=(0, 22))
        options = (
            ("darkos", "dArkOS",
             "Linux handheld system with EmulationStation.\n"
             "Boot logo, themes and custom file checks."),
            ("andr36oid", "andr36oid",
             "Android on the R36S with the Yasaburo launcher.\n"
             "ADB tools over USB, APK install, updates."),
        )
        option_buttons = {}
        continue_btn = tk.Button(
            win, text="Continue", bg=CARD, fg=MUTED, borderwidth=0,
            font=(FONT, 13, "bold"), padx=28, pady=13,
            state="disabled", cursor="hand2")

        def choose(name):
            chosen["os"] = name
            for os_name, btn in option_buttons.items():
                selected = os_name == name
                btn.configure(bg=PURPLE if selected else CARD,
                              fg="white" if selected else TEXT)
            continue_btn.configure(bg=PURPLE, fg="white", state="normal",
                                   activebackground=CARD_HOVER)

        for os_name, title, desc in options:
            btn = tk.Button(win, text=f"{title}\n{desc}",
                            command=lambda n=os_name: choose(n),
                            bg=CARD, fg=TEXT, justify="center",
                            activebackground=CARD_HOVER,
                            activeforeground="white", borderwidth=0,
                            cursor="hand2", font=(FONT, 14, "bold"),
                            padx=20, pady=18, wraplength=440)
            btn.pack(fill="x", padx=44, pady=7)
            option_buttons[os_name] = btn

        def finish():
            if not chosen["os"]:
                return
            save_config(chosen["os"])
            win.destroy()
            root.deiconify()
            apply_os(chosen["os"], save=False)
            log(f"System set to {OS_LABELS[chosen['os']]}. "
                "Switch any time under YOUR OS in the sidebar.")

        continue_btn.configure(command=finish)
        continue_btn.pack(pady=(20, 10))
        win.lift()
        win.focus_force()

    favorites.intersection_update(tool_commands)
    recent[:] = [t for t in recent if t in tool_commands]
    config = initial_config
    if config is None:
        show_group("All Tools")
        show_setup()
    else:
        current_os["name"] = config["os"]
        show_group("All Tools")
        apply_os(config["os"], save=False)
    log("Ready. Insert card 2 into your computer, or connect the R36S with a USB cable.")
    root.mainloop()

if __name__ == "__main__":
    main_ui()
