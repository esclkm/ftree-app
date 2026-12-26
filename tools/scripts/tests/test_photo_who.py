"""«Кто на фото?»: список снимков, постоянные номера, ответы родни из issue. Снимки — цветные прямоугольники, люди вымышленные."""
import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image  # noqa: E402

import _photo_decided as decided  # noqa: E402
import cards  # noqa: E402
import media  # noqa: E402
import paths  # noqa: E402
import photo_answers as pa  # noqa: E402
import photo_faces  # noqa: E402
import photo_info  # noqa: E402
import photo_who as pw  # noqa: E402
import site_export  # noqa: E402
from site_data import access, export  # noqa: E402

LEFT, MID, RIGHT = [0.1, 0.1, 0.2, 0.3], [0.4, 0.1, 0.5, 0.3], [0.7, 0.1, 0.8, 0.3]
# номера в образце каждый раз новые — берём по имени карточки
SERGEY, NATALIA, AKIM, VAVILA = (photo_faces.cards()[x] for x in ("Сергей Ясенев", "Наталья Ясенева", "Аким Ясенев", "Вавила Дубняк"))
MAIL, OWNER_MAIL = "zz.guest@example.com", "zz.owner@example.com"
FOLDER = "2026-12-01_Ясеневы_фото"
HEAD = "| № | Что на снимке | Кто | Где и когда | На чём держится | Спросить папу | Файл |\n|---|---|---|---|---|---|---|\n"


class Numbers(unittest.TestCase):
    def test_left_to_right_and_never_change(self):
        e = {"file": "a.jpg", "people": []}
        pw.number(e, [RIGHT, LEFT])
        self.assertEqual([(p["n"], p["box"]) for p in e["people"]], [(1, LEFT), (2, RIGHT)])
        moved = [round(v + 0.01, 4) for v in LEFT]
        pw.number(e, [MID, moved])  # новое лицо — следующий номер, хоть оно и посередине; прежнее узнано, сдвинувшись
        self.assertEqual([(p["n"], p["box"]) for p in e["people"]], [(1, LEFT), (2, RIGHT), (3, MID)])
        pw.number(e, [])  # распознавание ничего не нашло — номера остались
        self.assertEqual(len(e["people"]), 3)

    def test_photo_number_hides_name_and_survives_rename(self):
        reg = {}
        pid, e = pw.entry_of(reg, "Дубовая-8.jpg")
        self.assertRegex(pid, r"^[0-9a-f]{8}$")
        e.update(file="новое.jpg", was=["Дубовая-8.jpg"])
        self.assertEqual(pw.entry_of(reg, "Дубовая-8.jpg")[0], pid)
        self.assertEqual(pw.entry_of(reg, "новое.jpg")[0], pid)


class Segments(unittest.TestCase):
    def test_marks_names_numbers(self):
        got = pw.segments("🟢 слева — [[Сергей Ясенев]]; 🟡 в центре — вероятно, [[Наталья Ясенева|в платке]] ❓ справа — возможно, Зося (карточки нет)")
        self.assertEqual([(s["label"], s["links"], s["name"], s["doubt"]) for s in got],
                         [("слева", ["Сергей Ясенев"], "", False), ("в центре", ["Наталья Ясенева"], "", True), ("справа", [], "Зося", True)])
        self.assertEqual([(s["n"], s["links"]) for s in pw.segments("🟢 3 — [[Аким Ясенев]] (со слов Анна Дубова, 01.12.2026)")], [(3, ["Аким Ясенев"])])

    def test_names_in_a_row(self):
        """«[[А]], [[Б]] и [[В]]» — по записи на каждого; с «вероятно» или словами внутри — одна, как была."""
        for text in ("[[Сергей Ясенев]], [[Наталья Ясенева|Ната]]", "🟢 [[Сергей Ясенев]] и [[Наталья Ясенева]] (со слов Анна Дубова)"):
            self.assertEqual([(s["links"], s["listed"]) for s in pw.segments(text)], [(["Сергей Ясенев"], True), (["Наталья Ясенева"], True)], text)
        for text in ("[[Сергей Ясенев]] и, вероятно, [[Наталья Ясенева]]", "[[Сергей Ясенев]] или [[Аким Ясенев]]", "[[Сергей Ясенев]]"):
            self.assertEqual(len(pw.segments(text)), 1, text)

    def test_no_is_not_a_guess(self):
        self.assertEqual(pw.segments("2 — не [[Аким Ясенев]] (со слов Анна Дубова, 01.12.2026)"), [])

    def test_basis_for_each(self):
        self.assertEqual(pw.basis_of("слева: лицо; справа: та же рубашка", "справа", ["слева", "справа"]), "та же рубашка")


class Tree(unittest.TestCase):
    """Общая сцена: папка присылки с описью, пять снимков; лица «находит» подставное распознавание, имена в jpg — подставной exiftool."""

    def setUp(self):
        self.folder = paths.FAMILY / "messages" / FOLDER
        self.folder.mkdir(parents=True)
        self.work = pa.ARCHIVE
        self.work.mkdir(parents=True, exist_ok=True)
        self.files, self.regions, self.faces = {}, {}, {}
        before = {p: p.read_bytes() for p in paths.PEOPLE.glob("*.md")}
        toml = (paths.ROOT / "ftree.toml").read_bytes()

        def back():
            for p, b in before.items():
                p.write_bytes(b)
            (paths.ROOT / "ftree.toml").write_bytes(toml)
            shutil.rmtree(self.folder)
            shutil.rmtree(self.work)
            pw.REGISTRY.unlink(missing_ok=True)
            paths.PHOTO_DECIDED.unlink(missing_ok=True)
            self.fresh()
        self.addCleanup(back)
        self.photo("пара.jpg", [LEFT, RIGHT])
        self.photo("трое.jpg", [LEFT, MID, RIGHT])
        self.photo("известные.jpg", [LEFT])
        self.photo("паспорт-Вавилы.jpg", [LEFT])
        self.photo("повтор.jpg", [LEFT])
        self.inventory("| 1 | Двое на скамье | 🟢 слева — [[Сергей Ясенев]]; 🟡 справа — вероятно, [[Наталья Ясенева]] | около 1985, Лесогорск | справа: по платью | | `пара.jpg` |",
                       "| 2 | Застолье | ❓ не узнаны | — | — | — | `трое.jpg` |",
                       "| 3 | Портрет | 🟢 [[Сергей Ясенев]] | 1980 | подпись | — | `известные.jpg` |",
                       "| 4 | Паспорт | ❓ не узнан | — | — | — | `паспорт-Вавилы.jpg` |",
                       "| 5 | То же | как на № 1, вероятно | — | — | — | `повтор.jpg` |")
        conf = {"tree": {"repo": "boss/family"}, "site": {"owner_person": SERGEY}}
        for target, name, new in ((photo_faces, "read", lambda fs: {f: list(self.regions.get(f.name, [])) for f in fs}),
                                  (photo_faces, "write", self.write), (photo_faces, "exiftool", lambda: "exiftool"),
                                  (pw.shutil, "which", lambda x: "/bin/" + x),
                                  (pw, "find_faces", lambda fs: {f: self.faces.get(f.name, []) for f in fs}),
                                  (access, "linked", lambda t: {access.mail_print(OWNER_MAIL): SERGEY, access.mail_print("zz.kin@example.com"): NATALIA}),
                                  (paths, "tree_conf", lambda k, d=None: conf.get(k.split(".")[0], {}).get(k.split(".")[1], d))):
            m = mock.patch.object(target, name, new)
            m.start()
            self.addCleanup(m.stop)
        self.conf = conf

    def fresh(self):
        photo_info.rows.cache_clear()
        photo_info._index.cache_clear()

    def photo(self, name, faces, folder=None, like=None):  # like — тот же кадр, что у снимка с этим именем
        Image.new("RGB", (400, 300), "#" + hashlib.sha256((like or name).encode()).hexdigest()[:6]).save((folder or self.work) / name)
        self.faces[name] = faces

    def inventory(self, *rows):
        (self.folder / "00_ОПИСЬ.md").write_text(f"# Снимки\n\n{HEAD}" + "\n".join(rows) + "\n", encoding="utf-8")
        self.fresh()

    def write(self, src, faces):
        self.assertFalse(src.is_relative_to(paths.SOURCES), "оригинал в 1_sources не меняют")
        self.regions[src.name] = faces

    def collect(self, done=False):
        self.fresh()
        return {x["file"]: x for x in pw.collect(pw.disk(), photo_faces.media_of_people(), photo_faces.cards()) if (x["state"] == "done") == done}

    def row(self, n):
        self.fresh()
        return next(r["cells"] for r in photo_info.rows() if r["cells"][0] == str(n) and r["inv"].parent == self.folder)


class List(Tree):
    def test_what_is_asked(self):
        got = self.collect()
        self.assertEqual(sorted(got), ["пара.jpg", "трое.jpg"])  # узнанный портрет, паспорт и повтор — не спрашиваем
        pair = got["пара.jpg"]
        self.assertEqual([(p["n"], p["status"], p["person"]) for p in pair["people"]], [(1, "guess", SERGEY), (2, "guess", NATALIA)])
        self.assertEqual((pair["state"], pair["people"][1]["basis"]), ("guess", "по платью"))
        self.assertEqual((got["трое.jpg"]["state"], [p["status"] for p in got["трое.jpg"]["people"]]), ("todo", ["unknown"] * 3))
        self.assertEqual(got["пара.jpg"]["id"], self.collect()["пара.jpg"]["id"])

    def test_no_and_not_a_person(self):
        self.collect()
        reg = pw.load()
        pid = pw.resolve(reg, "пара.jpg")
        reg[pid]["people"][1]["not"] = [NATALIA]
        pw.save(reg)
        self.assertEqual([(p["n"], p["status"], p["person"]) for p in self.collect()["пара.jpg"]["people"]], [(1, "guess", SERGEY), (2, "unknown", None)])
        reg[pid]["people"][0]["drop"] = True
        pw.save(reg)
        self.assertEqual([(p["n"], p["status"], p["person"]) for p in self.collect()["пара.jpg"]["people"]], [(2, "unknown", None)])

    def test_name_in_the_file_wins_and_all_known_is_gone(self):
        self.regions["пара.jpg"] = [{"name": "Сергей Ясенев", "box": LEFT}, {"name": "Наталья Ясенева", "box": RIGHT}]
        self.assertEqual(self.collect()["пара.jpg"]["people"][1]["status"], "guess")  # опись всё ещё говорит «вероятно»
        reg = pw.load()
        reg[pw.resolve(reg, "пара.jpg")]["people"][1]["sure"] = True
        pw.save(reg)
        text = (self.folder / "00_ОПИСЬ.md").read_text(encoding="utf-8")
        (self.folder / "00_ОПИСЬ.md").write_text(text.replace("около 1985", "1985"), encoding="utf-8")
        self.assertNotIn("пара.jpg", self.collect())

    def test_solved_photo_moves_to_the_gallery(self):
        self.assertEqual(self.collect(done=True), {})  # «известные.jpg» никто не спрашивал, и в карточке его нет — на сайт не выносим
        self.collect()
        self.regions["пара.jpg"] = [{"name": "Сергей Ясенев", "box": LEFT}, {"name": "Наталья Ясенева", "box": RIGHT}]
        reg = pw.load()
        pid = pw.resolve(reg, "пара.jpg")
        reg[pid]["people"][1]["sure"] = True
        pw.save(reg)
        for _ in range(2):  # и при следующих сборках ссылка на него жива
            self.assertNotIn("пара.jpg", self.collect())
            got = self.collect(done=True)["пара.jpg"]
            self.assertEqual((got["id"], got["collection"], got["ask"]), (pid, "Снимки", []))

    def test_when_and_where_are_needed_too(self):
        row = {"header": ["№", "Что", "Кто", "Когда", "Где"], "cells": ["1", "Сад", "Анна", "1980", "—"]}
        ask = lambda said=None, **c: pw.about({**row, "cells": [c.get(k, v) for k, v in zip(("n", "what", "who", "when", "where"), row["cells"])]}, {"said": said or {}})[1]  # noqa: E731
        self.assertEqual(ask(), ["where"])
        self.assertEqual(ask(where="Лесогорск"), [])
        self.assertEqual(ask(where="🟡 Лесогорск", what="🟡 сад"), ["what", "where"])
        self.assertEqual(ask({"where": pw.LOST}), [])
        self.assertEqual(ask(where="уже не узнать (со слов Анна); прежде: ❓ двор"), [])
        self.assertEqual(ask({"where": "🟡 Лесогорск"}), ["where"])  # поправили слова, а сомнение оставили
        self.assertEqual(pw.about(row, {"said": {"when": "1981", "what": "Сад Зоси"}})[0], {"what": "Сад Зоси", "when": "1981", "where": ""})  # исправленное — вместо прежнего
        self.assertEqual(pw.about(None, {})[1], [])  # строки описи нет — о месте и времени не спрашиваем
        both = {"header": ["Что", "Где и когда"], "cells": ["Сад", "—"]}
        self.assertEqual(pw.about(both, {"said": {"when": "1980"}})[1], ["where"])

    def test_names_in_a_row_are_a_guess_for_each(self):
        """Имён через запятую столько же, сколько лиц, — догадка каждому, и снимок ждёт «да»: кто где, опись не говорит."""
        self.inventory("| 1 | Двое | [[Сергей Ясенев]], [[Наталья Ясенева]] | около 1985, Лесогорск | — | — | `пара.jpg` |",
                       "| 2 | Трое | [[Сергей Ясенев]], [[Наталья Ясенева]] | 1985, Лесогорск | — | — | `трое.jpg` |")
        got = self.collect()
        self.assertEqual([(p["status"], p["person"]) for p in got["пара.jpg"]["people"]], [("guess", SERGEY), ("guess", NATALIA)])
        self.assertEqual((got["пара.jpg"]["state"], got["пара.jpg"]["people"][0]["basis"]), ("guess", ""))
        self.assertEqual({p["status"] for p in got["трое.jpg"]["people"]}, {"unknown"})  # лиц больше, чем имён
        self.assertEqual(got["трое.jpg"]["others"], [SERGEY, NATALIA])

    def test_passer_by_does_not_hold_the_photo(self):
        self.collect()
        reg = pw.load()
        for p in reg[pw.resolve(reg, "трое.jpg")]["people"]:
            p["skip"] = True
        pw.save(reg)
        got = self.collect()["трое.jpg"]  # «❓ не узнаны» в описи уже не держит, ждём только место и время
        self.assertEqual((got["state"], got["ask"], {p["status"] for p in got["people"]}), ("place", ["when", "where"], {"skip"}))

    def test_question_of_the_inventory_is_not_about_people(self):
        """Лица узнаны, остался вопрос — снимок не разобран, но и не в основном списке; ответили и зачеркнули — разобран."""
        def state(ask, when="1985, Лесогорск"):
            self.inventory(f"| 1 | Двор | [[Сергей Ясенев]] | {when} | — | {ask} | `известные.jpg` |")
            got = {**self.collect(), **self.collect(done=True)}.get("известные.jpg")
            return got and (got["state"], got["question"])
        self.assertEqual(state("Чья свадьба?"), ("place", "Чья свадьба?"))
        self.assertEqual(state("Как звали щенка?", "—"), ("place", "Как звали щенка?"))
        self.inventory("| 1 | Свадьба | ❓ не узнан | 1985, Лесогорск | — | Чья свадьба? | `известные.jpg` |")
        self.assertEqual(self.collect()["известные.jpg"]["state"], "todo")  # держит сам «не узнан»
        self.assertEqual(state("—", "—"), ("place", ""))
        for closed in ("—", "~~Чья свадьба?~~", "Чья свадьба? ✅ Акима"):
            self.assertEqual(state(closed), ("done", ""), closed)

    def test_broken_file_is_not_asked(self):
        self.assertIn("трое.jpg", self.collect())
        self.inventory("| 2 | ⚠️ **ФАЙЛ БИТЫЙ — ПЕРЕИЗВЛЕЧЬ.** Застолье | ❓ не узнаны | — | — | — | `трое.jpg` |")
        self.assertNotIn("трое.jpg", {**self.collect(), **self.collect(done=True)})

    def test_collection_from_the_head_of_the_inventory(self):
        f = self.folder / "00_ОПИСЬ.md"
        f.write_text(f.read_text(encoding="utf-8").replace("# Снимки\n", "# Снимки\n\n**Коллекция:** Альбом Дубовых — передала Анна\n"), encoding="utf-8")
        self.assertEqual(self.collect()["пара.jpg"]["collection"], "Альбом Дубовых — передала Анна")

    def test_without_faces_only_known_numbers(self):
        self.collect()
        before = pw.REGISTRY.read_text(encoding="utf-8")
        with mock.patch.object(pw, "find_faces", side_effect=AssertionError("на GitHub лиц не ищем")):
            self.fresh()
            got = pw.collect(pw.disk(), {}, photo_faces.cards(), detect=False)
        self.assertEqual(len(got), 2)
        self.assertEqual(pw.REGISTRY.read_text(encoding="utf-8"), before)

    def test_original_and_shortened_copy_are_one_photo(self):
        """Опись называет оригинал целиком, а копию — сокращённо: на странице одна копия, адрес оригинала ведёт на неё."""
        text = (self.folder / "00_ОПИСЬ.md").read_text(encoding="utf-8").split("\n")[4:-1]
        self.photo("IMG-77.jpg", [LEFT, RIGHT], self.folder)
        self.inventory(*text, "| 6 | У реки | ❓ не узнаны | — | — | — | `IMG-77.jpg` |")
        self.photo("Ясеневы-у-реки_летом-11.jpg", [LEFT])
        first = self.collect()["IMG-77.jpg"]["id"]
        reg = pw.load()
        reg[first]["said"] = {"when": "1970"}
        pw.save(reg)
        self.inventory(*text, "| 6 | У реки | ❓ не узнаны | — | — | — | `IMG-77.jpg` → `Ясеневы-у-реки_…-11.jpg` |")
        got = self.collect()
        self.assertNotIn("IMG-77.jpg", got)
        copy = got["Ясеневы-у-реки_летом-11.jpg"]
        self.assertEqual((copy["title"], copy["old"], copy["when"], len(copy["people"])), ("У реки", [first], "1970", 1))
        with mock.patch.object(pw, "twins", side_effect=AssertionError("на GitHub вместо фото пустышки")):
            self.fresh()
            stub = {x["file"]: x["old"] for x in pw.collect(pw.disk(), {}, photo_faces.cards(), detect=False)}
        self.assertEqual(stub.get("Ясеневы-у-реки_летом-11.jpg"), [first])
        self.assertNotIn("IMG-77.jpg", stub)
        p = pa.plan({"photo": first, "people": []}, None, pa.State.now())  # ответ, данный по старому адресу
        self.assertIn(copy["id"], p.problems[0])

    def test_short_name_that_fits_two_rows_is_nobody(self):
        self.inventory("| 1 | А | ❓ | — | — | — | `Ясеневы-у-реки_…-1.jpg` |", "| 2 | Б | ❓ | — | — | — | `Ясеневы-у-реки_летом…1.jpg` |")
        self.assertIsNone(photo_info.row_for("Ясеневы-у-реки_летом-1.jpg"))
        self.assertEqual(photo_info.row_for("Ясеневы-у-реки_весной-1.jpg")["cells"][0], "1")

    def test_what_is_one_frame(self):
        def hidden(*names, cards=(), like=None):
            for n in names:
                self.photo(n, [], like=like)
            return pw.twins([(n, None) for n in names], pw.disk(), {n: {"Аким Ясенев"} for n in cards})
        old, new, pic = "Аким_у-хаты_архив-Вики.jpg", "Аким_у-хаты_реставрация.jpg", "Аким_у-хаты_было-стало_раскраска-ИИ.jpg"
        self.assertEqual(hidden(old, new, pic, cards=(old, new, pic)), {old: new, pic: new})
        self.assertEqual(hidden(old, pic, cards=(old, pic)), {pic: old})  # на «было — стало» каждый человек дважды
        self.assertEqual(hidden(old, "Аким_у-хаты_архив-Гали.jpg", new), {})  # чья реставрация — не сказать
        self.assertEqual(hidden(old, "Аким_у-реки_раскраска.jpg"), {})
        self.assertEqual(hidden("а.jpg", "б.jpg", cards=("б.jpg",), like="один файл"), {"а.jpg": "б.jpg"})
        self.assertEqual(hidden("в.jpg", "г.jpg"), {})
        a, b = self.work / "в.jpg", self.work / "г.jpg"
        for answer, result, want in ((decided.SAME, None, {"в.jpg": "г.jpg"}), (decided.DIFFERENT, None, {}), (decided.ONE, a, {"г.jpg": "в.jpg"})):
            decided.decide([a, b], answer, result)
            self.assertEqual(hidden("в.jpg", "г.jpg", cards=("г.jpg",)), want, answer)

    def test_which_of_the_twins_is_shown(self):
        """Выбор между оригиналами не отменяет копию из карточек; сведённый файл важнее всех; вырезка общего снимка не заменяет."""
        raw, other, copy, cut = "IMG-1.jpg", "IMG-2.jpg", "Ясеневы_свадьба-11.jpg", "Аким-Ясенев_портрет_из-свадьбы.jpg"
        for n in (raw, other):
            self.photo(n, [], self.folder)
        for n in (copy, cut, "Ясеневы_сведено.jpg"):
            self.photo(n, [])
        row = {"inv": self.folder}

        def shown(*names, cards):
            hidden = pw.twins([(n, row) for n in names], pw.disk(), {n: {"Аким Ясенев"} for n in cards})
            return (set(names) - set(hidden)).pop()
        pair = [self.folder / raw, self.folder / other]
        decided.decide(pair, decided.ONE, pair[1])
        self.assertEqual(shown(raw, other, copy, cards=(copy,)), copy)
        self.assertEqual(shown(raw, other, copy, cards=(copy, other)), copy)
        self.assertEqual(shown(raw, other, copy, cards=()), other)  # копия не из карточек — выбор в силе
        self.assertEqual(shown(raw, other, cut, cards=(cut,)), other)
        self.assertEqual(shown(copy, cut, cards=(cut,)), copy)
        decided.decide([pair[0], self.work / copy], decided.ONE, self.work / copy)  # выбрана сама копия
        self.assertEqual(shown(raw, copy, "Ясеневы_сведено.jpg", cards=("Ясеневы_сведено.jpg",)), copy)
        decided.decide(pair, decided.MERGED, self.work / "Ясеневы_сведено.jpg")
        self.assertEqual(shown(raw, other, copy, "Ясеневы_сведено.jpg", cards=(copy,)), "Ясеневы_сведено.jpg")

    def test_brackets_in_a_file_name(self):
        self.inventory("| 1 | А | ❓ | — | — | — | `Зося(предп)_с-детьми-7.jpg` |", "| 2 | Б | ❓ | — | — | — | оригинал (двор.jpg), (см. река(низ).jpg) |",
                       "| 3 | В | ❓ | — | — | — | `Зося(предп)_в-центре_…-28.jpg` |")
        got = {n: (photo_info.row_for(n) or {"cells": [None]})["cells"][0] for n in
               ("Зося(предп)_с-детьми-7.jpg", "двор.jpg", "река(низ).jpg", "Зося(предп)_в-центре_летом-28.jpg", "_с-детьми-7.jpg")}
        self.assertEqual(list(got.values()), ["1", "2", "2", "3", None], got)

    def test_media_mv_keeps_numbers(self):
        self.collect()
        pid = pw.resolve(pw.load(), "пара.jpg")
        ctx = mock.Mock(root=paths.ROOT)
        media.renumber(ctx, "2_transcripts/пара.jpg", "2_transcripts/двое.jpg")
        self.assertEqual(pw.resolve(pw.load(), "двое.jpg"), pid)
        self.assertEqual(pw.resolve(pw.load(), "пара.jpg"), pid)


def fence(s):
    return f"````text\n{s}\n````"


def block(photo, *people, when="", where="", comment="", **more):
    rows = [{"n": n, "box": box, "answer": a, "person": who, "label": label} for n, box, a, who, label in people]
    return "```json ftree-photo\n" + json.dumps({"v": 1, "photo": photo, "people": rows, "when": when, "where": where, "comment": comment, **more},
                                               ensure_ascii=False) + "\n```"


def issue(number, mail, *parts, author="boss", **extra):
    body = "\n\n".join([f"**Почта отправителя (подтвердил Google):** `{mail}`", "**Человек в дереве:** …", *parts])
    return {"number": number, "title": "Заметка с сайта: снимок", "body": body, "createdAt": "2026-12-20T10:00:00Z",
            "author": {"login": author}, "lastEditedAt": None, "editor": None, **extra}


class Names(unittest.TestCase):
    def test_a_remark_is_not_a_name(self):
        got = pw.segments("🟡 слева — возможно, снимок деда; ❓ справа — возможно, Зося (карточки нет); 🟡 сзади — ⟨Ясенев?⟩")
        self.assertEqual([x["name"] for x in got], ["", "Зося", "⟨Ясенев?⟩"])

    def test_a_remark_does_not_hide_the_owner(self):
        face = {"n": 1, "box": LEFT}
        for text, want in (("портрет в халате", ("known", "x")), ("❓ не узнан", ("unknown", None))):
            got, _ = pw.people_on({"people": [face]}, [], pw.segments(text), {"Иван": "x"}, {"Иван"}, "")
            self.assertEqual((got[0]["status"], got[0]["person"]), want)

    def test_path_is_not_shown(self):
        self.assertEqual(pw.PATH.sub("…", "копия — `1_sources/чужие/фото.jpg`"), "копия — …")


class Export(Tree):
    """Что уходит на сайт: ни закрытых сканов, ни имён файлов, ни адресов и телефонов из описи."""

    def test_private_stays_home(self):
        self.photo("скан-закрытый.jpg", [LEFT])
        text = (self.folder / "00_ОПИСЬ.md").read_text(encoding="utf-8")
        self.inventory(*text.split("\n")[4:-1], "| 6 | Кто-то | ❓ не узнан | — | — | — | `скан-закрытый.jpg` |",
                       "| 7 | Двор | ❓ не узнан, zz.kin@example.com | — | — | — | `двор.jpg` |")
        self.photo("двор.jpg", [LEFT])
        out = paths.ROOT / "выгрузка"
        self.addCleanup(shutil.rmtree, out, ignore_errors=True)
        with mock.patch.object(site_export, "OUT", out), mock.patch.object(site_export, "media_index", pw.disk()), \
                mock.patch.object(site_export, "closed_scans", lambda: {"скан-закрытый.jpg"}):
            extras = export.Extras()
            extras.who = lambda: site_export.SiteExtras.who(extras)
            self.fresh()
            got = export.Export(cards.load(), extras).who()
        text = json.dumps(got, ensure_ascii=False)
        self.assertEqual(sorted(p["title"].split(",")[0] for p in got["photos"]), ["Двое на скамье", "Двор", "Застолье"])
        for secret in ("закрыт", "example.com", "file", str(paths.ROOT)):
            self.assertNotIn(secret, text)
        self.assertEqual([c["title"] for c in got["collections"]], ["Снимки"])
        self.assertEqual({p["collection"] for p in got["photos"]}, {got["collections"][0]["id"]})
        self.assertEqual(got["done"], [])
        pair = next(p for p in got["photos"] if p["title"].startswith("Двое"))
        self.assertEqual((pair["w"], pair["h"], pair["people"][1]["person"]), (400, 300, NATALIA))
        self.assertTrue((out / pair["url"].lstrip("/")).exists())


class Answers(Tree):
    def setUp(self):
        super().setUp()
        self.collect()
        self.pair, self.three = (pw.resolve(pw.load(), f) for f in ("пара.jpg", "трое.jpg"))
        self.closed = []

    def run_(self, *raws, do=True, only=None, approved=False):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            pa.run(list(raws), do, only, approved, self.closed.append)
        self.assertNotIn("@", out.getvalue(), "почта отправителя не печатается")
        return out.getvalue()

    def snapshot(self):
        return {p: p.read_bytes() for base in (paths.PEOPLE, self.folder, self.work, pw.REGISTRY.parent) for p in base.rglob("*") if p.is_file()}

    def media(self, stem):
        return pa.photo_faces_media(stem)

    def test_owner_answer_lands_everywhere_once(self):
        mine = issue(7, OWNER_MAIL, block(self.pair, (1, LEFT, "yes", SERGEY, "Сергей"), (2, RIGHT, "yes", NATALIA, "Наталья"), when="лето 1984", where="Лесогорск, сад"))
        before = self.snapshot()
        self.assertIn("проба", self.run_(mine, do=False))
        self.assertEqual(self.snapshot(), before)
        self.run_(mine)
        self.assertEqual({(r["name"], tuple(r["box"])) for r in self.regions["пара.jpg"]}, {("Сергей Ясенев", tuple(LEFT)), ("Наталья Ясенева", tuple(RIGHT))})
        self.assertIn("пара.jpg", self.media("Наталья Ясенева"))
        cells = self.row(1)
        self.assertIn("🟢 2 — [[Наталья Ясенева]] (со слов Сергей Ясенев, 20.12.2026)", cells[2])
        self.assertEqual(cells[3], "лето 1984, Лесогорск, сад (со слов Сергей Ясенев, 20.12.2026); прежде: около 1985, Лесогорск")
        self.assertEqual(self.closed, [7])
        self.assertFalse(cards.load().errors)
        self.assertNotIn("пара.jpg", self.collect())  # всё подтверждено — со страницы ушёл
        done = self.snapshot()
        self.run_(mine)  # issue ещё открыта (GitHub не ответил на закрытие) — второй раз ничего не меняется
        self.assertEqual(self.snapshot(), done)

    def test_yes_to_a_guess_makes_the_person_known(self):
        """«Да» на догадку — человек узнан, хоть в описи и осталось «вероятно»."""
        def face(n):
            return next((p["status"], p["person"]) for x in [*self.collect().values(), *self.collect(done=True).values()] if x["id"] == self.pair for p in x["people"] if p["n"] == n)
        self.assertEqual(face(2), ("guess", NATALIA))
        self.run_(issue(7, OWNER_MAIL, block(self.pair, (2, RIGHT, "yes", NATALIA, "Наталья Ясенева"))))
        self.assertEqual(face(2), ("known", NATALIA))
        self.assertIn("вероятно", self.row(1)[2])  # прежняя запись цела
        self.assertIn("🟢 2 — [[Наталья Ясенева]]", self.row(1)[2])

    def test_nobody_to_wait_for(self):
        mine = issue(7, OWNER_MAIL, block(self.three, (1, LEFT, "skip", None, ""), (2, MID, "skip", None, ""), (3, RIGHT, "is", SERGEY, ""), what="Свадьба", lost=["when", "where"]))
        self.assertIn("случайный человек", self.run_(mine))
        self.assertEqual(self.closed, [7])
        self.assertEqual(self.row(2)[3], "когда — уже не узнать, где — уже не узнать (со слов Сергей Ясенев, 20.12.2026)")
        got = self.collect(done=True)["трое.jpg"]
        self.assertEqual((got["title"], [p["status"] for p in got["people"]]), ("Свадьба", ["skip", "skip", "known"]))
        done = self.snapshot()
        self.run_(mine)
        self.assertEqual(self.snapshot(), done)
        self.assertIn("уже подписано", self.run_(issue(8, MAIL, block(self.three, (3, RIGHT, "skip", None, ""))), only=8, approved=True))
        self.run_(issue(9, OWNER_MAIL, block(self.three, (1, LEFT, "is", NATALIA, ""))))  # потом всё же узнали
        self.assertEqual(self.collect(done=True)["трое.jpg"]["people"][0]["person"], NATALIA)

    def test_when_first_where_later(self):
        self.run_(issue(7, OWNER_MAIL, block(self.three, when="1984")))
        self.assertEqual(self.collect()["трое.jpg"]["ask"], ["where"])
        self.run_(issue(8, OWNER_MAIL, block(self.three, where="Лесогорск")))
        self.assertEqual(self.collect()["трое.jpg"]["ask"], [])
        done = self.snapshot()
        self.run_(issue(7, OWNER_MAIL, block(self.three, when="1984")), issue(8, OWNER_MAIL, block(self.three, where="Лесогорск")))
        self.assertEqual(self.snapshot(), done)

    def test_last_answer_of_the_same_person_wins(self):
        """Поправил и отправил снова: берётся последнее, прежнее не спорит и не вносится второй раз."""
        new = [0.41, 0.6, 0.5, 0.8]
        old = issue(7, OWNER_MAIL, block(self.three, (1, LEFT, "is", NATALIA, ""), (3, RIGHT, "is", SERGEY, ""), (None, new, "is", None, "Соседка"), when="1984", comment="Помню стол"))
        again = issue(8, OWNER_MAIL, block(self.three, (1, LEFT, "is", AKIM, ""), (None, new, "is", None, "Соседка"), when="1985", comment="Помню стол"))
        self.assertIn("берётся issue 8", self.run_(old, again))
        self.assertEqual(sorted(r["name"] for r in self.regions["трое.jpg"]), ["Аким Ясенев", "Сергей Ясенев", "Соседка"])  # № 3 в новом не назван — взят из прежнего
        self.assertEqual(self.row(2)[3].split(" (")[0], "1985")
        self.assertEqual([self.row(2)[2].count(x) for x in ("Соседка", "Наталья", "[[Аким Ясенев]]")], [1, 0, 1])
        self.assertEqual(self.closed, [7])  # заметка словами — в новой, она и ждёт человека
        done = self.snapshot()
        self.run_(old, again)
        self.assertEqual(self.snapshot(), done)

    def test_taken_back_answer_is_not_entered(self):
        before = self.snapshot()
        self.run_(issue(7, OWNER_MAIL, block(self.three, (1, LEFT, "is", NATALIA, ""))), issue(8, OWNER_MAIL, block(self.three, (1, LEFT, "unknown", None, ""))))
        self.assertEqual(self.snapshot(), before)

    def test_only_the_same_person_replaces_the_answer(self):
        mine = issue(7, OWNER_MAIL, block(self.three, (1, LEFT, "is", NATALIA, "")))
        fake, fake2 = (issue(n, OWNER_MAIL, block(self.three, (1, LEFT, "unknown", None, "")), author="stranger") for n in (9, 10))
        self.assertNotIn("берётся issue", self.run_(mine, issue(8, MAIL, block(self.three, (1, LEFT, "unknown", None, ""))), fake, fake2))
        self.assertEqual([r["name"] for r in self.regions["трое.jpg"]], ["Наталья Ясенева"])

    def test_joined_field_is_edited_whole(self):
        self.photo("двор.jpg", [LEFT])
        self.inventory("| 1 | Двор. Подтвердил Вавила | 🟢 [[Сергей Ясенев]] | ❓ где (*А29, 05:00*); 1970-е | — | — | `двор.jpg` |")
        got = self.collect()["двор.jpg"]
        self.assertEqual((got["both"], got["ask"], got["title"], got["when"]), (True, ["when"], "Двор. Подтвердил Вавила", "❓ где (*А29, 05:00*); 1970-е"))
        mine = issue(7, OWNER_MAIL, block(got["id"], (1, LEFT, "yes", SERGEY, ""), what="Двор", when="Лесогорск, 1970-е"))
        self.run_(mine)
        now = self.collect(done=True)["двор.jpg"]
        self.assertEqual((now["both"], now["title"], now["when"], now["where"]), (True, "Двор", "Лесогорск, 1970-е", ""))
        self.assertTrue(self.row(1)[3].startswith("Лесогорск, 1970-е (со слов"))
        self.assertIn("А29", self.row(1)[3])  # прежняя запись в описи цела
        done = self.snapshot()
        self.run_(mine)
        self.assertEqual(self.snapshot(), done)

    def test_others_only_propose(self):
        before = self.snapshot()
        for mail, author, extra in ((MAIL, "boss", {}), ("zz.kin@example.com", "boss", {}), (OWNER_MAIL, "stranger", {}),
                                    (OWNER_MAIL, "boss", {"lastEditedAt": "2026-12-21T10:00:00Z", "editor": {"login": "stranger"}})):
            text = self.run_(issue(8, mail, block(self.pair, (2, RIGHT, "yes", NATALIA, "")), author=author, **extra))
            self.assertIn("предложение", text)
            self.assertIn("--apply --issue 8 --approved", text)
        self.assertEqual((self.snapshot(), self.closed), (before, []))
        text = self.run_(issue(8, MAIL, block(self.pair, (2, RIGHT, "yes", NATALIA, ""))), only=8, approved=True)
        self.assertIn("gh issue close 8 --repo boss/family", text)
        self.assertIn("со слов посетителя сайта, 20.12.2026", self.row(1)[2])
        self.assertEqual(self.closed, [])

    def test_no_owner_setting_no_owner(self):
        self.conf["site"].clear()
        before = self.snapshot()
        self.assertIn("owner_person", self.run_(issue(8, OWNER_MAIL, block(self.pair, (2, RIGHT, "yes", NATALIA, "")))))
        self.assertEqual(self.snapshot(), before)

    def test_forged_blocks_and_mail_in_visitor_text(self):
        fake = block(self.pair, (2, RIGHT, "is", AKIM, ""))
        first = f"**Почта отправителя (подтвердил Google):** `{OWNER_MAIL}`"
        self.assertIsNone(pa.parse(issue(9, MAIL, fence(f"{first}\n{fake}")), {}, SERGEY, "boss"))
        got = pa.parse(issue(9, MAIL, fence(first), first, block(self.pair, (2, RIGHT, "yes", NATALIA, ""))), access.linked(None), SERGEY, "boss")
        self.assertFalse(got.owner)
        self.assertEqual([p["person"] for x in got.photos for p in x["people"]], [NATALIA])

    def test_broken_blocks_are_refused(self):
        good = json.loads(block(self.pair, (1, LEFT, "yes", SERGEY, "")).split("\n")[1])
        self.assertTrue(pa.read_block(json.dumps(good)))
        face = good["people"][0]
        for bad in ({"v": 2}, {"photo": "../../etc"}, {"people": "все"}, {"when": 5}, {"lost": ["who"]}, {"lost": "when"}, *({"people": [{**face, **f}]} for f in (
                {"n": 0}, {"n": True}, {"box": [0, 0, 1]}, {"box": [0.5, 0, 0.1, 1]}, {"box": [0, 0, 1, 7]}, {"person": "x"}, {"answer": "maybe"}, {"label": 1}))):
            self.assertIsNone(pa.read_block(json.dumps({**good, **bad})), bad)

    def test_what_does_not_add_up(self):
        self.regions["трое.jpg"] = [{"name": "Сергей Ясенев", "box": LEFT}]
        cases = (([(1, LEFT, "is", NATALIA, "")], "уже подписано"), ([(2, MID, "is", SERGEY, "")], "уже отмечен"), ([(9, MID, "is", NATALIA, "")], "такого номера"),
                 ([(2, RIGHT, "is", NATALIA, "")], "рамка в ответе"), ([(2, MID, "is", "aaa-000-aaa-000", "")], "в дереве нет"),
                 ([(2, MID, "is", NATALIA, ""), (3, RIGHT, "is", NATALIA, "")], "под двумя номерами"), ([(1, LEFT, "no", SERGEY, "")], "решить владельцу"))
        for people, text in cases:
            out = self.run_(issue(3, OWNER_MAIL, block(self.three, *people)), do=False)
            self.assertIn(text, out)
        for when, who, text in (("1930", NATALIA, "родился"), ("1999", VAVILA, "умер"), ("1970-е", VAVILA, ""), ("около 1953", NATALIA, "")):
            out = self.run_(issue(3, OWNER_MAIL, block(self.three, (2, MID, "is", who, ""), when=when)), do=False)
            self.assertIn(text, out) if text else self.assertNotIn("✗", out)
        self.run_(issue(3, OWNER_MAIL, block("00000000", (2, MID, "is", NATALIA, ""))))
        self.assertEqual(self.closed, [])

    def test_dispute_stops_strangers_not_the_owner(self):
        a, b = (issue(n, mail, block(self.three, (2, MID, "is", who, ""))) for n, mail, who in ((3, MAIL, SERGEY), (4, "zz.other@example.com", NATALIA)))
        self.assertIn("ответы спорят", self.run_(a, b, do=False))
        self.run_(a, issue(5, OWNER_MAIL, block(self.three, (2, MID, "is", NATALIA, ""))))
        self.assertEqual(self.regions["трое.jpg"], [{"name": "Наталья Ясенева", "box": MID}])

    def test_no_new_face_and_words(self):
        spot = [0.55, 0.5, 0.65, 0.7]
        self.run_(issue(6, OWNER_MAIL, block(self.three, (1, LEFT, "no", AKIM, ""), (3, RIGHT, "is", None, "Анна | соседка; [[Аким Ясенев]] (x)"), (2, MID, "unknown", None, ""),
                                             (None, spot, "is", AKIM, ""))))
        cell = self.row(2)[2]
        self.assertIn("1 — не [[Аким Ясенев]] (со слов", cell)
        self.assertIn("🟢 3 — Анна соседка, Аким Ясенев x (со слов", cell)
        self.assertIn("🟢 4 — [[Аким Ясенев]] (со слов", cell)
        self.assertEqual({r["name"] for r in self.regions["трое.jpg"]}, {"Анна соседка, Аким Ясенев x", "Аким Ясенев"})
        people = {p["n"]: (p["status"], p["person"], p["name"]) for p in self.collect()["трое.jpg"]["people"]}
        self.assertEqual(people, {1: ("unknown", None, ""), 2: ("unknown", None, ""), 3: ("known", None, "Анна соседка, Аким Ясенев x"), 4: ("known", AKIM, "")})
        self.assertEqual(self.closed, [6])

    def test_original_is_copied_not_changed(self):
        self.photo("из_телефона.jpg", [LEFT], self.folder)
        with (self.folder / "00_ОПИСЬ.md").open("a", encoding="utf-8") as f:
            f.write("| 6 | Мальчик | ❓ не узнан | 1990 | — | — | из_телефона.jpg |\n")
        card = paths.PEOPLE / "Аким Ясенев.md"
        card.write_text(card.read_text(encoding="utf-8").replace("sources:", 'media:\n  - "[[из_телефона.jpg]]"\nsources:', 1), encoding="utf-8")
        self.fresh()
        pid = self.collect()["из_телефона.jpg"]["id"]
        original = (self.folder / "из_телефона.jpg").read_bytes()
        mine = issue(11, OWNER_MAIL, block(pid, (1, LEFT, "is", AKIM, "")))
        self.run_(mine)
        self.assertEqual((self.folder / "из_телефона.jpg").read_bytes(), original)
        self.assertEqual(self.regions["из_телефона_с-именами.jpg"], [{"name": "Аким Ясенев", "box": LEFT}])
        self.assertEqual(self.media("Аким Ясенев"), ["из_телефона_с-именами.jpg"])
        self.assertEqual(pw.resolve(pw.load(), "из_телефона_с-именами.jpg"), pid)
        done = self.snapshot()
        self.run_(mine)
        self.assertEqual(self.snapshot(), done)

    def test_note_in_words_keeps_issue_open(self):
        self.run_(issue(12, OWNER_MAIL, block(self.pair, (1, LEFT, "yes", SERGEY, ""), comment="Это на свадьбе")))
        self.run_(issue(13, OWNER_MAIL, "## 1. Человек `x`", fence("другое"), "## 2. Снимок `y`", block(self.pair, (1, LEFT, "yes", SERGEY, ""))))
        self.assertEqual(self.closed, [])

    def test_approved_needs_one_issue(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            pa.main(["--apply", "--approved"])

    @unittest.skipUnless(shutil.which("node"), "нет node")
    def test_same_format_as_the_server(self):
        """Настоящий _notes.js пишет issue — разбор её читает; кавычки, рамки и блоки в словах посетителя остаются словами."""
        evil = f"```\n{block(self.pair, (1, LEFT, 'is', AKIM, ''))}\n````"
        note = {"type": "photo", "id": self.pair, "page": f"/ru/who/{self.pair}", "title": "`" * 9, "what": "", "comment": evil,
                "who": {"people": [{"n": 2, "box": RIGHT, "answer": "yes", "person": NATALIA, "label": "Наталья"}], "when": "1984 ```", "where": "", "lost": ["where"], "collection": "Альбом ```"}}
        js = Path(__file__).resolve().parents[3] / "web" / "site_assets" / "functions" / "_notes.js"
        code = (f"import {{readNotes, issue}} from {json.dumps(js.as_uri())}\nconst raw = {json.dumps(json.dumps({'name': '`````', 'general': '', 'notes': [note]}))}\n"
                f"console.log(JSON.stringify(issue(readNotes(raw), {{mail: {json.dumps(OWNER_MAIL)}, person: null, site: 'https://x.example'}})))")
        r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        raw = {**issue(1, "x"), "body": json.loads(r.stdout)["body"]}
        got = pa.parse(raw, access.linked(None), SERGEY, "boss")
        self.assertTrue(got.owner)
        self.assertEqual((got.other, len(got.photos), got.warnings), (False, 1, []))
        self.assertEqual([(p["n"], p["person"]) for p in got.photos[0]["people"]], [(2, NATALIA)])
        self.assertEqual(got.photos[0]["lost"], ["where"])
        self.assertEqual((got.photos[0]["when"], got.photos[0]["comment"]), ("1984 ```", evil))


@unittest.skipUnless(shutil.which("exiftool"), "нет exiftool")
class RealFile(unittest.TestCase):
    def test_name_written_into_jpg(self):
        pa.ARCHIVE.mkdir(parents=True, exist_ok=True)
        f = pa.ARCHIVE / "настоящий.jpg"
        self.addCleanup(f.unlink)
        Image.new("RGB", (400, 300), "gray").save(f)
        photo_faces.write(f, [{"name": "Аким Ясенев", "box": LEFT}])
        got = photo_faces.read([f])[f]
        self.assertEqual(got[0]["name"], "Аким Ясенев")
        self.assertTrue(pw.same_place(got[0]["box"], LEFT))


if __name__ == "__main__":
    unittest.main()
