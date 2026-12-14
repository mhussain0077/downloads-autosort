"""Tests for sort_downloads.py. Run:  python3 -m unittest discover -s tests -v
Builds fake Downloads folders in a temp directory and never touches your real files or settings."""
import hashlib, json, os, shutil, subprocess, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "sort_downloads.py")
OLD = time.time() - 3 * 86400


def rd(path, mode="rb"):
    with open(path, mode) as fh:
        return fh.read()


def wr(path, text):
    with open(path, "w") as fh:
        fh.write(text)


def put(folder, rel, data=None, age=OLD):
    p = os.path.join(folder, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as fh:
        fh.write(data if data is not None else ("content of " + rel).encode())
    os.utime(p, (age, age))
    return p


def fake_downloads(folder):
    """48 top-level entries: normal files, name clashes, partial/hidden/fresh files, sub-folders, a symlink, and a copy of the script."""
    names = ("beach.jpg sunset.PNG logo.svg mockup.psd icon.ai holiday.mp4 clip.mov song.mp3 voice.m4a invoice.pdf cv.pdf notes.txt letter.docx "
             "budget.xlsx data.csv deck.pptx keynote.key backup.zip bundle.tar.gz photos.rar setup.exe app.dmg tool.msi pkg.pkg thing.deb script.py "
             "page.html config.json font.ttf brand.otf README LICENSE weird.unknownext archive.7z movie.mkv photo.jpg report.pdf").split()
    for n in names:
        put(folder, n)
    put(folder, "old-setup.exe", age=time.time() - 90 * 86400)       # an old installer
    put(folder, "Movie.part"); put(folder, "x.crdownload"); put(folder, "Unconfirmed 1.crdownload"); put(folder, "y.download"); put(folder, "z.tmp")
    put(folder, ".DS_Store"); put(folder, ".env"); put(folder, ".hidden.jpg")
    put(folder, "just-now.jpg", age=time.time()); put(folder, "one-minute-old.pdf", age=time.time() - 60)
    # existing sub-folders (never touched, never entered) with name-clash targets inside
    put(folder, "Images/photo.jpg", b"EXISTING photo"); put(folder, "PDFs/report.pdf", b"EXISTING report"); put(folder, "PDFs/report (1).pdf", b"EXISTING report 1")
    put(folder, "Projects/readme.md"); put(folder, "Projects/deep/image.png"); put(folder, "Stuff/loose.jpg")
    os.symlink("beach.jpg", os.path.join(folder, "link-to-beach.jpg"))
    shutil.copy(SCRIPT, os.path.join(folder, "sort_downloads.py"))     # users often keep the script in Downloads
    os.utime(os.path.join(folder, "sort_downloads.py"), (OLD, OLD))


def snapshot(folder):
    files, dirs, links = {}, set(), {}
    for root, ds, fs in os.walk(folder):
        for d in ds:
            full = os.path.join(root, d)
            (links.__setitem__(os.path.relpath(full, folder), os.readlink(full)) if os.path.islink(full) else dirs.add(os.path.relpath(full, folder)))
        for f in fs:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, folder)
            if os.path.islink(full):
                links[rel] = os.readlink(full)
            else:
                with open(full, "rb") as fh:
                    files[rel] = (os.path.getsize(full), os.stat(full).st_mtime_ns, hashlib.sha1(fh.read()).hexdigest())
    return files, dirs, links


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dsort-")
        self.dl = os.path.join(self.tmp, "Downloads")
        os.makedirs(self.dl)
        self.home = os.path.join(self.tmp, "appdata")
        self.env = dict(os.environ, DOWNLOADS_SORTER_HOME=self.home, NO_COLOR="1", HOME=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_tool(self, *args, **kw):
        script = kw.pop("script", SCRIPT)
        r = subprocess.run([sys.executable, script] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, env=kw.pop("env", self.env), **kw)
        return r

    def exists(self, *rel):
        return os.path.lexists(os.path.join(self.dl, *rel))


class FullCycle(Base):
    def setUp(self):
        Base.setUp(self)
        fake_downloads(self.dl)
        self.before = snapshot(self.dl)

    def run_tool(self, *args, **kw):
        return Base.run_tool(self, *args, script=os.path.join(self.dl, "sort_downloads.py"), **kw)

    def test_counts(self):
        top = os.listdir(self.dl)
        self.assertGreaterEqual(len(top), 40)

    def test_preview_changes_nothing(self):
        for args in (["--dry-run"], [], ["--dry-run", "--verbose"]):       # no --yes and no terminal = preview only
            r = self.run_tool("--path", self.dl, *args)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(snapshot(self.dl), self.before)
        self.assertIn("left alone", r.stdout.lower())
        self.assertEqual(os.listdir(os.path.join(self.home, "undo")) if os.path.isdir(os.path.join(self.home, "undo")) else [], [])

    def test_sort_then_undo_restores_exactly(self):
        r = self.run_tool("--path", self.dl, "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        files, dirs, links = snapshot(self.dl)
        # nothing deleted, nothing overwritten: every original byte still exists somewhere
        self.assertEqual(sorted(v[2] for v in files.values()), sorted(v[2] for v in self.before[0].values()))
        # destinations
        self.assertTrue(self.exists("Images", "beach.jpg") and self.exists("Images", "sunset.PNG") and self.exists("Images", "photo (1).jpg"))
        self.assertTrue(self.exists("PDFs", "report (2).pdf") and self.exists("PDFs", "invoice.pdf") and self.exists("PDFs", "cv.pdf"))
        self.assertEqual(rd(os.path.join(self.dl, "Images", "photo.jpg")), b"EXISTING photo")
        self.assertEqual(rd(os.path.join(self.dl, "PDFs", "report.pdf")), b"EXISTING report")
        for rel in ("Design/logo.svg", "Design/mockup.psd", "Design/icon.ai", "Videos/holiday.mp4", "Audio/song.mp3", "Documents/notes.txt", "Spreadsheets/data.csv",
                    "Presentations/deck.pptx", "Archives/bundle.tar.gz", "Archives/backup.zip", "Installers/setup.exe", "Installers/old-setup.exe", "Code/script.py",
                    "Fonts/font.ttf", "Other/README", "Other/LICENSE", "Other/weird.unknownext"):
            self.assertTrue(self.exists(*rel.split("/")), rel)
        # skipped things are exactly where they were
        for rel in ("Movie.part", "x.crdownload", "y.download", "z.tmp", ".DS_Store", ".env", ".hidden.jpg", "just-now.jpg", "one-minute-old.pdf",
                    "link-to-beach.jpg", "sort_downloads.py", "Projects/readme.md", "Projects/deep/image.png", "Stuff/loose.jpg", "Unconfirmed 1.crdownload"):
            self.assertTrue(self.exists(*rel.split("/")), "should have been left alone: " + rel)
        self.assertFalse(self.exists("Images", "just-now.jpg"))
        self.assertFalse(self.exists("Other", "Movie.part"))
        self.assertEqual(links, self.before[2])
        # a second run finds nothing new to do
        r2 = self.run_tool("--path", self.dl, "--yes")
        self.assertIn("Nothing to sort", r2.stdout)
        # undo
        r3 = self.run_tool("--path", self.dl, "--undo", "--yes")
        self.assertEqual(r3.returncode, 0, r3.stderr + r3.stdout)
        self.assertEqual(snapshot(self.dl), self.before)       # same files, same bytes, same modified times, same folders
        self.assertIn("nothing to undo", self.run_tool("--undo", "--yes").stdout.lower())

    def test_date_prefix_and_old_installers(self):
        r = self.run_tool("--path", self.dl, "--yes", "--date-prefix", "--old-installers", "30")
        self.assertEqual(r.returncode, 0, r.stderr)
        day = time.strftime("%Y-%m-%d", time.localtime(OLD))
        self.assertTrue(self.exists("Images", day + "_beach.jpg"), os.listdir(os.path.join(self.dl, "Images")))
        self.assertTrue(self.exists("Old installers", time.strftime("%Y-%m-%d", time.localtime(time.time() - 90 * 86400)) + "_old-setup.exe"))
        self.assertTrue(self.exists("Installers", day + "_setup.exe"))
        self.assertEqual(self.run_tool("--path", self.dl, "--undo", "--yes").returncode, 0)
        self.assertEqual(snapshot(self.dl), self.before)

    def test_undo_when_old_spot_is_taken_or_file_missing(self):
        self.run_tool("--path", self.dl, "--yes")
        put(self.dl, "beach.jpg", b"NEW file with the old name")      # appears after the sort
        os.remove(os.path.join(self.dl, "Audio", "song.mp3"))         # user deleted one themselves
        r = self.run_tool("--undo", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(rd(os.path.join(self.dl, "beach.jpg")), b"NEW file with the old name")
        self.assertTrue(self.exists("beach (1).jpg"))
        self.assertIn("no longer in their new place", r.stdout)
        self.assertFalse(self.exists("Audio"))           # emptied folder the tool created is tidied away

    def test_two_sorts_undo_newest_first(self):
        self.run_tool("--path", self.dl, "--yes")
        mid = snapshot(self.dl)
        put(self.dl, "later.jpg"); put(self.dl, "later.pdf")
        self.run_tool("--path", self.dl, "--yes")
        self.assertTrue(self.exists("Images", "later.jpg"))
        self.run_tool("--undo", "--yes")
        self.assertTrue(self.exists("later.jpg") and not self.exists("Images", "later.jpg"))
        self.assertEqual(sorted(mid[0]), sorted(k for k in snapshot(self.dl)[0] if not k.startswith("later")))
        self.run_tool("--undo", "--yes")
        self.assertTrue(self.exists("later.jpg") and self.exists("later.pdf"))
        os.remove(os.path.join(self.dl, "later.jpg")); os.remove(os.path.join(self.dl, "later.pdf"))
        self.assertEqual(snapshot(self.dl), self.before)

    def test_undo_keeps_log_until_all_restored(self):
        self.run_tool("--path", self.dl, "--yes")
        self.run_tool("--undo", "--yes")
        self.assertIn("nothing to undo", self.run_tool("--undo", "--yes").stdout.lower())


class Safety(Base):
    def test_refuses_home_and_root(self):
        r = self.run_tool("--path", self.tmp, "--yes")
        self.assertEqual(r.returncode, 2)
        self.assertIn("won't sort", r.stderr)
        self.assertEqual(self.run_tool("--path", os.path.abspath(os.sep), "--yes").returncode, 2)
        self.assertEqual(self.run_tool("--path", os.path.join(self.tmp, "nope"), "--yes").returncode, 2)

    def test_fresh_and_partial_only(self):
        put(self.dl, "a.jpg", age=time.time()); put(self.dl, "b.crdownload")
        r = self.run_tool("--path", self.dl, "--yes")
        self.assertIn("Nothing to sort", r.stdout)
        self.assertEqual(sorted(os.listdir(self.dl)), ["a.jpg", "b.crdownload"])

    def test_name_clash_inside_one_run_and_prefix_collision(self):
        put(self.dl, "a.txt"); put(self.dl, "A.TXT", b"other"); put(self.dl, "Documents/a.txt", b"exists")
        self.assertEqual(self.run_tool("--path", self.dl, "--yes").returncode, 0)
        files = sorted(os.listdir(os.path.join(self.dl, "Documents")))
        self.assertEqual(len(files), 3, files)
        self.assertEqual(rd(os.path.join(self.dl, "Documents", "a.txt")), b"exists")

    def test_target_name_is_a_file(self):
        put(self.dl, "Images", b"i am a file"); put(self.dl, "x.jpg")
        r = self.run_tool("--path", self.dl, "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.exists("x.jpg"))            # left alone: its target folder name is taken by a file
        self.assertEqual(rd(os.path.join(self.dl, "Other", "Images")), b"i am a file")   # the extension-less file itself was sorted into Other

    def test_script_inside_folder_is_skipped(self):
        copy = os.path.join(self.dl, "sort_downloads.py")
        shutil.copy(SCRIPT, copy); os.utime(copy, (OLD, OLD)); put(self.dl, "a.jpg")
        r = self.run_tool("--yes", "--path", self.dl, script=copy)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(copy)); self.assertTrue(self.exists("Images", "a.jpg"))

    def test_unwritable_target_is_reported_not_fatal(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root ignores permissions")
        put(self.dl, "a.jpg"); put(self.dl, "b.pdf"); os.makedirs(os.path.join(self.dl, "Images")); os.chmod(os.path.join(self.dl, "Images"), 0o500)
        try:
            r = self.run_tool("--path", self.dl, "--yes")
            self.assertEqual(r.returncode, 1)
            self.assertTrue(self.exists("a.jpg") and self.exists("PDFs", "b.pdf"))
        finally:
            os.chmod(os.path.join(self.dl, "Images"), 0o700)


class Config(Base):
    def test_first_run_creates_config_and_custom_categories_work(self):
        put(self.dl, "a.jpg")
        r = self.run_tool("--path", self.dl, "--dry-run")
        cfgp = os.path.join(self.home, "config.json")
        self.assertTrue(os.path.exists(cfgp))
        cfg = json.loads(rd(cfgp, "r"))
        cfg["categories"]["Memes"] = [".jpg"]
        del cfg["categories"]["Images"]
        mine = os.path.join(self.tmp, "mine.json"); wr(mine, json.dumps(cfg))
        self.assertEqual(self.run_tool("--path", self.dl, "--yes", "--config", mine).returncode, 0)
        self.assertTrue(self.exists("Memes", "a.jpg"))

    def test_bad_config_is_a_friendly_error(self):
        os.makedirs(self.home); wr(os.path.join(self.home, "config.json"), "{ not json")
        r = self.run_tool("--path", self.dl, "--yes")
        self.assertEqual(r.returncode, 2); self.assertIn("Nothing was changed", r.stderr); self.assertNotIn("Traceback", r.stderr)
        bad = os.path.join(self.tmp, "bad.json"); wr(bad, json.dumps({"categories": {"../evil": [".jpg"]}}))
        r = self.run_tool("--path", self.dl, "--config", bad, env=self.env)
        self.assertEqual(r.returncode, 2); self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(self.run_tool("--config", os.path.join(self.tmp, "missing.json")).returncode, 2)

    def test_init_config_and_credits(self):
        p = os.path.join(self.tmp, "example.json")
        self.assertEqual(self.run_tool("--init-config", p).returncode, 0)
        self.assertIn("linkedin.com/in/mhussain360", rd(p, "r"))
        self.assertIn("linkedin.com/in/mhussain360", self.run_tool("--help").stdout)
        self.assertIn("Muhammad Hussain", self.run_tool("--version").stdout)
        self.assertIn("linkedin.com/in/mhussain360", self.run_tool("--dry-run", "--path", self.dl).stdout)

    def test_schedule_text(self):
        r = self.run_tool("--schedule", "--path", self.dl)
        self.assertIn("crontab -e", r.stdout); self.assertIn("--yes --quiet", r.stdout)


class Cron(Base):
    def test_install_and_remove_with_a_fake_crontab(self):
        import sort_downloads as sd
        bindir = os.path.join(self.tmp, "bin"); os.makedirs(bindir); store = os.path.join(self.tmp, "cron.txt")
        fake = os.path.join(bindir, "crontab")
        wr(fake, '#!/bin/sh\nif [ "$1" = "-l" ]; then [ -f "%s" ] && cat "%s" || { echo "no crontab" >&2; exit 1; }; else cat > "%s"; fi\n' % (store, store, store))
        os.chmod(fake, 0o755)
        old = os.environ["PATH"]; os.environ["PATH"] = bindir + os.pathsep + old
        try:
            wr(store, "0 1 * * * echo keep-me\n")
            cfg, _ = sd.load_config(os.path.join(self.tmp, "c.json")) if os.path.exists(os.path.join(self.tmp, "c.json")) else (None, None)
            sd.write_config(os.path.join(self.tmp, "c.json"), sd.DEFAULT_CONFIG); cfg, _ = sd.load_config(os.path.join(self.tmp, "c.json"))
            line = sd.install_cron("/tmp/x y", cfg, "18:30")
            text = rd(store, "r")
            self.assertIn("keep-me", text); self.assertIn("30 18 * * *", text); self.assertIn("'/tmp/x y'", text)
            sd.install_cron("/tmp/x y", cfg, "07:05")
            self.assertEqual(rd(store, "r").count(sd.CRON_MARK), 1)       # replaced, not duplicated
            self.assertTrue(sd.remove_cron())
            self.assertEqual(rd(store, "r"), "0 1 * * * echo keep-me\n")
        finally:
            os.environ["PATH"] = old


sys.path.insert(0, os.path.dirname(HERE))
if __name__ == "__main__":
    unittest.main()
