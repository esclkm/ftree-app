"""photo_watch.py и память решений: новый повтор замечен, решённая пара не всплывает и после переименования, недописанный
файл не читается, фото из новой вложенной папки не пропущено, карточки и исходники не тронуты. Снимки нарисованы кодом."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец, не живое
import _photo_decided as decided  # noqa: E402
import _watch  # noqa: E402
import paths  # noqa: E402
import photo_watch as pw  # noqa: E402
import sync  # noqa: E402

SUGGEST = pw.suggest_groups
PHOTO_PY = paths.PHOTO_VENV / "bin" / "python"
DRAW = """
import sys; sys.path.insert(0, sys.argv[1])
import test_photo_same as t, cv2
for name, img in {"old": t.shoot(t.scene(), 0, 1), "again": t.glare(t.shoot(t.scene(), .02, 2), 520, 200, 130),
                  "other": t.shoot(t.scene(seed=30, person=40), 0, 3), "third": t.shoot(t.scene(seed=60, person=70), 0, 4)}.items():
    cv2.imwrite(f"{sys.argv[2]}/{name}.jpg", img)
"""


def prints(folder: Path) -> dict:
    return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file()}


class Settled(unittest.TestCase):
    def test_growing_file_is_waited_for(self):
        """Файл ещё пишется — ждём; пропал по дороге — не ждём."""
        with tempfile.TemporaryDirectory() as d:
            grows, gone = Path(d, "a.jpg"), Path(d, "b.jpg")
            grows.write_bytes(b"1")
            gone.write_bytes(b"1")
            sizes = []

            def tick(_):
                if len(sizes) < 4:
                    grows.write_bytes(grows.read_bytes() + b"1")
                gone.unlink(missing_ok=True)
                sizes.append(grows.stat().st_size)
            with mock.patch.object(_watch.time, "sleep", tick):
                self.assertEqual(_watch.settled([grows, gone]), [grows])
            self.assertGreaterEqual(sizes[-3:].count(5), 3)


class Key(unittest.TestCase):
    def test_names_written_into_jpg_do_not_change_the_key(self):
        """photo_faces.py пишет имена внутрь jpg — для памяти решений это тот же снимок; другая картинка — другой."""
        with tempfile.TemporaryDirectory() as d:
            def jpg(name, note, body):
                data = b"\xff\xd8" + b"\xff\xe1" + (2 + len(note)).to_bytes(2, "big") + note
                p = Path(d, name)
                p.write_bytes(data + b"\xff\xdb\x00\x04\x01\x02" + b"\xff\xda\x00\x02" + body + b"\xff\xd9")
                return decided.key(p)
            one = jpg("a.jpg", b"", b"picture")
            self.assertEqual(one, jpg("b.jpg", b"names of people", b"picture"))
            self.assertNotEqual(one, jpg("c.jpg", b"", b"pictura"))


@unittest.skipUnless(PHOTO_PY.exists(), "нет OpenCV: окружение для фото не поставлено (tools/setup/photo.sh)")
class Watching(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pics = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.pics.cleanup)
        subprocess.run([str(PHOTO_PY), "-c", DRAW, str(HERE), cls.pics.name], check=True, capture_output=True, timeout=120)

    def setUp(self):
        self.box = paths.PHOTOS_FAMILY / "album"
        shutil.rmtree(paths.PHOTOS_FAMILY, ignore_errors=True)
        self.box.mkdir(parents=True)
        for f in (pw.WATCH.state, paths.PHOTO_DECIDED):
            f.unlink(missing_ok=True)
        shutil.rmtree(pw.DRAFTS, ignore_errors=True)
        self.told, self.asked, self.batches, self.groups = [], [], [], []
        for target, name, new in ((_watch, "notify", self.told.append), (pw, "WAIT", 0), (pw.os, "nice", lambda n: 0),
                                  (pw, "start", lambda: None), (pw, "suggest_groups", self.suggest), (pw.WATCH, "install", lambda *a: self.asked.append(a) or "")):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)
        self.old = self.put("old", "old.jpg")
        self.quiet(pw.cmd_install)
        pw.WATCH.save(pw.load() | {"ready": True})   # прежние снимки в кэш заранее — отдельный тест

    def suggest(self, batch):
        self.batches.append(batch)
        return self.groups

    def put(self, pic, name):
        out = self.box / name
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(Path(self.pics.name, f"{pic}.jpg"), out)
        return out

    def quiet(self, fn, *args):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.code = fn(*args)
        return out.getvalue()

    def answers(self):
        return {Path(r["file"]).name: r["answer"] for r in pw.load()["batch"]["rows"]}

    def test_first_install_takes_all_as_seen(self):
        self.assertEqual(pw.cmd_run(), 0, pw.load()["error"])
        self.assertIsNone(pw.load()["batch"])
        self.assertIn(self.box, self.asked[0][1])   # вложенная папка — в списке слежения
        self.assertEqual(self.asked[0][2], pw.EVERY)

    def test_new_repeat_is_found_and_nothing_is_touched(self):
        """От появления до ответа: повтор и новый в позже созданной папке; лист готов; дерево и исходники те же."""
        self.put("other", "later/deep/other.jpg")
        self.put("again", "later/again.jpg")
        before = prints(paths.ROOT / "3_research") | prints(paths.SOURCES)
        self.assertEqual(pw.cmd_run(), 0, pw.load()["error"])
        self.assertEqual(self.answers(), {"other.jpg": "fresh", "again.jpg": "old"})
        self.assertEqual(before, prints(paths.ROOT / "3_research") | prints(paths.SOURCES))
        [row] = pw.waiting(pw.load())
        self.assertTrue(Path(row["sheet"]).is_file())
        self.assertTrue(Path(row["sheet"]).is_relative_to(paths.CACHE))
        self.assertEqual(self.told, ["Фото: 2. Повторов: 1 — ждёт решения"])
        self.assertIn("повторов: 1", sync.photo_lag())
        self.assertIn("← лучше", self.quiet(pw.cmd_status))

    def test_decided_pair_stays_quiet_after_renaming(self):
        again = self.put("again", "again.jpg")
        pw.cmd_run()
        self.assertEqual(len(pw.waiting(pw.load())), 1)
        decided.decide([self.old, again], decided.ONE, self.old)
        self.assertEqual(pw.waiting(pw.load()), [])
        self.assertIsNone(pw.note())
        again.rename(self.box / "renamed.jpg")
        self.told.clear()
        batch = pw.load()["batch"]
        self.assertEqual(pw.cmd_run(), 0, pw.load()["error"])
        self.assertEqual((pw.waiting(pw.load()), self.told, pw.load()["batch"]), ([], [], batch))   # новой пачки не было
        # и на другом Mac, где этой пары ещё не видели: решение приехало с деревом
        st = pw.load()
        k = decided.key(self.box / "renamed.jpg")
        st["seen"].remove(k)
        st["index"] = {f: r for f, r in st["index"].items() if r[2] != k}
        st["pending"] = []
        pw.WATCH.save(st)
        pw.cmd_run()
        self.assertEqual(self.answers(), {"renamed.jpg": "known"})
        self.assertEqual((pw.waiting(pw.load()), self.told), ([], []))

    def test_new_without_a_year_waits_through_batches(self):
        """Новый снимок без года — в сводке и в status; следующая пачка его не вытесняет; с годом в имени — не ждёт."""
        self.put("other", "other.jpg")
        pw.cmd_run()
        self.assertIn("новые фото без года: 1", pw.note())
        self.put("third", "third_1965.jpg")
        pw.cmd_run()
        self.assertEqual([Path(f).name for f in pw.undated(pw.load())], ["other.jpg"])
        self.assertIn("Новые без года: 1", self.quiet(pw.cmd_status))

    def test_quiet_when_nothing_repeats(self):
        """Новое, точная копия и нечитаемый файл — без уведомления; нечитаемый не мешает остальным."""
        self.put("other", "other.jpg")
        self.put("old", "copy.jpg")
        (self.box / "torn.jpg").write_bytes(Path(self.pics.name, "third.jpg").read_bytes()[:9000])
        (self.box / "empty.jpg").touch()   # только начал копироваться
        self.assertEqual(pw.cmd_run(), 0, pw.load()["error"])
        self.assertEqual(self.answers(), {"other.jpg": "fresh", "copy.jpg": "exact", "torn.jpg": "broken"})
        self.assertEqual(self.told, [])
        self.put("third", "torn.jpg")   # докопировали — сверяется заново
        pw.cmd_run()
        self.assertEqual(self.answers(), {"torn.jpg": "fresh"})

    def test_failed_check_is_repeated(self):
        """Поиск не запустился — снимки не считаются сверенными, в сводке видно почему."""
        self.put("again", "again.jpg")
        with mock.patch.object(pw, "find", side_effect=RuntimeError("нет OpenCV")):
            self.assertEqual(pw.cmd_run(), 1)
        with mock.patch.object(pw, "start") as start:
            self.assertIn("нет OpenCV", pw.note())
        start.assert_called_once()
        self.assertEqual(pw.cmd_run(), 0, pw.load()["error"])
        self.assertEqual(self.answers(), {"again.jpg": "old"})
        self.assertEqual(pw.load()["error"], "")

    def test_first_run_prepares_old_photos(self):
        """После установки прежние снимки готовятся один раз; не вышло — попробует в следующий проход."""
        pw.WATCH.save(pw.load() | {"ready": False})
        with mock.patch.object(pw, "find", side_effect=RuntimeError("нет места")) as find:
            self.assertEqual(pw.cmd_run(), 1)
        self.assertEqual((pw.load()["ready"], pw.load()["error"]), (False, "нет места"))
        with mock.patch.object(pw, "find") as find:
            pw.cmd_run()
            pw.cmd_run()
        find.assert_called_once()

    def test_events_go_into_the_same_summary(self):
        """Повтор уходит в подбор событий как «новый: прежний», новый — как новый; итог один; записали группу — не напоминаем."""
        again, other = self.put("again", "again.jpg"), self.put("other", "other.jpg")
        self.groups = [{"level": "событие", "decision": "?", "title": "Праздник", "when": "1980", "photos": ["other.jpg", "old.jpg"], "why": ["стол"]}]
        pw.cmd_run()
        self.assertEqual(self.batches, [{"new": [paths.rel(other)], "same": {paths.rel(again): paths.rel(self.old)}, "look": {}}])
        self.assertEqual(self.told, ["Фото: 2. Повторов: 1, рядом с другими: 1 — ждёт решения"])
        self.assertIn("поставить рядом: предложений 1", pw.note())
        self.assertIn("Праздник", self.quiet(pw.cmd_status))
        import photo_groups
        self.assertFalse(photo_groups.FILE.exists())
        with mock.patch.object(photo_groups, "load", return_value=[{"photos": ["old.jpg", "other.jpg"], "decision": "нет"}]):
            self.assertEqual(pw.open_groups(pw.load()), [])

    def test_repeats_survive_broken_events(self):
        self.put("again", "again.jpg")
        with mock.patch.object(pw, "suggest_groups", side_effect=RuntimeError("опись не читается")):
            self.assertEqual(pw.cmd_run(), 0)
        self.assertEqual(self.answers(), {"again.jpg": "old"})
        self.assertIn("опись не читается", self.quiet(pw.cmd_status))

    def test_real_suggest_command_answers(self):
        """Настоящий photo_groups.py понимает, что ему передают, и файла групп не создаёт."""
        import photo_groups
        manifest = paths.ROOT / "media" / "manifest.jsonl"   # опись медиа есть в любом настоящем дереве
        manifest.parent.mkdir(exist_ok=True)
        manifest.touch()
        again = self.put("again", "again.jpg")
        got = SUGGEST({"new": [paths.rel(self.put("other", "other.jpg"))], "same": {paths.rel(again): paths.rel(self.old)}, "look": {}})
        self.assertIsInstance(got, list)
        self.assertFalse(photo_groups.FILE.exists())

    def test_same_without_a_choice_still_waits(self):
        again = self.put("again", "again.jpg")
        pw.cmd_run()
        decided.decide([self.old, again], decided.SAME)
        [row] = pw.waiting(pw.load())
        self.assertTrue(row["one"])
        self.assertIn("решено: один кадр", self.quiet(pw.cmd_status))

    def test_late_batch_names_the_best_without_a_draft(self):
        """Вышло время на пачку — черновика нет, но лучший назван; прежний снимок отдан для людей и года."""
        again = self.put("again", "again.jpg")
        with mock.patch.multiple(pw, LIMIT=0, LIMIT_EACH=0):
            pw.cmd_run()
        [row] = pw.waiting(pw.load())
        self.assertEqual((row["answer"], row["draft"]), ("old", None))
        self.assertIn("вышло время", row["why"])
        got = json.loads(self.quiet(pw.cmd_status, "--json"))
        self.assertEqual(got, {"new": [], "same": {paths.rel(again): paths.rel(self.old)}, "look": {}})

    def test_unsure_pairs_share_one_sheet_shown_once(self):
        for name in ("again", "other"):
            self.put(name, f"{name}.jpg")
        files = [paths.rel(self.box / f"{n}.jpg") for n in ("again", "other")]
        found = {k: [] for k in ("same", "copy", "look")}
        found["look"] = [{"files": [paths.rel(self.old), f], "why": "сомнительно"} for f in files]
        with mock.patch.object(pw, "find", return_value={"groups": found, "broken": []}):
            pw.cmd_run()
        rows = pw.waiting(pw.load())
        self.assertEqual([r["number"] for r in rows], [1, 2])
        [sheet] = {r["sheet"] for r in rows}
        self.assertTrue(Path(sheet).is_file())
        self.quiet(pw.cmd_looked, "разные", "лица")
        self.assertIn("уже смотрели: разные лица", self.quiet(pw.cmd_status))
        self.assertEqual(len(pw.waiting(pw.load())), 2)   # решает человек, а не лист

    def test_second_run_steps_aside(self):
        self.put("again", "again.jpg")
        with pw.WATCH.alone() as first, mock.patch.object(pw, "judge") as judge:
            self.assertTrue(first)
            self.assertEqual(pw.cmd_run(), 0, pw.load()["error"])
        judge.assert_not_called()

    def test_known_pairs_can_be_queued(self):
        again = self.put("again", "again.jpg")
        pw.WATCH.state.unlink()
        self.quiet(pw.cmd_install)   # обе уже лежали — считаются сверенными
        with mock.patch.object(pw, "start"):
            self.quiet(pw.cmd_wait, str(self.old), str(again))
        self.assertEqual(self.code, 0)
        pw.cmd_run()
        with mock.patch.object(pw, "start"):   # та же пара второй раз — строка по-прежнему одна
            self.quiet(pw.cmd_wait, str(again), str(self.old))
        pw.cmd_run()
        [row] = pw.waiting(pw.load())
        self.assertEqual(row["answer"], "repeat")
        self.assertEqual({Path(f).name for f in row["files"]}, {"old.jpg", "again.jpg"})

    def test_decide_command(self):
        """Команда пишет решение в дерево; решённое find больше не показывает; второе решение встаёт вместо первого."""
        again = self.put("again", "again.jpg")

        def run(*args):
            return subprocess.run([str(paths.PY), str(paths.SCRIPTS / "photo_same.py"), *map(str, args)], capture_output=True,
                                  text=True, cwd=paths.ROOT)
        self.assertEqual(run("decide", self.old, again, "--best", again).returncode, 0)
        self.assertEqual(run("decide", self.old, again, "--different").returncode, 0)
        self.assertEqual([r[0] for r in decided.load().values()], [decided.DIFFERENT])
        self.assertNotEqual(run("decide", self.old, again, "--best", self.pics.name).returncode, 0)
        self.assertIn("Уже решено и не показано групп: 1", run("find", self.box, "--jobs", 2).stdout)
        self.assertNotIn("Уже решено", run("find", self.box, "--jobs", 2, "--all").stdout)


if __name__ == "__main__":
    unittest.main()
