# Downloads Auto-Sorter

A free, single-file tool that tidies your **Downloads folder** into neat sub-folders (Images, PDFs, Documents, Installers and more). Download it, run it and **pick from a menu**. There is nothing to install and nothing to type.

**It never deletes anything, never overwrites a file, and every sort can be undone with one choice.**

Built by **Muhammad Hussain** · [linkedin.com/in/mhussain360](https://www.linkedin.com/in/mhussain360). If it saves you a headache, share it.

![The guided menu](screenshots/menu.png)

## Quick start

You need Python 3.8 or newer (already on most Macs and Linux machines; on Windows get it from [python.org](https://www.python.org/downloads/)). There is nothing else to install: it uses only Python's standard library.

**Mac or Linux**: paste this one line into Terminal:

```bash
curl -O https://raw.githubusercontent.com/mhussain0077/downloads-autosort/main/sort_downloads.py && python3 sort_downloads.py
```

**Windows**: download [sort_downloads.py](https://raw.githubusercontent.com/mhussain0077/downloads-autosort/main/sort_downloads.py) (right-click, Save link as), then **double-click it**. A window opens with the menu and stays open until you press Enter. If double-clicking does nothing, open PowerShell in the folder and run `python sort_downloads.py`.

You can also click **Code, Download ZIP** on the repository page and run the unzipped file.

Then it is three steps:

1. Choose **1) Preview**. It shows what would move and changes nothing.
2. Choose **2) Sort my Downloads now** and answer **y**.
3. Changed your mind? Choose **3) Undo the last sort**.

## The menu

```text
What would you like to do?
  1) Preview what would be sorted   (safe: nothing moves)  <- start here
  2) Sort my Downloads now
  3) Undo the last sort
  4) Set up a daily schedule
  5) Options
  6) Quit
```

It finds your Downloads folder by itself (on Windows it asks the system where yours really is, so a moved Downloads folder works too). **Options** lets you change the folder, switch on date prefixes and turn on the old-installers clean-up.

### Preview first

![Preview of a sort](screenshots/preview.png)

### Before and after

![Before and after](screenshots/before_after.png)

### Sort, then undo

![Sort and undo](screenshots/sort_and_undo.png)

## Is it safe?

Yes. It was built to be boring and careful:

- **Never deletes.** It only moves files into folders inside the folder you point it at. (When you undo, it removes only the empty folders it created itself.)
- **Never overwrites.** If a file with the same name is already there, the new one becomes `report (1).pdf`, `report (2).pdf` and so on.
- **Skips unfinished downloads**: `.crdownload`, `.part`, `.download`, `.tmp` (and a couple more).
- **Skips hidden files** (anything starting with a dot, Windows hidden files, `desktop.ini`, `Thumbs.db`) and **anything changed in the last 2 minutes**, in case it is still being saved or used.
- **Only touches the top level.** Folders you already have in Downloads are left exactly as they are, and it never looks inside them. Shortcuts and symlinks are left alone too.
- **Won't run on your home folder or a drive root**, in case a wrong path is given.
- **No network.** It never connects to the internet, has no telemetry and installs nothing.
- **One readable file.** Open `sort_downloads.py` and read it before you run it.
- If the script itself is sitting in your Downloads folder, it leaves itself alone.

## Undo

Every real sort writes a small log (JSON) to `~/.downloads-sorter/undo/`. **Undo the last sort** (or `--undo`) moves every file back to its original name and place, with its original modified time. In the tests, a fake Downloads folder came back byte for byte, name for name.

Edge cases are handled without overwriting anything: if a new file has taken an old name since, the restored file comes back as `name (1).ext`; if you have moved or deleted a file yourself, it is skipped and reported. You can undo several sorts, one after another, newest first.

## Daily schedule

Choose **4) Set up a daily schedule**. It asks what time you want, then either shows you the exact steps for your computer or, on Mac and Linux, **adds a cron line for you after you confirm**. The same menu removes it again. You can also print the instructions with `--schedule`.

| System | How |
|---|---|
| Windows | Task Scheduler: the menu prints one `schtasks /Create ...` line to paste into Command Prompt |
| macOS | launchd: the menu prints the exact `.plist` file and the `launchctl` commands (cron works too) |
| Linux | cron: the menu prints the line, or adds it for you after you say yes |

Scheduled runs use `--yes --quiet`: they sort without asking and stay silent unless something moved or went wrong.

## Options and settings

- **Date prefix** (off by default): renames files as they move, like `2026-12-14_invoice.pdf` (the date the file was last changed). Turn on in Options or with `--date-prefix`.
- **Old installers** (off by default): installers (`.dmg`, `.exe`, `.msi`, `.pkg`, `.deb` and friends) older than N days go to an **Old installers** folder for you to review, instead of Installers. It never deletes them. Turn on in Options or with `--old-installers 30`.

The first time you run it, it creates a settings file at `~/.downloads-sorter/config.json` (or use `--init-config` to write an example file). Open it in any text editor to change which extensions go in which folder:

```json
{
  "folder": "",
  "date_prefix": false,
  "old_installers_days": 0,
  "min_age_minutes": 2,
  "fallback_folder": "Other",
  "skip_extensions": [".crdownload", ".part", ".download", ".tmp"],
  "categories": {
    "Images": [".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic"],
    "PDFs": [".pdf"],
    "Design": [".psd", ".ai", ".fig", ".sketch", ".svg"]
  }
}
```

The default categories are Images, Videos, Audio, PDFs, Documents, Spreadsheets, Presentations, Archives, Installers, Code, Fonts and Design; anything else goes to **Other**. Add your own (for example a `"Receipts": [".ofx"]` category) and it just works. A bad settings file never causes damage: you get a plain-English message and nothing is moved.

## For power users

```text
python3 sort_downloads.py                       guided menu
python3 sort_downloads.py --dry-run             preview only
python3 sort_downloads.py --yes                 sort without asking
python3 sort_downloads.py --undo                undo the last sort
python3 sort_downloads.py --path ~/Desktop      sort another folder
python3 sort_downloads.py --config my.json      use another settings file
python3 sort_downloads.py --date-prefix --old-installers 30
python3 sort_downloads.py --schedule            how to run it every day
python3 sort_downloads.py --verbose             list every file in the preview
python3 sort_downloads.py --help
```

With any option but no `--yes`, it shows a preview and asks before moving anything (when it is not in a terminal it only previews).

## Tested on

I tested it on Linux with Python 3.8 and Python 3.13: an automated test suite (`python3 -m unittest discover -s tests`), a fake Downloads folder with 40+ mixed files (name clashes, partial downloads, hidden files, fresh files, existing sub-folders, a symlink), sort then undo with an exact before-and-after comparison, and the guided menu driven through a real pseudo-terminal. The Windows and macOS code paths (finding your Downloads folder, Task Scheduler and launchd instructions) use standard Python and are written carefully, but I have not run them on real Windows or macOS machines yet. If something looks off on yours, please open an issue.

## Licence

MIT. See [LICENSE](LICENSE).

---

Built by **Muhammad Hussain** · [linkedin.com/in/mhussain360](https://www.linkedin.com/in/mhussain360)
