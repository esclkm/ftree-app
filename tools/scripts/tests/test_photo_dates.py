"""Год снимка «от и до» (photo_dates.py, _photo_dates.py): что написал человек, старшинство, оценка по возрасту. Люди и файлы — вымышленные."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401 — первым: FTREE_ROOT = вымышленное дерево
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image  # noqa: E402

import _photo_dates as pd  # noqa: E402
import avatar  # noqa: E402
import paths  # noqa: E402
import photo_dates as D  # noqa: E402
import photo_info  # noqa: E402
import photo_watch  # noqa: E402

NOTHING = {"caption": "", "rows": [], "origin": ""}


def who(name, born, age=None, died=None, sure=True):
    """Человек на снимке: год рождения (или промежуток), на вид лет, год смерти."""
    return D.Who(name, name, born if isinstance(born, tuple) else (born, born), (died, died), age and (age, age, age), sure)


def span(*people, era=None):
    g = D.estimate(list(people), era)
    return (g.lo, g.hi) if isinstance(g, D.Guess) else g


class Parse(unittest.TestCase):
    def test_what_a_person_writes(self):
        for text, want in (("1976", (1976, 1976)), ("1976–1980", (1976, 1980)), ("1976-80", (1976, 1980)), ("1930-е", (1930, 1939)), ("30-е", (1930, 1939)),
                           ("1930-е годы", (1930, 1939)), ("1930-е–1940-е", (1930, 1949)), ("1970-80-е", (1970, 1989)), ("1890-е", (1890, 1899)),
                           ("2010-е", (2010, 2019)), ("около 1965", (1960, 1970)), ("≈ 1965", (1960, 1970)), ("до 1965", (None, 1965)),
                           ("после 1965 г.", (1965, None))):
            self.assertEqual(pd.parse(text), want, text)

    def test_typo_is_not_a_year(self):
        for text in ("", "197", "19766", "1980–1976", "2999", "летом", "1976 или 1977", "1935-е"):
            with self.assertRaises(ValueError, msg=text):
                pd.parse(text)

    def test_label(self):
        for lo, hi, guess, want in ((1976, 1976, False, "1976"), (1976, 1980, True, "≈ 1976–1980"), (1930, 1939, False, "1930-е"), (1930, 1939, True, "≈ 1930-е"),
                                    (1930, 1949, False, "1930-е–1940-е"), (None, 1965, False, "до 1965"), (1965, None, True, "≈ после 1965"), (1960, 1970, False, "≈ 1965")):
            self.assertEqual(pd.label(lo, hi, pd.middle(lo, hi), guess), want)

    def test_fields_for_the_site(self):
        self.assertEqual(pd.When(1976, 1976, 1976, pd.MANUAL, "высокая").fields(), {"year": 1976})
        self.assertEqual(pd.When(1930, 1939, 1934, pd.MANUAL, "высокая").fields(), {"year": 1934, "from": 1930, "to": 1939, "approx": True})
        self.assertEqual(pd.When(1976, 1980, 1978, pd.AGES, "средняя").fields(), {"year": 1978, "from": 1976, "to": 1980, "approx": True, "guess": True})
        # год на снимке прочла программа, человек не сверил — на сайте это пока оценка
        self.assertEqual(pd.When(1996, 1996, 1996, pd.WRITTEN, "средняя").fields(), {"year": 1996, "approx": True, "guess": True})
        self.assertFalse(pd.When(1996, 1996, 1996, pd.WRITTEN, "высокая").guess)


class Estimate(unittest.TestCase):
    def test_child_is_narrow_adult_is_wide(self):
        child, adult = span(who("Ева Ясенева", 1930, 5)), span(who("Иван Дубняк", 1900, 45))
        self.assertEqual(child, (1933, 1938))
        self.assertTrue(adult[0] <= 1945 <= adult[1])
        self.assertGreater(adult[1] - adult[0], 3 * (child[1] - child[0]))

    def test_ranges_are_crossed(self):
        g = D.estimate([who("Ева Ясенева", 1930, 5), who("Иван Дубняк", 1900, 30), who("Анна Дубняк", 1905, 28)])
        self.assertTrue(1932 <= g.lo <= 1935 <= g.hi <= 1939, g)
        self.assertEqual((g.basis, g.sure), (pd.AGES, "высокая"))

    def test_ages_that_do_not_meet(self):
        """Не сходится — года нет, и назван тот, кого проверить первым."""
        g = D.estimate([who("Ева Ясенева", 1930, 5), who("Пётр Ясенев", 1927, 8), who("Зося Дубняк", 1900, 70)])
        self.assertIsInstance(g, D.Clash)
        self.assertTrue(g.why.endswith("Проверить первым: Зося Дубняк"), g.why)

    def test_not_before_birth_not_after_death(self):
        self.assertEqual(span(who("Иван Дубняк", 1900, 45), who("Ян Дубняк", 1943))[0], 1943)          # младшего не смотрели, но он уже родился
        self.assertEqual(span(who("Иван Дубняк", 1900, 45), who("Ева Ясенева", 1890, died=1944))[1], 1944)
        self.assertIsInstance(D.estimate([who("Прокоп Ясенев", 1850, 40, died=1901), who("Ян Дубняк", 1943)]), D.Clash)

    def test_no_later_than_today(self):
        self.assertLessEqual(span(who("Иван Дубняк", 1960, 70))[1], D.datetime.date.today().year)

    def test_no_later_than_it_was_sent(self):
        for name, want in (("Анна_присылка-2026-12-15-2.jpg", 2026), ("I5_01_Анна_IMG_20250625_144437.jpg", 2025), ("Анна_1985-08-02.jpg", None),
                           ("Анна_123456789_20271399887766554.jpg", None), ("Анна.jpg", None)):
            self.assertEqual(D.latest([name]), want, name)
        g = D.estimate([who("Ева Ясенева", 2015, 9)], None, 2022)
        self.assertEqual(g.hi, 2022)

    def test_range_is_never_too_narrow(self):
        """Пересеклись в одном годе — это случайность, а не точность; но за смерть промежуток не выходит."""
        lo, hi = span(who("Ева Ясенева", 1930, 5), who("Иван Дубняк", 1900, 30, died=1934))
        self.assertGreaterEqual(hi - lo, 1)
        self.assertLessEqual(hi, 1934)
        two = [who("Ева Ясенева", 1930, 2), who("Пётр Ясенев", 1926, 10)]
        a, b = D.cross([D.by_age(p, 2) for p in two])
        self.assertLess(b - a, D.NARROW)
        self.assertEqual(span(*two)[1] - span(*two)[0], D.NARROW)

    def test_rough_birth_makes_it_wider(self):
        self.assertEqual(span(who("Ева Ясенева", (1928, 1932), 5)), (1931, 1940))

    def test_look_is_the_last_hint(self):
        """Вид снимка: только когда возраста нет, не уже WIDE лет и в годах жизни; с возрастом он лишь снижает уверенность."""
        g = D.estimate([who("Ева Ясенева", 1930)], [1925, 1931])
        self.assertEqual((g.basis, g.sure, g.lo), (pd.LOOK, "низкая", 1930))
        a, b = span(era=[1950, 1955])
        self.assertEqual(b - a, D.WIDE)
        g = D.estimate([who("Ева Ясенева", 1930, 5)], [1970, 1980])
        self.assertEqual((g.lo, g.hi, g.basis, g.sure), (1933, 1938, pd.AGES, "низкая"))
        self.assertIsNone(D.estimate([who("Ева Ясенева", 1930)]))

    def test_doubtful_mark_is_low(self):
        self.assertEqual(D.estimate([who("Ева Ясенева", 1930, 5, sure=False)]).sure, "низкая")


class Files(unittest.TestCase):
    """Снимки — настоящие файлы во временной папке: строка держится за картинку."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.where, self.infos, self.n = Path(tmp.name), {}, {}, 0
        for target, name, new in ((paths, "PHOTO_DATES", self.dir / "photo_dates.tsv"), (avatar, "media_paths", lambda: self.where),
                                  (photo_info, "info", lambda n, *a: self.infos.get(Path(n).name, NOTHING)), (D, "LOOKS", self.dir / "looks.json"), (D, "CACHE", self.dir)):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        pd.forget()
        self.addCleanup(pd.forget)

    def put(self, name):
        self.n += 1
        im = Image.new("RGB", (80, 60))
        im.putdata([(x * self.n % 256, x // 80 * 4, self.n * 30) for x in range(80 * 60)])
        im.save(self.dir / name)
        self.where[name] = self.dir / name
        return self.dir / name

    def frame(self, *names, people=(), written=None, look=None):
        f = D.Frame(names[0], self.where.get(names[0]) or self.put(names[0]), {n: self.where.get(n) or self.put(n) for n in names}, list(people), look=look)
        f.written = written
        return f

    def run_cmd(self, every, *argv):
        out = io.StringIO()
        with mock.patch.object(D.cards, "load", lambda: None), mock.patch.object(D, "frames", lambda tree: every), \
                mock.patch.object(D.photo_groups, "load", lambda: []), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = D.main([str(a) for a in argv])
        return code, out.getvalue()


class Priority(Files):
    def row(self, name, lo, hi, basis, sure="высокая"):
        r = pd.Row(D._photo_decided.key(self.where[name]), lo, hi, basis, sure, "", "2027-01-01", name)
        pd.save({**pd.load(), r.key: r})

    def test_manual_then_recorded_then_guess(self):
        n = "Анна-Ясенева_1965.jpg"
        self.put(n)
        self.row(n, 1930, 1940, pd.AGES, "низкая")
        self.assertEqual((pd.when(n).label, pd.when(n).basis), ("1965", pd.RECORD))       # оценка записанное не перекрыла
        self.row(n, 1971, 1971, pd.WRITTEN)
        self.assertEqual(pd.when(n).label, "1965")
        self.row(n, 1950, 1959, pd.MANUAL)
        self.assertEqual((pd.when(n).label, pd.year(n)), ("1950-е", 1954))

    def test_guess_when_nothing_is_recorded(self):
        n = "Анна-Ясенева_присылка-2026-12-15.jpg"                                          # дата присылки — не год съёмки
        self.put(n)
        self.assertIsNone(pd.when(n))
        self.row(n, 1976, 1980, pd.AGES, "средняя")
        self.assertEqual(pd.when(n).label, "≈ 1976–1980")

    def test_renamed_photo_is_recognised(self):
        self.put("Анна.jpg")
        self.row("Анна.jpg", 1950, 1950, pd.MANUAL)
        new = self.where.pop("Анна.jpg").rename(self.dir / "Анна-Ясенева_у-реки.jpg")
        self.where[new.name] = new
        self.assertEqual(pd.when(new.name).year, 1950)
        self.put("Анна.jpg")                                                               # другой снимок под прежним именем — без года
        self.assertIsNone(pd.when("Анна.jpg"))

    def test_by_name_where_photos_are_absent(self):
        self.put("Анна.jpg")
        self.row("Анна.jpg", 1950, 1950, pd.MANUAL)
        self.where.clear()
        self.assertEqual(pd.when("Анна.jpg").year, 1950)

    def test_broken_file_stops(self):
        paths.PHOTO_DATES.write_text("\t".join(pd.HEAD) + "\nabc\t19х6\t\tвручную\tвысокая\t\t2027-01-01\tа.jpg\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            pd.load()


class Suggest(Files):
    SHOOT = {"level": "съёмка", "decision": "да", "title": "", "when": "", "photos": ["a.jpg", "b.jpg"], "why": [], "sure": "высокая"}

    def test_one_shoot_one_range(self):
        a, b = self.frame("a.jpg", people=[who("Ева Ясенева", 1930, 5)]), self.frame("b.jpg", people=[who("Иван Дубняк", 1900)])
        got = D.suggest([a, b], [self.SHOOT])
        self.assertEqual([(got[n].lo, got[n].hi) for n in ("a.jpg", "b.jpg")], [(1933, 1938)] * 2)
        self.assertEqual((got["a.jpg"].basis, got["b.jpg"].basis), (pd.AGES, pd.SHOOT))

    def test_recorded_neighbour_is_stronger(self):
        a = self.frame("a.jpg", people=[who("Ева Ясенева", 1930, 5)])
        b = self.frame("b.jpg", written=pd.When(1936, 1936, 1936, pd.RECORD))
        got = D.suggest([a, b], [self.SHOOT])
        self.assertEqual((got["a.jpg"].lo, got["a.jpg"].hi, got["a.jpg"].sure), (1936, 1936, "высокая"))
        self.assertNotIn("b.jpg", got)

    def test_event_and_question_do_not_share(self):
        a, b = self.frame("a.jpg", people=[who("Ева Ясенева", 1930, 5)]), self.frame("b.jpg", people=[who("Иван Дубняк", 1900)])
        for change in ({"level": "событие"}, {"decision": "?"}, {"decision": "нет"}):
            self.assertNotIn("b.jpg", D.suggest([a, b], [self.SHOOT | change]), change)

    def test_shoot_that_does_not_meet(self):
        a, b = self.frame("a.jpg", people=[who("Ева Ясенева", 1930, 5)]), self.frame("b.jpg", people=[who("Ян Дубняк", 1950, 5)])
        self.assertTrue(all(isinstance(g, D.Clash) for g in D.suggest([a, b], [self.SHOOT]).values()))

    def test_year_on_the_photo(self):
        ok = self.frame("a.jpg", people=[who("Ева Ясенева", 1930, 5)], look={"era": None, "seen": 1936})
        bad = self.frame("b.jpg", people=[who("Ева Ясенева", 1930, 5)], look={"era": None, "seen": 1990})
        got = D.suggest([ok, bad], [])
        self.assertEqual((got["a.jpg"].lo, got["a.jpg"].hi, got["a.jpg"].basis, got["a.jpg"].sure), (1936, 1936, pd.WRITTEN, "средняя"))
        self.assertIsInstance(got["b.jpg"], D.Clash)


class Keep(Files):
    def test_decade_by_hand_survives_a_new_estimate(self):
        f = self.frame("a.jpg", "a_копия.jpg", people=[who("Ева Ясенева", 1930, 5)])
        self.assertEqual(self.run_cmd([f], "suggest", "--write")[0], 0)
        self.assertEqual({r.basis for r in pd.load().values()}, {pd.AGES})
        self.assertEqual(self.run_cmd([f], "decide", "a_копия.jpg", "50-е")[0], 0)
        self.assertEqual([pd.when(n).label for n in f.files], ["1950-е"] * 2)               # слово — о кадре: и оригинал, и копия
        self.run_cmd([f], "suggest", "--write")                                              # written не заполнен: держит сам файл
        self.assertEqual([(r.basis, r.lo, r.hi) for r in pd.load().values()], [(pd.MANUAL, 1950, 1959)] * 2)
        self.run_cmd([f], "decide", "a.jpg", "--forget")
        self.assertEqual(pd.load(), {})

    def test_estimate_leaves_when_the_year_is_recorded(self):
        f = self.frame("a.jpg", people=[who("Ева Ясенева", 1930, 5)])
        old = D.merged({}, [f], D.suggest([f], []))
        self.assertEqual(len(old), 1)
        self.infos["a.jpg"] = {"caption": "", "rows": [("Когда", "1936")], "origin": ""}
        f.written = D.written(f, {})
        self.assertEqual(D.merged(old, [f], D.suggest([f], [])), {})

    def test_copy_gets_the_year_of_the_original(self):
        """Год — в имени исходника, а на сайте копия с другим именем: год нужен и ей. Пересчёт эту строку обновляет, это не слово человека."""
        f = self.frame("хата_1936.jpg", "хата_копия.jpg")
        f.written = D.written(f, {})
        self.assertIsNone(pd.when("хата_копия.jpg"))
        self.run_cmd([f], "suggest", "--write")
        self.assertEqual([(r.file, r.lo, r.basis) for r in pd.load().values()], [("хата_копия.jpg", 1936, pd.RECORD)])
        self.assertEqual((pd.when("хата_копия.jpg").label, pd.when("хата_копия.jpg").guess), ("1936", False))
        f.written = pd.When(1940, 1940, 1940, pd.RECORD)
        self.run_cmd([f], "suggest", "--write")
        self.assertEqual(pd.when("хата_копия.jpg").year, 1940)
        f.written = None
        self.assertIsNone(D.written(D.Frame("хата_копия.jpg", f.path, {"хата_копия.jpg": f.files["хата_копия.jpg"]}), {}))
        f.look = {"era": None, "seen": None}
        self.run_cmd([f], "suggest", "--write")
        self.assertEqual(pd.load(), {})

    def test_estimate_leaves_when_people_clash(self):
        f = self.frame("a.jpg", people=[who("Ева Ясенева", 1930, 5)])
        old = D.merged({}, [f], D.suggest([f], []))
        f.people.append(who("Ян Дубняк", 1960, 5))
        self.assertEqual(D.merged(old, [f], D.suggest([f], [])), {})

    def test_unseen_photo_keeps_its_row(self):
        """На другом Mac ответа модели нет: прежняя оценка не пропадает."""
        f = self.frame("a.jpg", people=[who("Ева Ясенева", 1930, 5)])
        old = D.merged({}, [f], D.suggest([f], []))
        f.people = [who("Ева Ясенева", 1930)]
        self.assertEqual(D.merged(old, [f], D.suggest([f], [])), old)

    def test_same_estimate_keeps_its_day(self):
        f = self.frame("a.jpg", people=[who("Ева Ясенева", 1930, 5)])
        old = {k: D.replace(r, day="2020-01-01") for k, r in D.merged({}, [f], D.suggest([f], [])).items()}
        self.assertEqual(D.merged(old, [f], D.suggest([f], [])), old)

    def test_draft_does_not_touch_the_tree(self):
        f = self.frame("a.jpg", people=[who("Ева Ясенева", 1930, 5)])
        self.run_cmd([f], "suggest")
        self.run_cmd([f], "suggest", "--out", self.dir / "draft.tsv")
        self.assertFalse(paths.PHOTO_DATES.exists())
        self.assertEqual(len(pd.load(self.dir / "draft.tsv")), 1)

    def test_list_and_check(self):
        a, b = self.frame("a.jpg", people=[who("Ева Ясенева", 1930, 5)]), self.frame("b.jpg", people=[who("Ева Ясенева", 1930, 5), who("Ян Дубняк", 1960, 5)])
        self.assertIn("без года: 2", self.run_cmd([a, b], "list")[1])
        out = self.run_cmd([a, b], "check")[1]
        self.assertIn("спорных: 1", out)
        self.assertIn("b.jpg", out)
        self.run_cmd([a, b], "suggest", "--write")
        self.assertIn("без года: 1", self.run_cmd([a, b], "list")[1])

    def test_bad_year_writes_nothing(self):
        f = self.frame("a.jpg")
        self.assertEqual(self.run_cmd([f], "decide", "a.jpg", "летом")[0], 2)
        self.assertEqual(self.run_cmd([f], "decide", "a.jpg")[0], 2)
        self.assertFalse(paths.PHOTO_DATES.exists())


class Look(Files):
    def test_answer(self):
        a, b = self.frame("a.jpg"), self.frame("b.jpg")
        a.boxes, b.boxes = [("ева", [.1, .1, .3, .3]), ("ян", [.5, .1, .7, .3])], [("ева", [.1, .1, .3, .3])]
        text = "Вот: " + json.dumps([{"image": 1, "faces": [{"n": 1, "min": 6, "best": 5, "max": 7}, {"n": 2, "best": None}], "era": [1930, 1940], "seen": 3},
                                     {"image": 2, "faces": [], "era": None}, {"image": 9, "faces": []}])
        got = D.answer(text, [a, b])
        [x] = got.values()                                                                  # у второго не все лица: посмотрят ещё раз
        self.assertEqual(([f["id"] for f in x["faces"]], x["faces"][0]["age"], x["era"], x["seen"]), (["ева"], [5, 5, 7], [1930, 1940], None))
        self.assertEqual(D.answer("не знаю", [a]), {})
        self.assertEqual(D.answer("[{]", [a]), {})

    def test_copy_for_the_model_says_nothing_extra(self):
        """Ни имени файла, ни служебных полей: год и имена модель должна не прочитать, а не подсмотреть."""
        p = self.put("Ева-Ясенева_1935.jpg")
        exif = Image.Exif()
        exif[0x0132], exif[0x010E] = "1935:05:01 10:00:00", "Ева Ясенева"
        with Image.open(p) as im:
            im.load()
            im.save(p, exif=exif, comment=b"Yaseneva 1935")
        f = self.frame("Ева-Ясенева_1935.jpg")
        f.boxes = [("ева", [.1, .1, .5, .5])]
        out = D.picture(f, self.dir)
        self.assertNotRegex(out.name, "Ева|1935")
        with Image.open(out) as im:
            self.assertEqual(dict(im.getexif()), {})
            self.assertNotIn("comment", im.info)

    def test_each_photo_is_looked_at_once(self):
        f = self.frame("a.jpg", people=[who("ева", 1930)])
        f.boxes, calls = [("ева", [.1, .1, .5, .5])], []

        def ask(*a):
            calls.append(a)
            return json.dumps([{"image": 1, "faces": [{"n": 1, "min": 4, "best": 5, "max": 6}], "era": [1930, 1940], "seen": None}])
        with mock.patch.object(D.llm, "ask", ask):
            for _ in range(2):
                code, out = self.run_cmd([f], "suggest", "--look")
                self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 1)
        self.assertIn("≈ 1933–1938", out)

    def test_limit_is_told(self):
        f = self.frame("a.jpg", people=[who("ева", 1930)])
        f.boxes = [("ева", [.1, .1, .5, .5])]
        with mock.patch.object(D.llm, "ask", side_effect=D.llm.Limit("лимит на сегодня")):
            code, out = self.run_cmd([f], "suggest", "--look")
        self.assertEqual(code, 3)
        self.assertIn("не посмотрели: 1", out)

    def test_age_goes_to_the_face_not_to_the_old_name(self):
        """Имя на рамке исправили — возраст увиденного лица достаётся новому имени."""
        f = self.frame("a.jpg", people=[who("ева", 1930), who("ян", 1950)])
        D.remember({D._photo_decided.key(f.path): {"faces": [{"id": "ева", "box": [.1, .1, .5, .5], "age": [4, 5, 6]}], "era": None, "seen": None}})
        f.boxes = [("ян", [.1, .1, .5, .5])]
        D.seen([f])
        self.assertEqual([p.age for p in f.people], [None, (4, 5, 6)])


class New(Files):
    """Новые снимки попадают в список сами — из слежения за фото."""
    def setUp(self):
        super().setUp()
        for target, name, new in ((paths, "ROOT", self.dir), (D.eras, "place_media", dict), (D.eras, "shots", list), (D.photo_faces, "media_of_people", dict),
                                  (D.photo_faces, "read", lambda files: {}), (D.photo_who, "twins", lambda *a: {}), (D.photo_who, "load", dict), (photo_info, "row_for", lambda n: None)):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def state(self, *names, batch=()):
        index = {n: [1, 1, D._photo_decided.key(self.where.get(n) or self.put(n))] for n in names}
        return {"index": index, "batch": {"rows": [{"file": n, "answer": "fresh"} for n in batch]}, "newcomers": [index[n][2] for n in names]}

    def test_list_and_summary(self):
        st = self.state("новый.jpg", "новый_1965.jpg", "могила_Дубняк.jpg")
        self.assertEqual(photo_watch.undated(st), ["новый.jpg"])
        with mock.patch.object(photo_watch, "load", lambda: st):
            got = {f.name: f.written and f.written.label for f in D.frames(SimpleNamespace(people={}))}
            self.assertEqual(got, {"новый.jpg": None, "новый_1965.jpg": "1965"})
        self.run_cmd([self.frame("новый.jpg")], "decide", "новый.jpg", "1970")
        self.assertEqual(photo_watch.undated(st), [])
        with mock.patch.object(photo_watch, "load", lambda: None):                          # из списка новых ушёл, но год можно поправить
            self.assertEqual([f.name for f in D.frames(SimpleNamespace(people={}))], ["новый.jpg"])

    def test_inventory_photo_with_nobody_marked(self):
        """Снимок из описи семейной папки — в списке, хоть на нём никто и не узнан; из чужой папки — нет."""
        for n in ("у-хаты.jpg", "вид-села.jpg", "у-хаты_оборот.jpg"):
            self.put(n)
        folder = self.dir / "семья"
        folder.mkdir()
        for n in ("у-хаты.jpg", "у-хаты_оборот.jpg"):
            self.where[n] = self.where[n].rename(folder / n)
        with mock.patch.object(photo_watch, "FOLDERS", (folder,)), mock.patch.object(photo_info, "row_for", lambda n: {"cells": [n], "header": ["Файл"]}), \
                mock.patch.object(photo_watch, "load", lambda: None):
            self.assertEqual([f.name for f in D.frames(SimpleNamespace(people={}))], ["у-хаты.jpg"])

    def test_old_state_takes_the_last_batch(self):
        st = self.state("a.jpg", "b.jpg", batch=["b.jpg"])
        del st["newcomers"]
        self.assertEqual(photo_watch.newcomers(st), ["b.jpg"])


if __name__ == "__main__":
    unittest.main()
