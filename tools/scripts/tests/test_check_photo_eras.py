"""Люди разных эпох на одном фото (check_photo_eras). Люди и имена файлов — вымышленные."""
import contextlib
import io
import shutil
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

import check_photo_eras as C  # noqa: E402
import dates  # noqa: E402
import paths  # noqa: E402
import photo_info  # noqa: E402


def person(name, born=None, died=None, father=(), children=()):
    return SimpleNamespace(id=name, stem=name, born=dates.parse_card(born) if born else None, died=dates.parse_card(died) if died else None,
                           father=list(father), mother=[], children=list(children))


OLD = person("Прокоп Ясенев", "1850", "1901")
YOUNG = person("Анна Ясенева", "1930", "1990")
PEER = person("Иван Дубняк", "1925", "1980")
NODATES = person("Зося Дубняк")


def check(name, *people, row=None, caption="", places=(), origin=C.MEDIA, others=()):
    """Один снимок → [(вид, люди)]. row — строка описи: {столбец: текст}."""
    inf = {"caption": caption, "rows": list((row or {}).items()), "origin": ""}
    shot = C.Shot(name, Path("/нет") / name)
    for p in people:
        shot.mark(p.stem, origin)
    tree = SimpleNamespace(people={p.id: p for p in (*people, *others)})
    with mock.patch.object(photo_info, "info", return_value=inf):
        found, skipped = C.run(tree, [shot], set(places))
    check.text, check.skipped = [f.text for f in found], skipped
    return [(f.level, f.people) for f in found]


class Together(unittest.TestCase):
    def test_disjoint_lives(self):
        self.assertEqual(check("семья_без-даты.jpg", OLD, YOUNG), [(C.ERROR, ("Анна Ясенева", "Прокоп Ясенев"))])
        self.assertIn("отметка: карточка (media)", check.text[0])
        self.assertIn("1850 – 1901", check.text[0])

    def test_no_hidden_tolerance(self):
        """Точные даты: родилась через два года после его смерти — уже ошибка."""
        self.assertEqual(len(check("семья.jpg", OLD, person("Ева Ясенева", "1903"))), 1)
        self.assertEqual(check("семья.jpg", OLD, person("Ева Ясенева", "1901")), [])

    def test_rough_card_date_has_tolerance(self):
        self.assertEqual(check("семья.jpg", OLD, person("Ева Ясенева", "ABT 1903")), [])

    def test_overlapping_lives(self):
        self.assertEqual(check("семья.jpg", YOUNG, PEER), [])

    def test_unknown_dates_prove_nothing(self):
        self.assertEqual(check("семья_1700.jpg", NODATES, OLD, person("Ян Дубняк", None, "AFT 1800")), [(C.ERROR, ("Прокоп Ясенев",))])

    def test_year_points_at_the_wrong_mark(self):
        got = check("семья_1950.jpg", OLD, YOUNG)
        self.assertEqual(len(got), 2)
        self.assertTrue(any("сомнительна отметка: Прокоп Ясенев" in t for t in check.text), check.text)


class Guess(unittest.TestCase):
    def test_from_relatives_is_not_an_error(self):
        son = person("Пётр Ясенев", "1860")
        father = person("Ян Ясенев", children=["Пётр Ясенев"])       # род. не позже 1848, умер не позже 1953
        self.assertEqual(check("семья.jpg", father, person("Ева Дубняк", "1960"), others=[son]), [(C.GUESS, ("Ева Дубняк", "Ян Ясенев"))])
        self.assertEqual(check("семья.jpg", father, person("Ева Дубняк", "1940"), others=[son]), [])

    def test_child_cannot_be_older_than_parent(self):
        child = person("Ева Ясенева", father=["Анна Ясенева"])        # род. не раньше 1942
        self.assertEqual(check("дети_1935.jpg", child, others=[YOUNG]), [(C.GUESS, ("Ева Ясенева",))])
        self.assertEqual(check("дети_1945.jpg", child, others=[YOUNG]), [])


class Year(unittest.TestCase):
    def test_before_birth_and_after_death(self):
        self.assertEqual(check("Анна_1925.jpg", YOUNG), [(C.ERROR, ("Анна Ясенева",))])
        self.assertIn("до рождения", check.text[0])
        self.assertEqual(check("Анна_1995.jpg", YOUNG), [(C.ERROR, ("Анна Ясенева",))])
        self.assertIn("после смерти", check.text[0])
        for y in (1930, 1960, 1990):
            self.assertEqual(check(f"Анна_{y}.jpg", YOUNG), [])

    def test_rough_decade(self):
        late = person("Пётр Ясенев", "1936")
        for name in ("школа_1930-е.jpg", "школа_1930е.jpg", "школа_1930-х.jpg", "школа_1930-40е.jpg"):
            self.assertEqual(check(name, late), [], name)
        self.assertEqual(check("школа_1920-е.jpg", late), [(C.ERROR, ("Пётр Ясенев",))])

    def test_around_until_after(self):
        for text in ("около 1927", "до 1935", "1928–1932"):
            self.assertEqual(check("портрет.jpg", YOUNG, row={"Когда": text}), [], text)
        self.assertEqual(check("портрет.jpg", YOUNG, row={"Когда": "после 1985"}), [])
        for text in ("около 1920", "до 1925", "1920–1925", "после 1995"):
            self.assertEqual(len(check("портрет.jpg", YOUNG, row={"Когда": text})), 1, text)

    def test_sent_date(self):
        for name in ("Анна-Ясенева_присылка-2026-05-04-альбом-3.jpg", "2026-05-04_сканер_снимок-9.jpg", "2026-05-04_101112_40001.jpg"):
            self.assertEqual(check(name, YOUNG), [], name)


class NotTogether(unittest.TestCase):
    """Человек связан со снимком, но стоять на нём не обязан."""

    def test_grave(self):
        for name in ("Ясеневы_могила_2026-05-04.jpg", "Jasieniew_mogila_2026.jpg"):
            self.assertEqual(check(name, OLD, YOUNG), [], name)
            self.assertEqual(check.skipped, {"могила": 1})

    def test_documents(self):
        for name in ("Анна-Ясенева_свидетельство_2026.jpg", "Анна-Ясенева_памятка-о-причастии_2026-05-04.jpg"):
            self.assertEqual(check(name, OLD, YOUNG), [], name)
            self.assertEqual(check.skipped, {"документ": 1})

    def test_banquet_is_a_photo(self):
        self.assertEqual(len(check("Ясеневы_на-банкете_1995.jpg", YOUNG)), 1)

    def test_place(self):
        name = "Вербичи_старая-мельница_2026.jpg"
        self.assertEqual(check(name, OLD, YOUNG, places=[name]), [])
        self.assertEqual(check.skipped, {"место": 1})
        self.assertEqual(len(check(name, YOUNG)), 1, "не в карточке места — обычный снимок")
        self.assertEqual(len(check(name, YOUNG, places=[name], origin=C.FACE)), 1, "имя на лице — человек на снимке")
        named = "Анны-Ясеневой-дом_с-роднёй_2026.jpg"
        self.assertEqual(len(check(named, YOUNG, PEER, places=[named])), 2, "имя в файле — люди на снимке, все")

    def test_letter_is_a_hint(self):
        self.assertEqual(check("ПИСЬМО-Прокопа_1905-03-08.jpg", OLD, YOUNG), [(C.LETTER_HINT, ("Анна Ясенева",)), (C.LETTER_HINT, ("Прокоп Ясенев",))])
        self.assertEqual(check("за-письменным-столом_1905.jpg", OLD), [(C.ERROR, ("Прокоп Ясенев",))])


class Row(unittest.TestCase):
    def who(self, text):
        return C.who_in_row({"header": ["№", "Кто на фото"], "cells": ["1", text]})

    def test_marks_keep_doubt(self):
        self.assertEqual(self.who("🟢 слева — [[Анна Ясенева]]; 🟡 справа — вероятно, [[Иван Дубняк]]"),
                         [("Анна Ясенева", C.ROW), ("Иван Дубняк", C.ROW_DOUBT)])

    def test_earlier_answer_is_gone(self):
        self.assertEqual(self.who("1 — [[Анна Ясенева]] (со слов Ивана); прежде: 🟡 вероятно, [[Прокоп Ясенев]]"), [("Анна Ясенева", C.ROW)])


class WholeTree(unittest.TestCase):
    """Настоящий запуск на образце: карточка, jpg на диске, опись, решение «так и есть»."""
    NAME = "Семья-у-дома_присылка-2026-12-01-7.jpg"
    PAIR = ("Вавила Дубняк", "Сергей Ясенев")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        inv = self.tmp / "2026-12-01_фото" / "00_ОПИСЬ_фото.md"
        inv.parent.mkdir()
        inv.write_text("# Фото\n\n| № | Подпись | Кто | Когда |\n|---|---|---|---|\n"
                       f"| 7 | у дома | 🟢 [[{self.PAIR[0]}]], [[{self.PAIR[1]}]] | 1700 |\n| 8 | без файла | [[{self.PAIR[0]}]] | 1701 |\n",
                       encoding="utf-8")
        self.file = self.tmp / self.NAME
        Image.new("RGB", (40, 30), "red").save(self.file)
        self.where = {self.NAME: self.file}
        for p in (mock.patch.object(paths, "SOURCES", self.tmp), mock.patch.object(paths, "TRANSCRIPTS", self.tmp / "нет"),
                  mock.patch.object(paths, "PHOTO_ERAS", self.tmp / "eras.tsv"),
                  mock.patch.object(C.avatar, "media_paths", lambda: self.where),
                  mock.patch.object(C.photo_faces, "media_of_people", lambda: {}),
                  mock.patch.object(C.photo_faces, "read", lambda files: {}),
                  mock.patch.object(C.shutil, "which", lambda x: x)):
            p.start()
            self.addCleanup(p.stop)
        for f in (photo_info.rows, photo_info._index, photo_info.gedcom):
            f.cache_clear()
            self.addCleanup(f.cache_clear)

    def go(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = C.main(list(args))
        return code, out.getvalue()

    def test_row_finds_its_file_and_row_without_file_is_checked(self):
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn(self.NAME, out)
        self.assertIn("№ 8", out)
        self.assertIn("отметка: опись)", out)

    def test_quiet_is_one_line(self):
        code, out = self.go("--quiet")
        self.assertEqual((code, out.count("\n")), (1, 1))

    def test_fine_is_remembered(self):
        before = self.go("--quiet")[1]
        for who in self.PAIR:
            self.assertEqual(self.go("--ok", self.NAME, who)[0], 0)
        self.assertNotIn(self.NAME, self.go()[1])
        self.assertNotEqual(self.go("--quiet")[1], before)
        self.assertIn("№ 8", self.go()[1], "другие строки остались")
        new = self.tmp / "Новое-имя_присылка-2026-12-01-7.jpg"     # переименовали — решение с ним
        self.where = {new.name: self.file.rename(new)}
        self.assertNotIn(new.name, self.go()[1])
        Image.new("RGB", (40, 30), "blue").save(new)                # под тем же именем другая картинка — решать заново
        self.assertIn(new.name, self.go()[1])

    def test_fine_by_name_when_file_is_in_the_cloud(self):
        self.go("--ok", self.NAME, self.PAIR[0])
        self.file.write_bytes(b"")                                  # пустышка на GitHub
        out = self.go()[1]
        self.assertNotIn(f"{self.NAME}: {self.PAIR[0]}", out)
        self.assertIn(f"{self.NAME}: {self.PAIR[1]}", out)

    def test_row_without_file_can_be_fine(self):
        label = next(ln for ln in self.go()[1].splitlines() if "№ 8" in ln).split(": ")[1]
        self.assertEqual(self.go("--ok", label, self.PAIR[0])[0], 0)
        self.assertNotIn("№ 8", self.go()[1])

    def test_unknown_line_is_refused(self):
        self.assertEqual(self.go("--ok", self.NAME, "Нет Такого")[0], 2)
        self.assertEqual(self.go("--ok", "нет.jpg", self.PAIR[0])[0], 2)
        self.assertFalse(paths.PHOTO_ERAS.exists())

    def test_copy_and_original_are_one_line(self):
        copy = self.tmp / "processed" / "Копия_присылка-2026-12-01-7.jpg"
        copy.parent.mkdir()
        shutil.copy(self.file, copy)
        self.where[copy.name] = copy
        with mock.patch.object(paths, "PHOTOS_PROCESSED", copy.parent):
            out = self.go()[1]
        self.assertIn(copy.name, out)
        self.assertNotIn(self.NAME, out)


class NewTree(unittest.TestCase):
    def test_no_photos_yet(self):
        """Новое дерево: описи медиа ещё нет."""
        out = io.StringIO()
        with mock.patch.object(C.avatar, "MANIFEST", Path("/нет/manifest.jsonl")), contextlib.redirect_stdout(out):
            self.assertEqual(C.main(["--quiet"]), 0)
        self.assertIn("ошибок 0", out.getvalue())


if __name__ == "__main__":
    unittest.main()
