"""Тесты поля other_names: чтение и ошибки записи, имена сайта по языкам, MyHeritage, подписи ссылок.
Запуск: python3 -m unittest discover tools/scripts/tests"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец, не живое (tests/sample_tree.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import familio_sync  # noqa: E402
import known  # noqa: E402
import myheritage_plan as P  # noqa: E402
import tree as T  # noqa: E402
from cards import other_names as O  # noqa: E402
from site_data.names import person_names  # noqa: E402
from site_data.text import Text  # noqa: E402


def person(name, *other, stem=None, pid="p", **kw):
    fm = {"other_names": list(other)} if other else {}
    return NS(id=pid, name=name, stem=stem or name, fm=fm, **{"sex": "M", "spouses": [], "children": [], "facts": [], "body": "", **kw})


class Field(unittest.TestCase):
    def test_read(self):
        fm = {"other_names": ["латинское: Jasieniew", "испанское: Juan Jasieniew", "просто слово", "немецкое: Hans"]}
        self.assertEqual(O.read(fm), [("латинское", "Jasieniew"), ("испанское", "Juan Jasieniew")])
        self.assertEqual(O.forms("Иван Ясенев", fm), ["Иван Jasieniew", "Juan Jasieniew"])
        self.assertEqual(O.read({}), [])

    def test_problems(self):
        self.assertEqual(O.problems({"other_names": ["латинское: Jasieniew", "белорусское: Ясянёў", "по мужу: Дубняк"]}), [])
        for bad in ("Jasieniew", "латинское:", "немецкое: Hans", "латинское: Ясенев", "паспортное: Jasieniew (1990)",
                    {"латинское": "Jasieniew"}):
            self.assertEqual(len(O.problems({"other_names": [bad]})), 1, bad)


    def test_shown(self):
        fm = {"other_names": ["латинское: Jasieniew", "прежнее: Иван Jasieniew"], "maiden_name": "Дубняк",
              "home_names": ["дед Ваня", "Иван Ясенев"], "aliases": ["Иван", "Иван Jasieniew", "Juan Jasieniew"]}
        self.assertEqual(O.shown("Иван Ясенев", fm), [("latin", "Jasieniew"), ("former", "Иван Jasieniew"), ("maiden", "Дубняк"),
                                                      ("home", "дед Ваня"), ("spelling", "Juan Jasieniew")])
        self.assertEqual(O.forms("Иван Ясенев", fm), ["Иван Jasieniew"])
        self.assertEqual(O.shown("Ivan Jasieniew", {"aliases": ["Иван Ясенев"]}, "Иван Ясенев"), [("spelling", "Ivan Jasieniew")])
        self.assertEqual(O.problems(fm), [])

    def test_labels_on_site(self):
        """У каждого вида имени есть надпись на всех языках."""
        text = (Path(__file__).resolve().parents[1] / "site_export.py").read_text(encoding="utf-8")
        for code in [*O.CODES.values(), "maiden", "home", "spelling"]:
            self.assertRegex(text, rf"(?m)^on_{code}(\|[^|\n]+){{4}}$")

    def test_known_without_marks(self):
        self.assertEqual(known.stems("Żółć Пётр"), known.stems("Zolc Петр"))


class Site(unittest.TestCase):
    def names(self, name, *other):
        return person_names(name, [], O.site(name, {"other_names": list(other)}))

    def test_latin_surname_same_as_before(self):
        """Русская фамилия в name ничего не меняет на других языках: как было у «Иван Jasieniew»."""
        new, old = self.names("Иван Ясенев", "латинское: Jasieniew"), person_names("Иван Jasieniew", [])
        self.assertEqual(new["ru"], "Иван Ясенев")
        self.assertEqual((new["en"], new["pl"]), (old["en"], old["pl"]))
        self.assertNotIn("es", new)

    def test_own_language_first(self):
        n = self.names("Иван Ясенев", "латинское: Jasieniew", "испанское: Juan Jasieniew", "польское: Jan Jasieniew")
        self.assertEqual(n, {"ru": "Иван Ясенев", "en": "Ivan Jasieniew", "pl": "Jan Jasieniew", "es": "Juan Jasieniew"})

    def test_married_not_shown(self):
        self.assertEqual(self.names("Анна Дубняк", "по мужу: Ясенева")["en"], "Anna Dubnyak")


class Readers(unittest.TestCase):
    def test_myheritage_keeps_latin(self):
        """Человек на сайте «Иван Jasieniew», в карточке теперь «Иван Ясенев» — менять нечего."""
        p = person("Иван Ясенев", "латинское: Jasieniew")
        self.assertEqual(P.card_name(p), ("Иван", "Jasieniew"))
        self.assertTrue(P.same_name(P.card_name(p), {"firstName": "Иван", "lastName": "Jasieniew"}))
        wife = person("Агата Jasieniew", sex="F", spouses=["p"])
        self.assertEqual(P.site_names(wife, NS(people={"p": p})), {"firstName": "Агата", "lastName": "", "marriedName": "Jasieniew"})

    def test_search_and_familio(self):
        p = person("Иван Ясенев", "латинское: Jasieniew", stem="Иван Jasieniew (1878)")
        self.assertIn("Иван Jasieniew", T.names(p))
        self.assertEqual(familio_sync.names(p), ("Иван", "Ясенев"))

    def test_link_label(self):
        a = person("Иван Ясенев", "латинское: Jasieniew", stem="Иван Jasieniew (сын Прокопа)", pid="a")
        b = person("Анна Дубняк", pid="b")
        same = lambda s: s
        t = Text(NS(people={"a": a, "b": b}, places={}, sources={}), NS(text=same))
        self.assertEqual(t("[[Иван Jasieniew (сын Прокопа)]]"), "[Иван Ясенев](person:a)")
        self.assertEqual(t("[[Анна Дубняк|жена — Иван Jasieniew]]"), "[жена — Иван Ясенев](person:b)")
        self.assertEqual(t("[[Анна Дубняк|Анна]]"), "[Анна](person:b)")
        self.assertEqual(t("в паспорте «Иван Jasieniew»"), "в паспорте «Иван Jasieniew»")   # цитату не трогаем


if __name__ == "__main__":
    unittest.main()
