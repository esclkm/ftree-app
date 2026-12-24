"""«Ближайшие даты» (site_data/family_dates.py → data/dates.json): что попадает в файл, а что нет. Люди вымышленные."""
import datetime
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401 — первым: FTREE_ROOT = вымышленное дерево
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cards  # noqa: E402
import dates  # noqa: E402
from cards.model import Fact, Person, Source, SourceRef, Tree  # noqa: E402
from site_data import export, family_dates  # noqa: E402
from site_data.life import lifespan  # noqa: E402

YEAR = datetime.date.today().year


SOURCES = {k: Source(k, k, k, "other_tree", "custom", fm=fm) for k, fm in (("ours", {"our_tree": True}), ("theirs", {}))}


def fact(label, text="", sure="normal", date=None, source=None):
    return Fact(1, text, [SourceRef(source)] if source else [], sure, "family", dates.parse_card(date) if date else None, label)


def person(pid, born=None, died=None, spouses=(), facts=()):
    fm = {k: v for k, v in (("born", born), ("died", died)) if v}
    return Person(pid, pid, pid, "M", dates.parse_card(born), dates.parse_card(died), None, None, [], [], list(spouses), [], [],
                  list(facts), fm)


def collect(*people, events=(), divorces=None):
    tree = Tree({p.id: p for p in people}, {}, SOURCES, list(events), divorces or {}, [])
    return family_dates.collect(tree, {p.id: lifespan(p.fm.get("born"), p.fm.get("died")) for p in people})


def one(**kw):
    got = collect(person("a", **kw))["people"]
    return got[0] if got else None


class Days(unittest.TestCase):
    def test_exact_only(self):
        self.assertEqual(one(born="1980-05-12"), {"id": "a", "born": "1980-05-12", "living": True})
        for loose in ("1980", "1980-05", "ABT 1980-05-12", "BEF 1980-05-12", "BET 1980-05-12 AND 1980-05-14"):
            self.assertIsNone(one(born=loose), loose)

    def test_not_living(self):
        self.assertFalse(one(born="1980-05-12", died="2001")["living"])           # год смерти без дня
        self.assertFalse(one(born=f"{YEAR - 130}-05-12")["living"])                # смерти в карточке нет, но 130 лет не живут
        self.assertFalse(one(born=f"{YEAR - 105}-05-12")["living"])                # на сайте у такого «1921–?»

    def test_low_confidence(self):
        for f in (fact("рождение", date="1980-05-12", sure="low"), fact("рождение", "12.05.1980, Вербичи", "low"),
                  fact("рождение", "12 мая 1980", "low"), fact("рождение", "1980", "low")):
            self.assertIsNone(one(born="1980-05-12", facts=[f]), f)
        # чужое дерево — нет; наше, которое ведёт семья, — да
        for source, seen in (("theirs", False), ("ours", True)):
            self.assertEqual(bool(one(born="1980-05-12", facts=[fact("рождение", date="1980-05-12", sure="low", source=source)])), seen)
        # второй факт о том же дне — уверенный; или о другом событии день просто упомянут
        self.assertTrue(one(born="1980-05-12", facts=[fact("рождение", date="1980-05-12", sure="low"), fact("", "родился 12.05.1980")]))
        self.assertTrue(one(born="1980-05-12", facts=[fact("датировка снимка", "не раньше 12.05.1980", "low")]))
        # рождение сомнительно, смерть — нет
        self.assertEqual(one(born="1930-05-12", died="2001-02-03", facts=[fact("рождение", date="1930-05-12", sure="low")]),
                         {"id": "a", "died": "2001-02-03", "living": False})


class Weddings(unittest.TestCase):
    WED = fact("брак", date="2005-07-01")
    EVENT = {"event_type": "marriage", "date": "2005-07-01", "persons": ["[[a]]", "[[b]]"]}

    def pair(self, a=None, b=None, events=(), divorces=None, facts=(WED,)):
        return collect(person("a", **{"born": "1980-05-12", **(a or {})}, spouses=["b"], facts=facts),
                       person("b", **{"born": "1981-05-12", **(b or {})}, spouses=["a"], facts=facts),
                       events=events, divorces=divorces)["weddings"]

    def test_one_row(self):
        row = [{"a": "a", "b": "b", "date": "2005-07-01"}]
        self.assertEqual(self.pair(), row)
        self.assertEqual(self.pair(events=[self.EVENT]), row)

    def test_divorced(self):
        for year in (2010, None):
            self.assertEqual(self.pair(divorces={frozenset("ab"): year}), [])

    def test_widow(self):
        self.assertEqual(self.pair(b={"died": "2020"}), [])
        self.assertEqual(self.pair(a={"born": None}, b={"born": None}), [{"a": "a", "b": "b", "date": "2005-07-01"}])
        old = (fact("брак", date=f"{YEAR - 105}-07-01"),)
        self.assertEqual(self.pair(a={"born": None}, b={"born": None}, facts=old), [])

    def test_doubtful_or_unseen(self):
        self.assertEqual(self.pair(facts=(fact("брак", date="2005-07-01", sure="low"),)), [])
        self.assertEqual(self.pair(facts=(fact("брак", date="2005-07"),)), [])
        # день есть только в карточке события: на странице человека его нет — нет и здесь
        self.assertEqual(self.pair(facts=(), events=[self.EVENT]), [])


class SampleSite(unittest.TestCase):
    def test_nothing_new(self):
        """Каждый день из dates.json уже есть в файле этого человека: блок ничего не открывает сверх страницы."""
        tree = cards.load()
        self.assertEqual(export.Export(tree).files()["dates.json"]["people"], [])  # всё из чужого дерева, уверенность низкая
        for p in tree.people.values():
            for f in p.facts:
                f.confidence = "normal"
        files = export.Export(tree).files()
        got = files["dates.json"]
        self.assertGreater(len(got["people"]), 3)
        for p in got["people"]:
            page = files[f"people/{p['id']}.json"]
            for k in ("born", "died"):
                if k in p:
                    self.assertEqual(page[k]["date"]["value"], p[k])
        for w in got["weddings"]:
            pages = json.dumps([files[f"people/{w[k]}.json"] for k in "ab"], ensure_ascii=False)
            self.assertRegex(pages, family_dates._written(dates.parse_card(w["date"]).a).pattern)
        self.assertFalse(re.search(r"ABT|BET|BEF", json.dumps(got)))


if __name__ == "__main__":
    unittest.main()
