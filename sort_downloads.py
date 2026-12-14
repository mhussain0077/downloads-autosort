#!/usr/bin/env python3
"""Downloads Auto-Sorter - tidy your Downloads folder into neat sub-folders, safely.

by Muhammad Hussain · linkedin.com/in/mhussain360   (MIT licence)

It sorts the files that sit directly in your Downloads folder into Images, Videos, PDFs, Documents,
Installers and so on. It NEVER deletes anything, never overwrites a file (name clashes become "name (1).ext"),
skips partial downloads, hidden files and anything changed in the last 2 minutes, never goes inside existing
sub-folders, and writes an undo log so one command (or one menu choice) puts everything back exactly.
The only things it writes outside your Downloads folder are its settings file and its undo logs, in ~/.downloads-sorter.
Python 3.8+, standard library only, no network access. Run it with no arguments for a guided menu, or see --help.
"""
import argparse, datetime, json, os, re, shlex, shutil, subprocess, sys, time

VERSION = "1.0.0"
TOOL = "Downloads Auto-Sorter"
AUTHOR = "Muhammad Hussain"
LINKEDIN = "linkedin.com/in/mhussain360"
CREDIT = "by %s \u00b7 %s" % (AUTHOR, LINKEDIN)
APP_DIR = os.environ.get("DOWNLOADS_SORTER_HOME") or os.path.join(os.path.expanduser("~"), ".downloads-sorter")
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
UNDO_DIR = os.path.join(APP_DIR, "undo")
CRON_MARK = "# downloads-sorter"

DEFAULT_CONFIG = {
    "_about": "Settings for Downloads Auto-Sorter, " + CREDIT + ". Edit the lists below, save, and run it again.",
    "folder": "",
    "date_prefix": False,
    "old_installers_days": 0,
    "min_age_minutes": 2,
    "fallback_folder": "Other",
    "old_installers_folder": "Old installers",
    "skip_extensions": [".crdownload", ".part", ".download", ".tmp", ".partial", ".opdownload"],
    "categories": {
        "Images": [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".heif", ".tif", ".tiff", ".ico", ".avif", ".raw", ".cr2", ".nef"],
        "Videos": [".mp4", ".mov", ".mkv", ".avi", ".wmv", ".flv", ".webm", ".m4v", ".mpg", ".mpeg", ".3gp"],
        "Audio": [".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg", ".opus", ".wma", ".aiff"],
        "PDFs": [".pdf"],
        "Documents": [".doc", ".docx", ".txt", ".rtf", ".odt", ".md", ".pages", ".epub", ".mobi", ".tex"],
        "Spreadsheets": [".xls", ".xlsx", ".csv", ".tsv", ".ods", ".numbers"],
        "Presentations": [".ppt", ".pptx", ".key", ".odp"],
        "Archives": [".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".tar.gz", ".tar.bz2", ".tar.xz", ".iso"],
        "Installers": [".dmg", ".exe", ".msi", ".msix", ".pkg", ".deb", ".rpm", ".appimage", ".apk"],
        "Code": [".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".html", ".css", ".java", ".c", ".cpp", ".h", ".go", ".rs", ".php", ".rb",
                 ".sh", ".bat", ".ps1", ".sql", ".yml", ".yaml", ".xml", ".ipynb"],
        "Fonts": [".ttf", ".otf", ".woff", ".woff2", ".eot"],
        "Design": [".psd", ".ai", ".fig", ".sketch", ".svg", ".xd", ".indd", ".eps", ".afdesign", ".afphoto", ".blend"],
    },
}
ALWAYS_HIDDEN = {"desktop.ini", "thumbs.db"}
DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_")
REASONS = [("partial", "partial downloads (still downloading)"), ("hidden", "hidden or system files"),
           ("fresh", "changed in the last few minutes (maybe still in use)"), ("folder", "folders (never touched)"),
           ("link", "shortcuts / symlinks"), ("self", "this script itself"), ("blocked", "blocked: a file has the same name as the target folder"),
           ("other", "not regular files")]

COLOUR, QUIET, VERBOSE = False, False, False


def c(code, s):
    return "\033[%sm%s\033[0m" % (code, s) if COLOUR else s


def out(s=""):
    if not QUIET:
        print(s)


def tidy(p):
    home = os.path.expanduser("~")
    return "~" + p[len(home):] if home and p.startswith(home) and p != home else p


def enable_vt():
    """Colours need a terminal that understands ANSI codes (Windows 10+ after this call; old consoles: off)."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        k = ctypes.windll.kernel32
        mode = ctypes.c_uint32()
        return bool(k.GetConsoleMode(k.GetStdHandle(-11), ctypes.byref(mode))) and bool(k.SetConsoleMode(k.GetStdHandle(-11), mode.value | 4))
    except Exception:
        return False


class UserError(Exception):
    pass


# ---------- settings ----------
def validate_config(cfg):
    cats = cfg.get("categories")
    if not isinstance(cats, dict) or not cats:
        raise UserError('"categories" must be a list of folder names, each with a list of extensions.')
    clean = {}
    for name, exts in cats.items():
        check_folder_name(name)
        if not isinstance(exts, list) or not all(isinstance(e, str) for e in exts):
            raise UserError('Category "%s" must be a list of extensions such as [".jpg", ".png"].' % name)
        clean[name] = [("." + e.strip().lower().lstrip(".")) for e in exts if e.strip().strip(".")]
    cfg["categories"] = clean
    for key in ("fallback_folder", "old_installers_folder"):
        check_folder_name(cfg.get(key))
    cfg["skip_extensions"] = [("." + e.strip().lower().lstrip(".")) for e in cfg.get("skip_extensions", []) if str(e).strip().strip(".")]
    for key in ("old_installers_days", "min_age_minutes"):
        try:
            cfg[key] = max(0, float(cfg.get(key, 0)))
        except (TypeError, ValueError):
            raise UserError('"%s" must be a number.' % key)
    cfg["date_prefix"] = bool(cfg.get("date_prefix"))
    cfg["folder"] = str(cfg.get("folder") or "")
    return cfg


def check_folder_name(name):
    if not isinstance(name, str) or not name.strip() or name in (".", "..") or os.path.basename(name) != name or "/" in name or "\\" in name:
        raise UserError('"%s" is not a usable folder name (no slashes, not empty).' % (name,))


def write_config(path, cfg):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def load_config(path=None):
    """Returns (config, note). The default settings file is created on first run; a --config file must already exist."""
    default = path is None
    path = path or CONFIG_PATH
    cfg, note = json.loads(json.dumps(DEFAULT_CONFIG)), ""
    if not os.path.exists(path):
        if not default:
            raise UserError("Settings file not found: %s  (create an example with --init-config %s)" % (path, shlex.quote(path)))
        try:
            write_config(path, cfg)
            note = "Created your settings file (edit it to change the categories): " + tidy(path)
        except OSError:
            pass   # read-only home: just use the built-in defaults
    else:
        try:
            with open(path, encoding="utf-8") as fh:
                user = json.load(fh)
            if not isinstance(user, dict):
                raise ValueError("top level must be an object")
        except (OSError, ValueError) as e:
            raise UserError("Couldn't read the settings file %s (%s).\nFix it, or delete it to get a fresh one. Nothing was changed." % (path, e))
        cfg.update(user)
    cfg["_path"] = path
    return validate_config(cfg), note


def save_option(cfg, key, value):
    """Remember a menu choice in the settings file (only the key that changed)."""
    cfg[key] = value
    path = cfg["_path"]
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        raw = json.loads(json.dumps(DEFAULT_CONFIG))
    raw[key] = value
    try:
        write_config(path, raw)
    except OSError as e:
        out("  (couldn't save that choice: %s)" % e)


# ---------- finding the folder ----------
def detect_downloads():
    home = os.path.expanduser("~")
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                v = os.path.expandvars(winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0])
                if os.path.isdir(v):
                    return v
        except Exception:
            pass
    else:
        cands = [os.environ.get("XDG_DOWNLOAD_DIR")]
        try:
            with open(os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "user-dirs.dirs"), encoding="utf-8") as fh:
                for line in fh:
                    m = re.match(r'\s*XDG_DOWNLOAD_DIR\s*=\s*"?([^"\n]+)"?', line)
                    if m:
                        cands.append(m.group(1).replace("$HOME", home))
        except OSError:
            pass
        for v in cands:
            if v and os.path.isdir(v) and os.path.realpath(v) != os.path.realpath(home):
                return v
    return os.path.join(home, "Downloads")


def folder_problem(folder):
    if not os.path.isdir(folder):
        return "That folder doesn't exist: " + folder
    real = os.path.realpath(folder)
    if real == os.path.realpath(os.path.expanduser("~")) or os.path.dirname(real) == real:
        return "For safety I won't sort your whole home folder or a drive root. Point me at your Downloads folder instead."
    return ""


# ---------- planning ----------
def is_hidden(entry, st):
    n = entry.name
    return (n.startswith(".") or n.startswith("~$") or n.lower() in ALWAYS_HIDDEN or bool(getattr(st, "st_file_attributes", 0) & 2))


def categorize(name, cats, fallback):
    low, best, best_len = name.lower(), fallback, 0
    for cat, exts in cats.items():
        for e in exts:
            if len(e) > best_len and low.endswith(e) and len(low) > len(e):
                best, best_len = cat, len(e)
    return best


def unique_name(directory, name, taken):
    """name, or 'name (1).ext', 'name (2).ext'... never one that exists or is already planned."""
    root, ext = os.path.splitext(name)
    if root.lower().endswith(".tar"):
        root, ext = root[:-4], ".tar" + ext
    cand, n = name, 0
    while os.path.lexists(os.path.join(directory, cand)) or os.path.join(directory, cand).lower() in taken:
        n += 1
        cand = "%s (%d)%s" % (root, n, ext)
    return cand


def build_plan(folder, cfg, date_prefix=None, old_days=None, now=None):
    now = time.time() if now is None else now
    date_prefix = cfg["date_prefix"] if date_prefix is None else date_prefix
    old_days = cfg["old_installers_days"] if old_days is None else old_days
    me = os.path.realpath(os.path.abspath(__file__)) if "__file__" in globals() else ""
    plan = {"folder": folder, "moves": [], "skipped": dict((k, []) for k, _ in REASONS)}
    taken = set()
    with os.scandir(folder) as it:
        entries = sorted(it, key=lambda e: e.name.lower())
    for e in entries:
        try:
            st = e.stat(follow_symlinks=False)
            if e.is_symlink():
                plan["skipped"]["link"].append(e.name)
            elif e.is_dir(follow_symlinks=False):
                plan["skipped"]["folder"].append(e.name)
            elif not e.is_file(follow_symlinks=False):
                plan["skipped"]["other"].append(e.name)
            elif is_hidden(e, st):
                plan["skipped"]["hidden"].append(e.name)
            elif os.path.realpath(e.path) == me:
                plan["skipped"]["self"].append(e.name)
            elif any(e.name.lower().endswith(x) for x in cfg["skip_extensions"]):
                plan["skipped"]["partial"].append(e.name)
            elif now - st.st_mtime < cfg["min_age_minutes"] * 60:
                plan["skipped"]["fresh"].append(e.name)
            else:
                cat = categorize(e.name, cfg["categories"], cfg["fallback_folder"])
                if cat == "Installers" and old_days and (now - st.st_mtime) >= old_days * 86400:
                    cat = cfg["old_installers_folder"]
                target = os.path.join(folder, cat)
                if os.path.lexists(target) and not os.path.isdir(target):
                    plan["skipped"]["blocked"].append(e.name)
                    continue
                new = e.name
                if date_prefix and not DATE_PREFIX_RE.match(new):
                    new = time.strftime("%Y-%m-%d", time.localtime(st.st_mtime)) + "_" + new
                new = unique_name(target, new, taken)
                taken.add(os.path.join(target, new).lower())
                plan["moves"].append({"src": e.path, "name": e.name, "category": cat, "dest": os.path.join(target, new), "new_name": new, "size": st.st_size})
        except OSError as err:
            plan["skipped"]["other"].append("%s (%s)" % (e.name, err.strerror or err))
    return plan


def size_text(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024.0


def show_plan(plan, limit=6):
    mv, folder = plan["moves"], plan["folder"]
    left = sum(len(v) for v in plan["skipped"].values())
    out(c("1", "\nFolder: ") + tidy(folder))
    out("%d file(s) to sort, %d left alone." % (len(mv), left))
    cats = {}
    for m in mv:
        cats.setdefault(m["category"], []).append(m)
    for cat in sorted(cats, key=lambda k: (-len(cats[k]), k)):
        items = cats[cat]
        out("\n  " + c("1;36", "%s/" % cat) + c("2", "  %d file(s), %s" % (len(items), size_text(sum(i["size"] for i in items)))))
        for m in (items if VERBOSE else items[:limit]):
            extra = c("2", "  \u2192 " + m["new_name"]) if m["new_name"] != m["name"] else ""
            out("      " + m["name"] + extra)
        if not VERBOSE and len(items) > limit:
            out(c("2", "      \u2026 and %d more" % (len(items) - limit)))
    if left:
        out(c("1", "\n  Left alone:"))
        for key, label in REASONS:
            names = plan["skipped"][key]
            if names:
                out("      %3d  %s" % (len(names), label) + (c("2", "  e.g. " + ", ".join(names[:2])) if VERBOSE or len(names) <= 2 else ""))
    if not mv:
        out(c("32", "\nNothing to sort. Your Downloads folder is already tidy."))


# ---------- doing it, and undoing it ----------
def new_log_path():
    os.makedirs(UNDO_DIR, exist_ok=True)
    base, n = "run-" + time.strftime("%Y%m%d-%H%M%S"), 0
    while True:
        p = os.path.join(UNDO_DIR, "%s-%03d.json" % (base, n))   # the counter keeps two sorts in the same second in order
        if not os.path.exists(p):
            return p
        n += 1


def write_log(path, log):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(log, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def apply_plan(plan):
    """Moves the files. Returns (moved, failed). The undo log is written even if you stop half-way (Ctrl+C)."""
    log = {"tool": TOOL, "version": VERSION, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "folder": plan["folder"], "created_dirs": [], "moves": [], "undone": None}
    path = new_log_path()
    moved, failed = 0, []
    try:
        for m in plan["moves"]:
            target = os.path.dirname(m["dest"])
            try:
                if not os.path.lexists(m["src"]):
                    raise OSError("it was moved or deleted before I got to it")
                if not os.path.isdir(target):
                    os.makedirs(target)
                    log["created_dirs"].append(target)
                dest = m["dest"]
                if os.path.lexists(dest):     # something appeared meanwhile: never overwrite
                    dest = os.path.join(target, unique_name(target, os.path.basename(dest), set()))
                shutil.move(m["src"], dest)
                log["moves"].append({"from": m["src"], "to": dest})
                moved += 1
            except OSError as e:
                failed.append((m["name"], str(e)))
    finally:
        if log["moves"] or log["created_dirs"]:
            write_log(path, log)
    return moved, failed, path


def list_logs():
    try:
        names = sorted(n for n in os.listdir(UNDO_DIR) if n.startswith("run-") and n.endswith(".json"))
    except OSError:
        return []
    return [os.path.join(UNDO_DIR, n) for n in names]


def last_log():
    for p in reversed(list_logs()):
        try:
            with open(p, encoding="utf-8") as fh:
                log = json.load(fh)
        except (OSError, ValueError):
            continue
        if not log.get("undone") and log.get("moves"):
            return p, log
    return None, None


def do_undo(path, log):
    restored, missing, errors, renamed = 0, 0, [], 0
    left = []
    for mv in reversed(log["moves"]):
        src, dst = mv["to"], mv["from"]
        try:
            if not os.path.lexists(src):
                missing += 1
                continue
            if os.path.lexists(dst):          # the old spot is taken again: keep both, never overwrite
                d = os.path.dirname(dst)
                dst = os.path.join(d, unique_name(d, os.path.basename(dst), set()))
                renamed += 1
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
            restored += 1
        except OSError as e:
            errors.append((os.path.basename(src), str(e)))
            left.append(mv)
    for d in reversed(log.get("created_dirs", [])):
        try:
            os.rmdir(d)     # only succeeds if the folder is empty
        except OSError:
            pass
    log["moves"] = list(reversed(left))
    if not left:
        log["undone"] = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        write_log(path, log)
    except OSError:
        pass
    return restored, missing, errors, renamed


def undo_flow(assume_yes=False, interactive=False):
    path, log = last_log()
    if not log:
        out(c("33", "\nThere is nothing to undo yet."))
        return 0
    out(c("1", "\nLast sort: ") + "%s \u00b7 %d file(s) moved \u00b7 folder %s" % (log["time"], len(log["moves"]), tidy(log["folder"])))
    if not assume_yes and not confirm("Put them all back where they were? (y/N): "):
        out("OK, nothing was changed.")
        return 0
    restored, missing, errors, renamed = do_undo(path, log)
    out(c("1;32", "\n\u2705 Put back %d file(s)." % restored))
    if renamed:
        out("   %d were put back with a (1) in the name because a new file now has the original name." % renamed)
    if missing:
        out("   %d file(s) were no longer in their new place (moved or renamed by you), so I left them." % missing)
    for name, err in errors:
        out(c("33", "   Couldn't restore %s: %s" % (name, err)))
    return 1 if errors else 0


# ---------- scheduling ----------
def run_command(folder, cfg):
    parts = [sys.executable, os.path.abspath(__file__), "--yes", "--quiet", "--path", folder]
    if cfg.get("_path") and os.path.abspath(cfg["_path"]) != os.path.abspath(CONFIG_PATH):
        parts += ["--config", os.path.abspath(cfg["_path"])]
    return parts


def schedule_text(folder, cfg, hhmm="09:00"):
    h, m = hhmm.split(":")
    parts = run_command(folder, cfg)
    lines = []
    if os.name == "nt":
        tr = subprocess.list2cmdline(parts).replace('"', '\\"')
        lines += ["Windows (Task Scheduler). Open Command Prompt, paste this one line and press Enter:", "",
                  '  schtasks /Create /SC DAILY /ST %s /TN "Downloads Auto-Sorter" /TR "%s"' % (hhmm, tr), "",
                  "  Remove it later with:   schtasks /Delete /TN \"Downloads Auto-Sorter\" /F",
                  "  Tip: use pythonw.exe instead of python.exe to run it without a window."]
    elif sys.platform == "darwin":
        plist = os.path.expanduser("~/Library/LaunchAgents/com.downloads-sorter.daily.plist")
        args = "".join("    <string>%s</string>\n" % p.replace("&", "&amp;").replace("<", "&lt;") for p in parts)
        lines += ["macOS (launchd). Save this as  %s" % plist, "",
                  '<?xml version="1.0" encoding="UTF-8"?>',
                  '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">',
                  '<plist version="1.0"><dict>', "  <key>Label</key><string>com.downloads-sorter.daily</string>",
                  "  <key>ProgramArguments</key><array>", args.rstrip("\n"), "  </array>",
                  "  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>%d</integer><key>Minute</key><integer>%d</integer></dict>" % (int(h), int(m)),
                  "</dict></plist>", "", "Then turn it on with:", "  launchctl bootstrap gui/$(id -u) " + shlex.quote(plist),
                  "Turn it off with:", "  launchctl bootout gui/$(id -u) " + shlex.quote(plist),
                  "Note: macOS may ask you to allow access to your Downloads folder the first time it runs."]
    else:
        lines += ["Linux / macOS (cron). Run  crontab -e  and add this line:", "", "  %s %s * * * %s %s" % (int(m), int(h), " ".join(shlex.quote(p) for p in parts), CRON_MARK), "",
                  "Or let me add it for you from the menu (Set up a daily schedule > 2)."]
    return lines


def crontab_lines():
    r = subprocess.run(["crontab", "-l"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    return r.stdout.splitlines() if r.returncode == 0 else []


def cron_write(lines):
    subprocess.run(["crontab", "-"], input="".join(l + "\n" for l in lines), universal_newlines=True, check=True)


def install_cron(folder, cfg, hhmm):
    h, m = hhmm.split(":")
    line = "%d %d * * * %s %s" % (int(m), int(h), " ".join(shlex.quote(p) for p in run_command(folder, cfg)), CRON_MARK)
    cur = [l for l in crontab_lines() if CRON_MARK not in l]
    cron_write(cur + [line])
    return line


def remove_cron():
    cur = crontab_lines()
    keep = [l for l in cur if CRON_MARK not in l]
    if len(keep) == len(cur):
        return False
    cron_write(keep)
    return True


# ---------- the guided menu ----------
GLYPHS = {"D": "████ |█   █|█   █|█   █|████ ", "O": " ███ |█   █|█   █|█   █| ███ ", "W": "█   █|█   █|█ █ █|██ ██|█   █",
          "N": "█   █|██  █|█ █ █|█  ██|█   █", "L": "█    |█    |█    |█    |█████", "A": " ███ |█   █|█████|█   █|█   █",
          "S": " ████|█    | ███ |    █|████ "}


def banner():
    cols = shutil.get_terminal_size((80, 20)).columns
    if sys.stdout.isatty() and not QUIET and cols >= 66:
        out("")
        for i in range(5):
            out(c("36" if i < 3 else "32", "  " + "  ".join(GLYPHS[ch].split("|")[i] for ch in "DOWNLOADS")))
        out(c("1;36", "\n  Downloads Auto-Sorter") + c("2", "  v%s" % VERSION))
        out(c("2", "  Never deletes \u2022 Never overwrites \u2022 Undo any time \u2022 Nothing leaves your computer"))
        out(c("2", "  " + CREDIT))
    else:
        out(c("1;36", "\n  \U0001F4C2 %s" % TOOL) + c("2", "  v%s \u00b7 never deletes, always undoable" % VERSION))
        out(c("2", "     " + CREDIT))


def ask(prompt, default=""):
    try:
        return input(prompt).strip() or default
    except EOFError:
        raise KeyboardInterrupt


def confirm(prompt):
    return ask(prompt).lower() in ("y", "yes")


def choose(prompt, valid, default):
    while True:
        v = ask(prompt, default)
        if v in valid:
            return v
        out("  Please type one of: " + ", ".join(valid))


def get_plan(folder, cfg, opts):
    problem = folder_problem(folder)
    if problem:
        raise UserError(problem)
    return build_plan(folder, cfg, date_prefix=opts.get("date_prefix"), old_days=opts.get("old_days"))


def sort_flow(folder, cfg, opts, assume_yes):
    plan = get_plan(folder, cfg, opts)
    show_plan(plan)
    if not plan["moves"]:
        return 0
    if not assume_yes and not confirm(c("1", "\nMove these %d file(s) now? Nothing is deleted and you can undo. (y/N): " % len(plan["moves"]))):
        out("OK, nothing was moved.")
        return 0
    moved, failed, logpath = apply_plan(plan)
    out(c("1;32", "\n\u2705 Sorted %d file(s)." % moved) + c("2", "  Undo any time."))
    out(c("2", "   Undo log: " + tidy(logpath)))
    for name, err in failed:
        out(c("33", "   Couldn't move %s: %s" % (name, err)))
    out(c("2", "   Changed your mind? Run again and choose \"Undo\" (or use --undo)."))
    return 1 if failed else 0


def schedule_menu(folder, cfg):
    out(c("1", "\nSet up a daily schedule"))
    out(c("2", "  It runs the sorter by itself once a day (it only ever moves files, never deletes)."))
    out("\n  1) Show me exactly how, for my computer")
    can_cron = os.name != "nt" and shutil.which("crontab")
    if can_cron:
        out("  2) Add it to cron for me  (asks you first)")
        out("  3) Remove it from cron")
    out("  %d) Back" % (4 if can_cron else 2))
    valid = ("1", "2", "3", "4") if can_cron else ("1", "2")
    ch = choose("\nChoose [1]: ", valid, "1")
    if ch == ("4" if can_cron else "2"):
        return
    if ch == "3":
        out("Removed the cron line." if remove_cron() else "I didn't find a Downloads Auto-Sorter line in cron.")
        return
    while True:
        t = ask("What time each day? 24-hour HH:MM [09:00]: ", "09:00")
        if re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", t):
            break
        out("  Please type a time like 09:00 or 18:30.")
    t = "%02d:%s" % (int(t.split(":")[0]), t.split(":")[1])
    if ch == "1":
        out("")
        for line in schedule_text(folder, cfg, t):
            out("  " + line)
        return
    out("\nThis will add one line to your crontab:\n  " + c("2", " ".join(shlex.quote(p) for p in run_command(folder, cfg)) + " " + CRON_MARK))
    if confirm("Add it? (y/N): "):
        try:
            line = install_cron(folder, cfg, t)
            out(c("1;32", "\u2705 Added. It will run every day at %s. Remove it from this menu any time." % t))
        except (OSError, subprocess.CalledProcessError) as e:
            out(c("33", "Couldn't edit cron (%s). Use option 1 to see how to do it by hand." % e))
    else:
        out("OK, nothing was changed.")


def options_menu(folder, cfg):
    """Returns the (possibly changed) folder."""
    while True:
        out(c("1", "\nOptions"))
        out("  1) Downloads folder:        %s" % tidy(folder))
        out("  2) Date prefix on names:    %s   (2026-12-14_report.pdf)" % ("ON" if cfg["date_prefix"] else "off"))
        days = int(cfg["old_installers_days"]) if cfg["old_installers_days"] == int(cfg["old_installers_days"]) else cfg["old_installers_days"]
        out("  3) Old installers folder:   %s   (installers older than N days go to \"%s\" for you to review)" % ("after %s days" % days if days else "off", cfg["old_installers_folder"]))
        out("  4) Where is my settings file?")
        out("  5) Back")
        ch = choose("\nChoose [5]: ", tuple("12345"), "5")
        if ch == "5":
            return folder
        if ch == "1":
            v = os.path.abspath(os.path.expanduser(ask("  Folder (Enter keeps the current one): ", folder)))
            problem = folder_problem(v)
            if problem:
                out("  " + problem)
            else:
                folder = v
                save_option(cfg, "folder", v)
                out(c("32", "  Saved."))
        elif ch == "2":
            save_option(cfg, "date_prefix", not cfg["date_prefix"])
            out(c("32", "  Date prefix is now %s." % ("ON" if cfg["date_prefix"] else "off")))
        elif ch == "3":
            v = ask("  Move installers older than how many days? (0 = off) [%s]: " % days, str(days))
            try:
                n = int(v)
                if n < 0:
                    raise ValueError
                save_option(cfg, "old_installers_days", n)
                out(c("32", "  Saved: " + ("off" if n == 0 else "installers older than %d days will go to \"%s\"." % (n, cfg["old_installers_folder"]))))
            except ValueError:
                out("  Please type a whole number such as 30 (or 0 to turn it off).")
        else:
            out("\n  " + tidy(cfg["_path"]))
            out(c("2", "  Open it in any text editor to change which extensions go in which folder. Save, then run me again."))


def menu(folder, cfg):
    while True:
        out(c("1", "\nFolder: ") + tidy(folder) + c("2", "   (change it in Options)"))
        out(c("1", "What would you like to do?"))
        for line in ("1) Preview what would be sorted   (safe: nothing moves)  \u2190 start here", "2) Sort my Downloads now",
                     "3) Undo the last sort", "4) Set up a daily schedule", "5) Options", "6) Quit"):
            out("  " + line)
        ch = choose("\nType a number and press Enter [1]: ", tuple("123456"), "1")
        try:
            if ch == "1":
                show_plan(get_plan(folder, cfg, {}))
                out(c("2", "\nNothing was moved. Choose 2 when you're happy with this."))
            elif ch == "2":
                sort_flow(folder, cfg, {}, False)
            elif ch == "3":
                undo_flow()
            elif ch == "4":
                schedule_menu(folder, cfg)
            elif ch == "5":
                folder = options_menu(folder, cfg)
            else:
                return
        except UserError as e:
            out(c("33", "\n" + str(e)))


def main(argv=None):
    global COLOUR, QUIET, VERBOSE
    ap = argparse.ArgumentParser(description="%s - tidy your Downloads folder into neat sub-folders. Never deletes, never overwrites, fully undoable.\n%s\n\n"
                                 "Run with no arguments for a guided menu." % (TOOL, CREDIT), formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="With any option but no --yes, it shows a preview and asks before moving anything.   " + CREDIT)
    ap.add_argument("--version", action="version", version="%s %s - %s" % (TOOL, VERSION, CREDIT))
    ap.add_argument("--path", help="folder to sort (default: your Downloads folder)")
    ap.add_argument("--config", help="use this settings file (default: %s)" % tidy(CONFIG_PATH))
    ap.add_argument("--dry-run", action="store_true", help="preview only: show what would move, change nothing")
    ap.add_argument("--yes", "-y", action="store_true", help="don't ask, just sort (handy for schedules)")
    ap.add_argument("--undo", action="store_true", help="put back everything the last sort moved")
    ap.add_argument("--date-prefix", action="store_true", help="rename moved files to YYYY-MM-DD_name (date the file was last changed)")
    ap.add_argument("--old-installers", type=int, metavar="DAYS", help="send installers older than DAYS days to an 'Old installers' folder")
    ap.add_argument("--schedule", action="store_true", help="print how to run this every day on your system")
    ap.add_argument("--init-config", nargs="?", const="", metavar="FILE", help="write an example settings file (default location if no FILE) and exit")
    ap.add_argument("--verbose", "-v", action="store_true", help="list every file in the preview")
    ap.add_argument("--quiet", "-q", action="store_true", help="print nothing unless something moved or went wrong")
    ap.add_argument("--no-colour", "--no-color", action="store_true", help="plain text, no colours")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    QUIET, VERBOSE = a.quiet, a.verbose
    COLOUR = enable_vt() and not a.no_colour and not os.environ.get("NO_COLOR") and sys.stdout.isatty()
    interactive = argv is None and len(sys.argv) == 1 and sys.stdin.isatty() and sys.stdout.isatty()
    try:
        if a.init_config is not None:
            target = a.init_config or CONFIG_PATH
            if os.path.exists(target):
                raise UserError("%s already exists, so I left it alone." % target)
            write_config(target, DEFAULT_CONFIG)
            print("Wrote an example settings file: " + target)
            return 0
        cfg, note = load_config(a.config)
        folder = os.path.abspath(os.path.expanduser(a.path or cfg["folder"] or detect_downloads()))
        opts = {"date_prefix": True if a.date_prefix else None, "old_days": a.old_installers}
        if interactive:
            banner()
            if note:
                out(c("2", "\n" + note))
            menu(folder, cfg)
            out("\nBye! Nothing is ever deleted, and \"Undo\" is always there.")
            out(c("2", CREDIT))
            ask("\nPress Enter to exit...")
            return 0
        if not a.quiet:
            banner()
        if a.schedule:
            for line in schedule_text(folder, cfg):
                out(line)
            return 0
        if a.undo:
            return undo_flow(assume_yes=a.yes)
        plan = get_plan(folder, cfg, opts)
        if a.quiet and a.yes:
            moved, failed, _ = apply_plan(plan)
            QUIET = False
            if moved:
                print("Downloads Auto-Sorter: sorted %d file(s) in %s" % (moved, folder))
            for name, err in failed:
                print("Couldn't move %s: %s" % (name, err), file=sys.stderr)
            return 1 if failed else 0
        show_plan(plan)
        if a.dry_run or not plan["moves"]:
            if a.dry_run:
                out(c("2", "\nDry run: nothing was moved."))
            return 0
        if not a.yes:
            if not (sys.stdin.isatty() and sys.stdout.isatty()):
                out(c("2", "\nPreview only (not a terminal). Add --yes to sort."))
                return 0
            if not confirm(c("1", "\nMove these %d file(s) now? Nothing is deleted and you can undo. (y/N): " % len(plan["moves"]))):
                out("OK, nothing was moved.")
                return 0
        moved, failed, logpath = apply_plan(plan)
        out(c("1;32", "\n\u2705 Sorted %d file(s)." % moved) + c("2", "  Undo any time with --undo."))
        out(c("2", "   Undo log: " + tidy(logpath)))
        for name, err in failed:
            out(c("33", "   Couldn't move %s: %s" % (name, err)))
        return 1 if failed else 0
    except UserError as e:
        print("\n" + str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped. Anything already moved can be undone with --undo.")
        sys.exit(130)
