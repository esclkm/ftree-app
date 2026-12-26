"""Снимки одной съёмки и одного события стоят рядом (photo_groups.py). Описи, имена и годы вымышленные."""
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401 — первым: FTREE_ROOT = вымышленное дерево
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import photo_groups as pg  # noqa: E402
import photo_info  # noqa: E402

DAY = "2030-02-03"


def shot(n):
    return f"Ясеневы_присылка-{DAY}-альбом-{n:02}.jpg"


def group(level, photos, decision="да", **more):
    return {"level": level, "decision": decision, "title": "т", "photos": photos, **more}


def years(table):
    return lambda name: table.get(name)


class Inventory(unittest.TestCase):
    """Опись присылки: № → (подпись, кто, где и когда); исходник — scan-NN.jpg, копия — shot(NN)."""
    def use(self, table):
        rows = [{"inv": Path(f"/x/{DAY}_Ясеневы/00_ОПИСЬ.md"), "title": "Опись", "section": "Альбом",
                 "header": ["№", "Подпись", "Кто", "Где и когда", "Файл"], "cells": [str(n), *cells, f"`scan-{n:02}.jpg`"]}
                for n, cells in table.items()]
        for f in (photo_info._index, pg.key):
            f.cache_clear()
            self.addCleanup(f.cache_clear)
        p = mock.patch.object(photo_info, "rows", lambda: rows)
        p.start()
        self.addCleanup(p.stop)
        out = {}
        for r in rows:
            name = shot(int(r["cells"][0]))
            inf = photo_info.from_row(r)
            y = photo_info.year(name, inf)
            out[pg.key(name)] = {"name": name, "path": None, "row": r, "on_site": True, "year": y, "rough": photo_info.year_is_rough(name, y, inf),
                                 "people": set(re.findall(r"[А-Я]\w+", r["cells"][2]))}
        return out

    def found(self, table, scene=(), known=(), new=None):
        photos = self.use(table)
        ks = list(photos)
        return [(g["level"], g["decision"], [int(re.search(r"(\d+)\.jpg", x)[1]) for x in g["photos"]]) for g in
                pg.suggest(photos, [(ks[a], ks[b], n, .5) for a, b, n in scene], list(known), new and {pg.key(x) for x in new})]


class Order(unittest.TestCase):
    Y = {"a": 1985, "b": 1990, "c": 1985, "d": None, "e": 1991, "f": None, "g": 1990}

    def put(self, items, *groups):
        got = pg.arrange(list(items), year=years(self.Y), groups=list(groups))
        self.assertEqual(sorted(got), sorted(items))          # никто не пропал и не задвоился
        return "".join(got)

    def test_group_stands_together_at_its_year(self):
        got = self.put("bacge", group("событие", ["b", "e"], when="1990"))
        self.assertEqual(got, "acbeg")                        # g (тоже 1990) внутрь группы не попал

    def test_without_year_joins_its_group(self):
        self.assertEqual(self.put("fbda", group("съёмка", ["a", "d"], when="1985")), "adbf")

    def test_no_file_old_order(self):
        old = sorted("gfdbeac", key=lambda m: (self.Y[m] is None, self.Y[m] or 0))
        self.assertEqual(self.put("gfdbeac"), "".join(old))

    def test_question_and_refusal_do_not_move(self):
        for d in ("?", "нет"):
            self.assertEqual(self.put("fbda", group("съёмка", ["a", "d"], d, when="1985")), self.put("fbda"))

    def test_shoot_stays_whole_inside_event(self):
        got = self.put("abcg", group("событие", ["a", "b", "c"], when="1985"), group("съёмка", ["a", "c"], when="1985"))
        self.assertEqual(got, "acbg")

    def test_alone_on_the_page(self):
        self.assertEqual(self.put("gc", group("событие", ["c", "b"], when="1991")), "cg")     # свой год известен — он и решает
        self.assertEqual(self.put("fag", group("событие", ["f", "b"], when="1988")), "afg")   # своего нет — место группы

    def test_missing_photo_is_harmless(self):
        self.assertEqual(self.put("ab", group("событие", ["a", "нет-такого"], when="1985")), "ab")


class Same(Inventory):
    def test_original_and_copy_are_one_photo(self):
        self.use({1: ("портрет", "", ""), 2: ("другой, как на scan-01.jpg", "", "")})
        self.assertEqual(pg.key("scan-01.jpg"), pg.key(shot(1)))
        self.assertNotEqual(pg.key("scan-01.jpg"), pg.key(shot(2)))
        self.assertEqual(pg.arrange([shot(2), shot(1), "x_1950.jpg"], groups=[group("съёмка", ["scan-01.jpg", "scan-02.jpg"])]),
                         ["x_1950.jpg", shot(1), shot(2)])     # внутри группы — порядок файла групп


class Suggest(Inventory):
    def test_words_of_the_inventory(self):
        self.assertEqual(self.found({1: ("Сад", "Анна", "1960"), 2: ("Сад, другой кадр", "как на 1", "как на 1"),
                                     3: ("Свадьба", "", "1970"), 4: ("Тост, та же свадьба, что на № 3", "", "1970")}),
                         [("съёмка", "сама", [1, 2]), ("событие", "сама", [3, 4])])

    def test_doubt_is_a_question(self):
        self.assertEqual(self.found({1: ("Ёлка", "", "1960"), 2: ("Танец", "", "Вероятно, тот же праздник, что на № 1; 1960")}),
                         [("событие", "?", [1, 2])])

    def test_two_new_years_do_not_merge(self):
        t = {1: ("Новый год", "Анна", "1985"), 2: ("Новый год", "Анна", "1991"), 3: ("Новый год, тот же праздник, что на № 1", "Анна", "1991")}
        self.assertEqual(self.found(t, scene=[(0, 1, 300), (0, 2, 300)]), [("событие", "?", [2, 3])])

    def test_year_or_people_alone_are_not_enough(self):
        self.assertEqual(self.found({1: ("Дом", "Анна", "1960"), 2: ("Река", "Иван", "1960"), 9: ("Лес", "Анна", "1960")}), [])

    def test_same_background(self):
        t = {1: ("Дом", "Анна", "1960"), 2: ("Анна у забора", "Анна", "1960")}
        self.assertEqual(self.found(t, scene=[(0, 1, 200)]), [("съёмка", "сама", [1, 2])])
        self.assertEqual(self.found(t, scene=[(0, 1, pg.WEAK)])[0][:2], ("съёмка", "?"))

    def test_copy_under_another_name_is_not_a_neighbour(self):
        photos = self.use({1: ("Дом", "Анна", "1960"), 2: ("Дом", "Иван", "1960")})
        a, b = photos
        photos[b]["on_site"] = False
        self.assertEqual(pg.suggest(photos, [(a, b, 200, .5)], []), [])
        self.assertEqual(len(pg.suggest(photos, [(a, b, 200, .5)], [], {b})), 1)       # новый снимок ещё не в карточке — смотрим
        pg.drop_copies(photos, [(a, b, 500, .9)])
        self.assertEqual(list(photos), [a])

    def test_refused_is_not_offered_again(self):
        t = {1: ("Сад", "", "1960"), 2: ("Сад, другой кадр", "", "как на 1"), 3: ("Стол", "", "Возможно, тот же день, что на № 1")}
        self.assertEqual(len(self.found(t)), 2)
        self.assertEqual(self.found(t, known=[group("событие", [shot(1), "scan-02.jpg", shot(3)], "нет")]), [])

    def test_known_is_not_offered_again(self):
        t = {1: ("Сад", "", "1960"), 2: ("Сад, другой кадр", "", "как на 1"), 3: ("Стол", "", "Возможно, тот же день, что на № 1")}
        self.assertEqual(self.found(t, known=[group("съёмка", [shot(1), shot(2)], "сама"), group("событие", [shot(1), shot(3)], "?")]), [])

    def test_question_with_mixed_ties_is_asked_once(self):
        t = {1: ("Двор", "", "1960"), 2: ("Лавка", "", "тот же двор, что на № 1; 1960"), 3: ("Окно", "", "та же одежда, что на № 2; 1960")}
        self.assertEqual(self.found(t), [("событие", "?", [1, 2, 3])])
        self.assertEqual(self.found(t, known=[group("событие", [shot(1), shot(2), shot(3)], "?")]), [])

    def test_refused_shoot_may_still_be_an_event(self):
        t = {1: ("Двор", "", "1960"), 2: ("Окно", "", "та же одежда, что на № 1; 1960"), 3: ("Лес", "", "1970"), 4: ("Пень", "", "тот же праздник, что на № 3")}
        self.assertEqual(self.found(t, known=[group("съёмка", [shot(1), shot(2)], "нет"), group("съёмка", [shot(3), shot(4)], "нет")]),
                         [("событие", "сама", [3, 4])])

    def test_only_groups_with_new_photos(self):
        t = {1: ("Сад", "", "1960"), 2: ("Сад, другой кадр", "", "как на 1"), 3: ("Стол", "", "1970"), 4: ("Стол, другой кадр", "", "как на 3")}
        self.assertEqual(self.found(t, new=[shot(4)]), [("съёмка", "сама", [3, 4])])


class File(Inventory):
    def test_write_adds_and_extends(self):
        photos = self.use({1: ("Сад", "", "1960"), 2: ("Сад, другой кадр", "", "как на 1"), 3: ("Река", "", "1970"), 4: ("Река, другой кадр", "", "как на 3")})
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "g.toml"
            f.write_text('# рукой\n[[group]]\nlevel = "съёмка"\ntitle = "Сад"   # моё слово\ndecision = "да"\nphotos = ["scan-01.jpg", "x.jpg"]\n', encoding="utf-8")
            pg.write(pg.suggest(photos, [], pg.load(f)), f)
            got = pg.load(f)
            self.assertIn("# моё слово", f.read_text(encoding="utf-8"))
            self.assertEqual([(g["decision"], g["photos"]) for g in got], [("да", ["scan-01.jpg", "x.jpg", shot(2)]), ("сама", [shot(3), shot(4)])])
            self.assertEqual(pg.suggest(photos, [], got), [])   # второй запуск ничего не добавляет


class Site(unittest.TestCase):
    """Порядок — через ту же функцию, что строит страницы людей и мест; закрытый снимок остаётся закрытым."""
    def test_private_stays_private(self):
        import site_export
        items = ["Анна_1990.jpg", "Анна_паспорт.jpg", "Анна_1950.jpg"]
        site = site_export.SiteExtras()
        site.private = {"/media/Анна_паспорт.jpg"}
        with mock.patch.object(site_export, "photo", lambda m: f"media/{m}"), \
                mock.patch.object(pg, "current", lambda: [group("событие", items[:2], when="1940")]):
            self.assertEqual(site._photos(items), [("/media/Анна_1990.jpg", False), ("/media/Анна_паспорт.jpg", True), ("/media/Анна_1950.jpg", False)])
            self.assertEqual([u for u, _ in site._photos(items, by_year=False)], [f"/media/{x}" for x in items])   # источник и кружок — как в карточке


if __name__ == "__main__":
    unittest.main()
