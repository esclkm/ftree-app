import argparse
import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец, не живое (tests/sample_tree.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import familysearch as fs  # noqa: E402


def person(pid, name, principal=False, male=True, facts=()):
    return {"id": pid, "principal": principal, "gender": {"type": "http://gedcomx.org/" + ("Male" if male else "Female")},
            "names": [{"nameForms": [{"fullText": name}]}],
            "facts": [{"type": "http://gedcomx.org/" + k, "date": {"original": d}, "place": {"original": pl}}
                      for k, d, pl in facts]}


def entry(eid, persons, rels, rtype="Birth", film="000000123_004_ZZ7G-QQ7", img="9ZZZ-QQQQ-41CX"):
    return {"id": eid, "content": {"gedcomx": {
        "persons": persons,
        "relationships": [{"type": "http://gedcomx.org/" + t, "person1": {"resourceId": a}, "person2": {"resourceId": b}}
                          for t, a, b in rels],
        "sourceDescriptions": [{"coverage": [{"recordType": "http://gedcomx.org/" + rtype}],
                                "about": f"https://www.familysearch.org/ark:/61903/3:1:{img}"}],
        "fields": [{"type": "http://familysearch.org/types/fields/DigitalFilmNbr", "values": [{"text": film}]}]}}}


# Николай Ясенев, рожд. 16.04.1892 — запись вымышленная, сокращённая до нужных полей
ANTONY = entry("ZZ5E-QQ5", [
    person("p1", "Николай Ясенев", principal=True, facts=[("Birth", "16 Apr 1892", "Гродненская губерния")]),
    person("p2", "Аким Евстафьев Ясенев"),
    person("p3", "Ирина Сергеевна", male=False)],
    [("ParentChild", "p2", "p1"), ("ParentChild", "p3", "p1"), ("Couple", "p2", "p3")])

# Брак: у жениха первым фактом идёт «рождение», вычисленное из возраста, — событие записи всё равно брак
WEDDING = entry("ZZ6F-QQ6", [
    person("p1", "Вавила Прокопов Ясенев", principal=True,
           facts=[("Birth", "1823", ""), ("Marriage", "1845", "Гродненская губерния")]),
    person("p2", "Мелания Липская", male=False), person("p3", "Савва Кленюк")],
    [("Couple", "p1", "p2"), ("ParentChild", "p3", "p2")], rtype="Marriage", img="9ZZZ-QQQQ-41MG")


class ParseEntry(unittest.TestCase):
    def test_roles_film_image(self):
        x = fs.parse_entry(ANTONY)
        self.assertEqual(x["name"], "Николай Ясенев")
        self.assertEqual(x["others"], ["отец Аким Евстафьев Ясенев", "мать Ирина Сергеевна"])
        self.assertEqual((x["film"], x["image"], x["id"]), ("000000123", "9ZZZ-QQQQ-41CX", "1:1:ZZ5E-QQ5"))
        self.assertEqual((x["kind"], x["date"], x["born"]), ("рожд.", "16 Apr 1892", "1892"))

    def test_marriage_event_not_computed_birth(self):
        x = fs.parse_entry(WEDDING)
        self.assertEqual((x["kind"], x["date"], x["born"]), ("брак", "1845", "1823"))
        self.assertEqual(x["others"], ["супруг(а) Мелания Липская", "отец Мелания Савва Кленюк"])

    def test_empty_entry(self):
        self.assertIsNone(fs.parse_entry({"id": "X", "content": {"gedcomx": {}}}))


class OwnFilter(unittest.TestCase):
    def test_given_and_birth_years(self):
        x = fs.parse_entry(ANTONY)
        self.assertTrue(fs.keep(x, "Никола", "1885-1900"))
        self.assertFalse(fs.keep(x, "Аким", None))
        self.assertFalse(fs.keep(x, None, "1850-1870"))

    def test_yo_is_e(self):
        x = dict(fs.parse_entry(ANTONY), name="Пётр Ясенев")
        self.assertTrue(fs.keep(x, "Петр", None))

    def test_two_index_passes_become_one_row(self):
        a = fs.parse_entry(ANTONY)
        b = dict(a, id="1:1:ZZ5E-XXXX")
        rows = fs.merge_copies([a, b])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["copies"], 2)


class Rate(unittest.TestCase):
    def test_hour_limit(self):
        now = 10_000.0
        state = {"times": [now - 10] * (fs.HOURLY - 2), "stop_until": 0}
        self.assertEqual(fs.rate_plan(state, 5, now)[0], 2)
        self.assertEqual(fs.rate_plan({"times": [now - 4000] * 500, "stop_until": 0}, 5, now)[0], 5)

    def test_after_429_wait(self):
        n, why = fs.rate_plan({"times": [], "stop_until": 10_500}, 3, 10_000)
        self.assertEqual(n, 0)
        self.assertIn("429", why)


def ns(**kw):
    base = dict(surname=None, given=None, father=None, father_surname=None, mother=None, spouse=None,
                spouse_surname=None, born=None, died=None, married=None, collection=fs.GRODNO, film=None,
                exact=False, param=None)
    base.update(kw)
    return argparse.Namespace(**base)


class Params(unittest.TestCase):
    def test_film_with_surname_is_not_sent(self):
        # сайт держит q.filmNumber только один; с фамилией молча ищет по всем — плёнку отбираем сами
        p = dict(fs.records_params(ns(surname="Ясенев", film="000000123")))
        self.assertNotIn("q.filmNumber", p)
        p = dict(fs.records_params(ns(film="000000123")))
        self.assertEqual(p["q.filmNumber"], "000000123")

    def test_years_and_exact(self):
        p = fs.records_params(ns(surname="Ясенев", born="1880-1900", exact=True, collection="all"))
        self.assertIn(("q.surname.exact", "on"), p)
        self.assertIn(("q.birthLikeDate.to", "1900"), p)
        self.assertNotIn("f.collectionId", dict(p))


class StateLine(unittest.TestCase):
    def test_empty_is_not_absence(self):
        self.assertIn("не «нет в архиве»", fs.state_line("", 0))

    def test_blocked_is_not_result(self):
        self.assertIn("не «нет»", fs.state_line("не дошло: 429", 0))

    def test_found(self):
        self.assertEqual(fs.state_line("", 3, 3), "нашлось 3")

    def test_state_word_for_journal(self):
        self.assertEqual(fs.state_word("не дошло: 429", 0), "не дошло")
        self.assertEqual(fs.state_word("не дошло: 429", 4), "частично")
        self.assertEqual(fs.state_word("не дошло: 403 — закрыто", 0), "закрыто")
        self.assertEqual(fs.state_word("", 0), "пусто")
        self.assertEqual(fs.state_word("", 5, got=100, total=136), "частично")   # забрали не всё
        self.assertEqual(fs.state_word("", 1, got=136, total=136), "нашлось")


def page_entry(n, text="Know all men that Zeno Yasenev of Philadelphia sold", **content):
    return {"id": f"3:1:ZZZZ-{n}", "content": {"recordDate": "1901", "recordType": "Legal", "recordPlace": "Pennsylvania",
                                               "textDocument": text, **content}}


class FullText(unittest.TestCase):
    """Команда целиком, без сайта: ответы вымышлены, браузер, счётчик запросов и журнал подменены."""

    def run_cmd(self, *args, total=1, status=200, fail_at=None, left=fs.HOURLY, journal=(), entries=None):
        self.asked, self.logged, self.js = [], [], ""

        def browser(js, timeout):
            self.js = js
            out = []
            for u in json.loads(re.search(r"const urls=(\[.*?\]), pause=", js).group(1)):
                q = {k: v[0] for k, v in parse_qs(urlsplit(u).query).items()}
                self.asked.append(q)
                if len(self.asked) - 1 == fail_at:
                    out.append({"u": u, "t": 0, "status": status, "body": None})
                    break
                o, c = int(q["offset"]), int(q["count"])
                got = entries if entries is not None else [page_entry(i) for i in range(o, min(o + c, total))]
                out.append({"u": u, "t": 0, "status": 200, "body": {"results": total, "entries": got}})
                if len(got) < fs.TEXT_PAGE:
                    break
            return out
        out = io.StringIO()
        with mock.patch.object(fs, "browser", browser), mock.patch.object(fs, "rate_save"), \
                mock.patch.object(fs, "rate_load", lambda: {"times": [], "stop_until": 0}), \
                mock.patch.object(fs, "rate_plan", lambda s, want, now: (min(want, left), "")), \
                mock.patch.object(fs, "wait_gap"), mock.patch.object(fs.searched, "read_log", lambda: list(journal)), \
                mock.patch.object(fs.searched, "cmd_add", self.logged.append), contextlib.redirect_stdout(out):
            self.code = fs.main(["fulltext", *args])
        return out.getvalue()

    def test_old_query_and_journal_key_unchanged(self):
        self.run_cmd("Вербичи", "--years", "1880-1900")
        self.assertEqual(self.asked, [{"m.defaultFacets": "on", "m.queryRequireDefault": "on", "q.text": "Вербичи",
                                       "q.recordYear.from": "1880", "q.recordYear.to": "1900", "count": "20", "offset": "0"}])
        self.assertEqual(self.logged[0].what, "текст страниц: text=Вербичи recordYear.from=1880 recordYear.to=1900")

    def test_all_words_encoded_once(self):
        self.run_cmd('Yasen* "Red Harbor" +deed', "--all-words")
        self.assertEqual(self.asked[0]["q.text"], '+Yasen* +"Red Harbor" +deed')
        self.assertIn("%2BYasen", self.js)
        self.assertNotIn("%252B", self.js)

    def test_phrase_and_wildcard_untouched_without_flag(self):
        out = self.run_cmd('"Zeno Yasenev" Jas?n*')
        self.assertEqual(self.asked[0]["q.text"], '"Zeno Yasenev" Jas?n*')
        self.assertIn("любое из", out)
        self.assertNotIn("любое из", self.run_cmd('"Zeno Yasenev"'))

    def test_bad_input_never_reaches_site(self):
        for args in (["%2BYasenev"], ["--name", "Red%20Harbor"], ['"Zeno Yasenev'], [], ["--film", "007700000"],
                     ["deed", "--film", "ZZZZ-ZZZ"]):
            with self.subTest(args), self.assertRaises(SystemExit):
                self.run_cmd(*args)
            self.assertEqual(self.asked, [])

    def test_film_and_name_sent_and_in_journal_key(self):
        self.run_cmd("--film", "7700000", "--name", "Yasenev")
        self.assertEqual((self.asked[0]["q.groupName"], self.asked[0]["q.fullName"]), ("007700000", "Yasenev"))
        self.assertNotIn("q.text", self.asked[0])
        self.assertEqual(self.logged[0].what, "текст страниц: groupName=007700000 fullName=Yasenev")
        self.assertEqual(self.logged[0].whom, "Yasenev")

    def test_already_searched_tells_options_apart(self):
        old = {"источник": "familysearch", "что": "текст страниц: text=Yasenev deed", "состояние": "нашлось",
               "дата": "2026-01-01", "итог": "нашлось 1"}
        self.assertIn("уже искали", self.run_cmd("Yasenev deed", journal=[old]))
        self.assertEqual(self.asked, [])
        for extra in (["--all-words"], ["--film", "007700000"], ["--name", "Yasenev"]):
            self.run_cmd("Yasenev deed", *extra, journal=[old])
            self.assertEqual(len(self.asked), 1, extra)

    def test_paging_respects_max(self):
        out = self.run_cmd("deed", "--max", "250", total=1000)
        self.assertEqual([(q["offset"], q["count"]) for q in self.asked], [("0", "100"), ("100", "100"), ("200", "50")])
        self.assertIn("length<100", self.js)   # короткая страница — последняя; у текста порог 100, не 50
        self.assertIn("забрано 250, показываю 60", out)
        self.assertEqual(self.logged[0].state, "частично")

    def test_paging_all_taken(self):
        self.run_cmd("deed", "--max", "300", total=130)
        self.assertEqual(len(self.asked), 2)
        self.assertEqual((self.logged[0].state, self.logged[0].result), ("нашлось", "нашлось 130"))

    def test_hour_limit_cuts_pages(self):
        self.run_cmd("deed", "--max", "300", total=300, left=1)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual((self.logged[0].state, self.logged[0].result), ("частично", "нашлось 100 из 300"))

    def seq(self, **answer):
        r = {"u": "x", "t": 1798279169.9, "status": 429, "body": None, **answer}
        with mock.patch.object(fs, "browser", lambda js, timeout: [r]), mock.patch.object(fs, "rate_save"), \
                mock.patch.object(fs, "rate_load", lambda: {"times": [], "stop_until": 0}):
            return fs.get_seq(["x"])[1]

    def test_refusal_reason_shown(self):
        why = self.seq(wait="30", why="<html><style>a{}</style><b>Too many\n requests</b> from 203.0.113.7</html>")
        self.assertTrue(why.startswith("не дошло: 429"))
        self.assertIn("просит ждать 30 с", why)
        self.assertIn("«Too many requests from [адрес]»", why)

    def test_refusal_reason_absent(self):
        why = self.seq(wait=None, why="")
        self.assertIn("не сказал", why)
        self.assertIn("ответ: пустой", why)

    def test_refusal_text_does_not_change_state(self):
        self.assertEqual(fs.state_word(self.seq(wait="403", why="error 403"), 0), "не дошло")
        self.assertEqual(fs.state_word(self.seq(status=403, why="denied"), 0), "закрыто")

    def test_refusal_fits_journal(self):
        line = fs.state_line(self.seq(wait="30", why="x" * 2000), 0)
        self.assertLess(len(line), 300)
        self.assertIn("это не «нет»", line)

    def test_429_in_the_middle(self):
        self.run_cmd("deed", "--max", "300", total=300, status=429, fail_at=1)
        self.assertEqual(self.logged[0].state, "частично")
        self.assertIn("успели разобрать 100", self.logged[0].result)

    def test_film_over_300_warns(self):
        self.assertIn("забывает про плёнку", self.run_cmd("deed", "--film", "007700000", total=301))
        self.assertIn("фильтр плёнки ненадёжен", self.logged[0].result)
        self.assertNotIn("забывает про плёнку", self.run_cmd("deed", "--film", "007700000", total=300))
        self.assertNotIn("забывает про плёнку", self.run_cmd("deed", total=301))

    def test_empty_film_is_not_an_answer(self):
        out = self.run_cmd("deed", "--film", "007700000", total=0)
        self.assertIn("плёнка не расшифрована", out)
        self.assertIn("пусто не значит «нет»", out)
        self.assertEqual(self.logged[0].state, "пусто")

    def test_snippet(self):
        doc = {"textDocument": "x " * 200 + "sold by Zeno\n Yasenev here"}
        for term in ("+Yasen*", "yas?nev", '+"Zeno Yasenev"'):
            self.assertIn("Yasenev here", fs.snippet(doc, [term]), term)
        self.assertEqual(fs.snippet({"textDocument": "a", "highlightTexts": ["to <em>Yasenev</em>"]}, ["Yasenev"]), "to Yasenev")
        self.assertIn("в отрывке нет", fs.snippet({"textDocument": "cut"}, ["Yasenev"]))


if __name__ == "__main__":
    unittest.main()
