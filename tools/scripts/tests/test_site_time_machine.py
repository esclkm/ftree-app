"""«Машина времени» (site_data/time_machine.py → data/time.json): годы и оценки, пары, события без позднего знания, снимки, выключатель.
Люди вымышленные."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401 — первым: FTREE_ROOT = вымышленное дерево
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cards  # noqa: E402
import dates  # noqa: E402
import paths  # noqa: E402
from cards.model import Fact, Person, Place, State, Tree  # noqa: E402
from _photo_dates import AGES, MANUAL, RECORD, When  # noqa: E402
from site_data import export, time_machine  # noqa: E402
from site_data.time_machine import _brief, then  # noqa: E402

TODAY = 2026
card = dates.parse_card


def fact(date, text, label="", sure="normal"):
    return Fact(1, text, [], sure, "family", card(date) if date else None, label)


class Folk:
    """Семья для одного теста: add(…) заводит человека, связи — с обеих сторон, time() — его запись в time.json."""
    def __init__(self, extras=None):
        self.people, self.events, self.divorces, self.extras = {}, [], {}, extras or export.Extras()

    def add(self, pid, born=None, died=None, parents=(), spouse=None, facts=(), sex="M"):
        fm = {k: v for k, v in (("born", born), ("died", died)) if v}
        p = Person(pid, pid, pid, sex, card(born), card(died), None, None, [], [], [], [], [], list(facts), fm)
        self.people[pid] = p
        for x in parents:
            (p.mother if self.people[x].sex == "F" else p.father).append(x)
            self.people[x].children.append(pid)
        if spouse:
            p.spouses.append(spouse)
            self.people[spouse].spouses.append(pid)
        return self

    def collect(self):
        places = {"home": Place("home", "Вербичи", "Вербичи", "деревня", True, [], None, None, [State(card("FROM 1921 TO 1939"), "Польша")])}
        tree = Tree(self.people, places, {}, self.events, self.divorces, [])
        got = time_machine.TimeMachine(export.Export(tree, self.extras), TODAY).collect()
        self.by = {p["id"]: p for p in got["people"]}
        return got

    def time(self, pid):
        self.collect()
        return self.by[pid]


class Years(unittest.TestCase):
    def test_card(self):
        p = Folk().add("a", "1901-05-02", "1970").time("a")
        self.assertEqual((p["born"], p["died"]), ({"year": 1901, "basis": "card", "date": "1901-05-02"}, {"year": 1970, "date": "1970"}))
        self.assertNotIn("until", p)

    def test_estimates_say_what_they_rest_on(self):
        f = Folk().add("dad").add("mum", "1880", sex="F", spouse="dad").add("old", "1905", parents=("dad", "mum")).add("kid", parents=("dad", "mum"))
        f.add("wife", sex="F", spouse="old").add("lonely")
        f.collect()
        self.assertEqual({i: (p.get("born", {}).get("year"), p.get("born", {}).get("basis")) for i, p in f.by.items()},
                         {"dad": (1880, "child"), "mum": (1880, "card"), "old": (1905, "card"), "kid": (1905, "parent"),
                          "wife": (1905, "spouse"), "lonely": (None, None)})
        self.assertTrue(f.by["dad"]["born"]["approx"])
        self.assertEqual(f.by["dad"]["born"]["by"], "old")

    def test_chain_of_estimates_gets_wider(self):
        """Внук 1950, отец и дед без года: каждый шаг цепочки — плюс 10 лет разброса."""
        f = Folk().add("grandpa").add("dad", parents=("grandpa",)).add("kid", "1950", parents=("dad",))
        f.collect()
        self.assertEqual([(f.by[i]["born"]["year"], f.by[i]["born"]["spread"]) for i in ("dad", "grandpa")], [(1925, 10), (1900, 20)])
        self.assertNotIn("spread", f.by["kid"]["born"])

    def test_estimate_never_makes_parent_too_young(self):
        """Сын 1940 года: по нему отец — 1915, но его матери тогда 10 лет; по жене — 1935, но сын моложе на 5 лет. Ничего не подходит — оценки нет."""
        f = Folk().add("gran", "1905", sex="F").add("mum", "1935", sex="F").add("dad", parents=("gran",), spouse="mum").add("kid", "1940", parents=("dad",))
        self.assertNotIn("born", f.time("dad"))
        f = Folk().add("mum", "1900", sex="F").add("dad", "1870").add("old", "1905", parents=("dad",)).add("x", died="1910", parents=("mum", "dad"))
        self.assertNotIn("born", f.time("x"))

    def test_presumed_alive(self):
        """Был отцом — предположительно жил до 60 и до рождения детей; без детей — не предполагаем: мог умереть ребёнком."""
        f = Folk().add("a", "1785", facts=[fact("1811", "Записан в ревизии")]).add("b", "1835", parents=("a",)).add("lone", "1840", facts=[fact("1850", "Записан в ревизии")])
        f.collect()
        self.assertEqual((f.by["a"]["last"], f.by["a"]["likely"]), (1835, 1845))
        self.assertNotIn("likely", f.by["lone"])
        f = Folk().add("a", "1785").add("b", parents=("a",)).add("c", "1875", parents=("b",))   # сын — 1850, по внуку
        self.assertEqual(f.time("a")["likely"], 1850)

    def test_presumed_alive_till_about_death(self):
        self.assertEqual(Folk().add("a", "1720", "ABT 1795", facts=[fact("1745", "Купил землю")]).time("a")["likely"], 1795)
        self.assertNotIn("likely", Folk().add("a", "1720", "BEF 1795", facts=[fact("1745", "Купил землю")]).time("a"))

    def test_estimate_against_own_dates_is_dropped(self):
        """По ребёнку 1905 вышел бы 1880, но сам он уже служил в 1875 — оценки нет, есть «когда упомянут»."""
        p = Folk().add("dad", facts=[fact("1875", "Служил в лесничестве")]).add("kid", "1905", parents=("dad",)).time("dad")
        self.assertNotIn("born", p)
        self.assertEqual(p["seen"], [1875, 1905])

    def test_fate_unknown(self):
        p = Folk().add("a", "1890", facts=[fact("1932", "Продал дом")]).time("a")
        self.assertEqual((p["last"], p["until"], p.get("living")), (1932, 1980, None))

    def test_living(self):
        f = Folk().add("a", "1980").add("b", "1900")
        f.collect()
        self.assertTrue(f.by["a"]["living"])
        self.assertNotIn("until", f.by["a"])
        self.assertNotIn("living", f.by["b"])

    def test_estimates_stay_out_of_cards(self):
        f = Folk().add("dad").add("kid", "1905", parents=("dad",))
        f.collect()
        self.assertIsNone(f.people["dad"].born)
        self.assertEqual(f.people["dad"].fm, {})


class Pairs(unittest.TestCase):
    def pair(self, *facts, kid=None, divorces=None):
        f = Folk().add("a", "1900", facts=facts).add("b", "1902", spouse="a", sex="F")
        if kid:
            f.add("kid", kid, parents=("a", "b"))
        f.divorces = divorces or {}
        return f.collect()["pairs"][0]

    def test_wedding(self):
        self.assertEqual(self.pair(fact("1925-02-10", "с [[b]]", "брак"), kid="1927"),
                         {"a": "a", "b": "b", "basis": "card", "year": 1925, "date": "1925-02-10"})

    def test_first_child(self):
        self.assertEqual(self.pair(kid="1927"), {"a": "a", "b": "b", "basis": "child", "year": 1927})

    def test_nothing(self):
        self.assertEqual(self.pair(), {"a": "a", "b": "b", "basis": "none"})

    def test_divorce(self):
        self.assertEqual(self.pair(divorces={frozenset("ab"): 1950})["to"], 1950)


class Events(unittest.TestCase):
    def events(self, *facts, born="1900", died=None):
        return Folk().add("a", born, died, facts=facts).time("a").get("events", [])

    def test_order_and_kinds(self):
        got = self.events(fact("1931", "Работал на мельнице"), fact("1925", "Родилась дочь Анна"), fact(None, "Любил рыбалку"))
        self.assertEqual([(e["from"], e["kind"]) for e in got], [(1925, "child"), (1931, "work")])

    def test_own_birth_death_and_after_death(self):
        got = self.events(fact("1900", "родился в Вербичах"), fact("1950", "умер от болезни"), fact("1980", "Поставили памятник"),
                          fact("1960", "", "фото"), fact("1890", "родился (оценка: родители поженились в 1889)"), died="1950")
        self.assertEqual(got, [])

    def test_nothing_later_than_the_event(self):
        for text, year, want in (
                ("Служил на заставе (умер в 1980 году)", 1932, "Служил на заставе"),
                ("Купил дом. В 1955 году дом сгорел. Жил с братом", 1932, "Купил дом. Жил с братом"),
                ("Учился в школе; позже стал врачом", 1932, "Учился в школе"),
                ("Крёстная — [Анна Ясенева (1905–1990)](person:aaa-001-aaa-001)", 1932, "Крёстная — [Анна Ясенева](person:aaa-001-aaa-001)"),
                ("Дом построен в 1901 году", 1932, "Дом построен в 1901 году"),
                ("**Призван** (снимок: [письмо](/media/a.jpg), 1931)", 1932, "**Призван** (снимок: письмо, 1931)"),
                ("⭐ Пас **коров** (🟡 Аудио 01, 04:26; годы — `[вывод]`) ✓", 1932, "Пас **коров**"),
                ("Написал записки (датировка `[по возрасту сына]`)", 1932, "Написал записки"),
                ("Родился Савва (дерево; ✓)", 1932, "Родился Савва (дерево)"),
                ("В 1980 году умер", 1932, "")):
            self.assertEqual(then(text, year), want, text)

    def test_nothing_is_left_of_what_was_cut(self):
        for text, want in (
                ("Окончил школу (Доклад 5; годы — )", "Окончил школу (Доклад 5)"),
                ("Умер сын (, разв. 21, № 7)", "Умер сын (разв. 21, № 7)"),
                ("Назначен мастером (трудовая книжка (копия):)", "Назначен мастером (трудовая книжка (копия))"),
                ("Построил дом. Годы:", "Построил дом. Годы"),
                ("Служил сторожем — (в 1980 году уволен)", "Служил сторожем"),
                ("Жил с братом (; ) и «» сестрой", "Жил с братом и сестрой"),
                ("Дом (1901–1905) у реки (построен — отцом)", "Дом (1901–1905) у реки (построен — отцом)")):
            self.assertEqual(then(text, 1932), want, text)

    def test_shortened_text_has_no_open_bracket(self):
        self.assertEqual(_brief("слово " * 40 + "(в скобке (внутри) ещё " + "много " * 30, 280), "слово " * 39 + "слово…")
        self.assertEqual(_brief("слово " * 40 + "**жирное " + "много " * 30, 260), "слово " * 40 + "жирное много…")

    def test_period_says_its_end_separately(self):
        e, = self.events(fact("FROM 1930 TO 1935", "Служил сторожем; в 1935 году уволен"))
        self.assertEqual((e["from"], e["to"], e["text"], e["whole"]), (1930, 1935, "Служил сторожем", "Служил сторожем; в 1935 году уволен"))

    def test_private_details_are_cleaned(self):
        raw = "Писал на anna@example.com"
        got = json.dumps(self.events(fact("1995", raw)), ensure_ascii=False)
        self.assertNotRegex(got, "anna@example")


class Portraits(unittest.TestCase):
    """Что берётся из фото карточки (SiteExtras.portraits): только открытые снимки, где видно его лицо."""
    def urls(self, media, private=(), faces=None, more=False, **card_fields):
        import site_export
        ex = site_export.SiteExtras()
        ex.private = {f"/media/{n}" for n in private}
        ex._faces = {f"/media/{n}": rows for n, rows in (faces or {}).items()}
        d = {"f": {"media": [f"[[{n}]]" for n in media], **card_fields}}
        with mock.patch.dict(site_export.by_id, {"a": d}), \
                mock.patch.object(site_export, "photo", lambda m: f"media/{m.strip('[]')}" if m else None):
            return [x if more else (x.url, x.when and x.when.label, x.box) for x in ex.portraits("a")]

    def test_private_photo_never_gets_in(self):
        """Закрыт паролем — нет ни снимка, ни его адреса; закрыт оригинал — нет и вырезанного из него лица."""
        names = ["Иван-Ясенев_портрет_1931.jpg", "Иван-Ясенев_портрет_1940.jpg"]
        self.assertEqual([u for u, *_ in self.urls(names, private=[names[1]])], ["/media/" + names[0]])
        self.assertEqual(self.urls([names[1]], private=[names[1]], avatar="[[лицо.jpg]]", avatar_from=f"[[{names[1]}]]"), [])

    def test_year_and_box(self):
        self.assertEqual(self.urls(["Иван-Ясенев_портрет_1931.jpg"]), [("/media/Иван-Ясенев_портрет_1931.jpg", "1931", None)])
        group = "Ясеневы_застолье_1950-е.jpg"
        self.assertEqual(self.urls([group], faces={group: [("a", [.1, .1, .2, .2], 0)]}), [(f"/media/{group}", "1950-е", [.1, .1, .2, .2])])

    def shots(self, media, private=()):
        import site_export
        ex = site_export.SiteExtras()
        ex.private = {f"/media/{n}" for n in private}
        d = {"f": {"media": [f"[[{n}]]" for n in media]}}
        with mock.patch.dict(site_export.by_id, {"a": d}), mock.patch.object(site_export, "photo", lambda m: f"media/{m.strip('[]')}" if m else None):
            return [(u, w.label, maybe) for u, w, maybe in ex.shots("a")]

    def test_whole_shots(self):
        """Снимок с годом берём и без отмеченного лица; «вероятно» — с пометкой; закрытый, могила, документ и без года — никогда."""
        names = ["Иван-Ясенев_на-море_1968-09.jpg", "Иван-Ясенев-вероятно_у-дома_1950-е.jpg", "Иван-Ясенев_в-саду_1970.jpg", "Иван-Ясенев_могила_1990.jpg", "Иван-Ясенев_в-саду.jpg",
                 "Иван-Ясенев_фото-удостоверение_1984.jpg"]
        self.assertEqual(self.shots(names, private=[names[2]]), [("/media/" + names[1], "1950-е", True), ("/media/" + names[0], "1968", False)])

    def test_shots_only_from_his_life(self):
        class Extras(export.Extras):
            def shots(self, pid):
                return [("/media/a.jpg", When(1890, 1890, 1890, RECORD), False), ("/media/b.jpg", When(1930, 1936, 1933, AGES), True),
                        ("/media/c.jpg", When(2026, 2026, 2026, RECORD), False)]
        self.assertEqual(Folk(Extras()).add("a", "1900", "1970").time("a")["shots"],
                         [{"url": "/media/b.jpg", "year": 1933, "from": 1930, "to": 1936, "approx": True, "guess": True, "unsure": True}])

    def test_not_his_face(self):
        group = "Ясеневы_застолье_1950.jpg"
        self.assertEqual(self.urls([group]), [])                                             # общий снимок без рамок лиц
        self.assertEqual(self.urls([group], faces={group: [("b", [.1, .1, .2, .2], 0)]}), [])   # рамка другого человека
        for n in ("Иван-Ясенев_могила_2026-11-07.jpg", "Иван-Ясенев_портрет_restored.jpg", "Иван-Ясенев-вероятно_фото-на-документ.jpg",
                  "Иван-и-Анна-Ясеневы_совместный-портрет.jpg", "Анна-и-Пётр_под-портретом-родителей.jpg", "Иван-Ясенев_фото-профсоюзный-билет_1984.jpg"):
            self.assertEqual(self.urls([n]), [], n)
        scan = "GASO_1-1-1_revizskaya_1834_Yasenevy.jpg"                                      # в кружке — лист дела
        self.assertEqual(self.urls([scan], avatar=f"[[{scan}]]", avatar_from=f"[[{scan}]]"), [])

    def test_undated_avatar_goes_first(self):
        got = self.urls(["Анна_портрет.jpg", "Яна_портрет.jpg"], avatar="[[Я_аватар.jpg]]", avatar_from="[[Яна_портрет.jpg]]")
        self.assertEqual([u for u, *_ in got], ["/media/Я_аватар.jpg", "/media/Анна_портрет.jpg"])

    def test_cut_out_face_replaces_the_photo(self):
        n = "Иван-Ясенев_портрет_1931.jpg"
        self.assertEqual(self.urls([n], avatar="[[лицо.jpg]]", avatar_from=f"[[{n}]]"), [("/media/лицо.jpg", "1931", None)])


    def test_cut_out_face_knows_its_photo(self):
        n = "Иван-Ясенев_портрет_1930-е.jpg"
        got, = self.urls([n], more=True, avatar="[[лицо.jpg]]", avatar_from=f"[[{n}]]")
        self.assertEqual((got.url, got.whole, got.when.label), ("/media/лицо.jpg", "/media/" + n, "1930-е"))

    def test_span_of_years(self):
        for when, span in (("1931", (1931, 1931)), ("1930е", (1930, 1939)), ("около_1931", (1926, 1936))):
            got, = self.urls([f"Иван-Ясенев_портрет_{when}.jpg"], more=True)
            self.assertEqual(((got.when.lo, got.when.hi), got.whole), (span, None), when)

    def test_before_a_year_is_open(self):
        for words, span in (("до-1931", (None, 1931)), ("после-1931", (1931, None))):
            got, = self.urls([f"Иван-Ясенев_портрет_{words.replace('-', '_')}.jpg"], more=True)
            self.assertEqual((got.when.lo, got.when.hi), span, words)


class AgeOnPhoto(unittest.TestCase):
    """Возраст на снимке: [от, до] или нет. Человек родился в born, снято с года lo по год hi."""
    def age(self, lo, hi=0, born="1964-05-02", died=None, basis=RECORD):
        hi = lo if hi == 0 else hi
        when = When(lo, hi, lo or hi, basis) if lo or hi else None
        class Extras(export.Extras):
            def portraits(self, pid):
                return [export.Portrait("/media/a.jpg", when, None)] if pid == "a" else []
        f = Folk(Extras()).add("dad", "1930")
        photo, = f.add("a", born, died, parents=("dad",)).time("a")["photos"]
        return photo.get("age")

    def test_exact_year(self):
        self.assertEqual(self.age(1994), [30, 30])
        self.assertEqual(self.age(1964), [0, 0])

    def test_decade_is_a_range_not_an_age(self):
        self.assertEqual(self.age(1980, 1989), [16, 25])

    def test_decade_of_birth_and_of_death(self):
        """«1960-е» у рождённого в 1964 — не «минус 4 года», а от 0 до 5; после смерти лет не прибавляется."""
        self.assertEqual(self.age(1960, 1969), [0, 5])
        self.assertEqual(self.age(1990, 1999, died="1992"), [26, 28])

    def test_before_birth_and_after_death(self):
        self.assertIsNone(self.age(1963))
        self.assertIsNone(self.age(1950, 1959))
        self.assertEqual(self.age(1992, died="1992"), [28, 28])
        self.assertIsNone(self.age(1993, died="1992"))

    def test_future_part_of_decade(self):
        self.assertEqual(self.age(2020, 2029), [56, TODAY - 1964])

    def test_about_a_year(self):
        """«Около 1985» — пять лет в обе стороны."""
        self.assertEqual(self.age(1980, 1990), [16, 26])

    def test_no_photo_year(self):
        self.assertIsNone(self.age(None))

    def test_open_side(self):
        """«До 1994», «после 1994» — это не «снято в 1994»: возраст неизвестен."""
        self.assertIsNone(self.age(None, 1994))
        self.assertIsNone(self.age(1994, None))

    def test_only_birth_year_from_card(self):
        self.assertIsNone(self.age(1994, born=None))       # год по отцу есть, но это оценка
        for born in ("BEF 1965", "AFT 1960"):
            self.assertIsNone(self.age(1994, born=born), born)
        self.assertEqual(self.age(1994, born="ABT 1964"), [30, 30])
        self.assertEqual(self.age(1994, born="BET 1962 AND 1965"), [29, 32])

    def test_too_wide(self):
        self.assertEqual(self.age(1990, 2000), [26, 36])
        self.assertIsNone(self.age(1990, 2001))

    def test_guess_may_be_wider(self):
        """Год оценила программа — до 20 лет; что сказал человек — по-прежнему до 10."""
        self.assertEqual(self.age(1990, 2010, basis=AGES), [26, 46])
        self.assertIsNone(self.age(1990, 2011, basis=AGES))
        self.assertIsNone(self.age(1990, 2010, basis=MANUAL))

    def test_ages_for_the_list(self):
        rows = [{"id": "a", "photos": [{"url": "/1", "age": [30, 30]}, {"url": "/2", "age": [1, 1]}, {"url": "/3", "age": [30, 30]}, {"url": "/4"}]},
                {"id": "b", "photos": [{"url": "/5"}]}, {"id": "c"}]
        self.assertEqual(time_machine.ages(rows), {"a": [[1, 1], [30, 30]]})


class Switch(unittest.TestCase):
    def setUp(self):
        self.old = dict(paths.CONFIG)
        self.addCleanup(lambda: (paths.CONFIG.clear(), paths.CONFIG.update(self.old)))

    def files(self, value):
        paths.CONFIG["site"] = {**self.old.get("site", {}), **({} if value is None else {"time_machine": value})}
        return export.Export(cards.load()).files()

    def test_off_by_default(self):
        for value in (None, False):
            files = self.files(value)
            self.assertNotIn("time.json", files)
            self.assertNotIn("time_machine", files["index.json"])

    def test_on(self):
        files = self.files(True)
        self.assertIs(files["index.json"]["time_machine"], True)
        self.assertEqual({p["id"] for p in files["time.json"]["people"]}, set(cards.load().people))

    def test_switched_off_file_is_removed(self):
        with tempfile.TemporaryDirectory() as d:
            for value, there in ((True, True), (False, False)):
                paths.CONFIG["site"] = {"time_machine": value}
                export.write(cards.load(), Path(d))
                self.assertEqual((Path(d) / "time.json").exists(), there)

    def test_wrong_value(self):
        with self.assertRaisesRegex(SystemExit, "time_machine"):
            self.files("да")


if __name__ == "__main__":
    unittest.main()
