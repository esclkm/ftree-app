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
        self.told, self.asked = [], []
        for target, name, new in ((_watch, "notify", self.told.append), (pw, "WAIT", 0), (pw.os, "nice", lambda n: 0),
                                  (pw.WATCH, "install", lambda *a: self.asked.append(a) or "")):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)
        self.old = self.put("old", "old.jpg")
        self.quiet(pw.cmd_install)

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
