"""Дома (cards/houses.py) и открытый адрес дома (site_data/privacy.py, address_public) на выдуманном дереве."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец, не живое (tests/sample_tree.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from site_data.export import Export  # noqa: E402
from site_data.privacy import Privacy  # noqa: E402
import tempfile  # noqa: E402
import cards  # noqa: E402
from test_cards import write  # noqa: E402


def fact_tree(places_extra=None):
    """Дерево: одна деревня и один человек, плюс дома из places_extra (своё, чтобы не зависеть от чужих имён)."""
    root = Path(tempfile.mkdtemp())
    write(root / "sources", "Аудио 04 — дед Прокоп", """
        cr_type: source
        cr_id: src-001-aaa-001
        title: "Аудио 04 — дед Прокоп"
        origin: "семья"
        """)
    write(root / "places", "Вербичи", """
        cr_type: place
        cr_id: plc-001-aaa-001
        name: Вербичи
        place_type: village
        """, "## Государства по годам\n\n- до 1915 — Российская империя\n- 1921–1939 — **Польша** (II Речь Посполитая)\n"
             "- 1939–1991 — СССР (БССР); 1941–1944 — немецкая оккупация; фронт прошёл дважды\n- с 1991 — Беларусь\n")
    for name, (fm, body) in (places_extra or {}).items():
        write(root / "places", name, fm, body)
    write(root / "people", "Прокоп", """
        cr_id: ppl-001-aaa-001
        name: Прокоп
        sex: male
        born: 1902
        birth_place: "[[Вербичи]]"
        sources:
          - "[[Аудио 04 — дед Прокоп]]"
        """)
    (root / "events").mkdir()
    return cards.load(root)

HOUSE = ("""
    cr_type: place
    cr_id: hse-001-aaa-001
    name: Вербичи — хата Прокопа
    place_type: house
    house_kind: hut
    parent_place: "[[Вербичи]]"
    gone: BET 1941 AND 1943
    """, "## О месте\n\nХата.\n")


def with_event(events, title, persons, date):
    """Событие «место жительства» в этом доме."""
    events.mkdir(parents=True, exist_ok=True)
    ps = "".join(f'\n  - "[[{p}]]"' for p in persons)
    (events / f"{title}.md").write_text(f"---\ncr_type: event\ncr_id: evt-{len(list(events.glob('*.md'))):03}-aaa-001\nevent_type: residence\ndate: {date}\n"
                                        f'persons:{ps}\nplace: "[[Вербичи — хата Прокопа]]"\n---\n', encoding="utf-8")


def house_tree(extra="", lived=()):
    """Дом в Вербичах: extra — его годы («built: 1925; gone: 1935»), lived — даты, когда в нём жили."""
    fm = HOUSE[0].replace("    gone: BET 1941 AND 1943\n", "".join(f"    {x}\n" for x in extra.split("; ") if x))
    t = fact_tree(places_extra={"Вербичи — хата Прокопа": (fm, "")})
    root = Path(t.places["hse-001-aaa-001"].card).parents[1]
    for i, date in enumerate(lived):
        with_event(root / "events", f"Жил {i}", ["Прокоп"], date)
    t = cards.load(root)
    if t.errors:
        raise AssertionError(t.errors)
    return t


class Houses(unittest.TestCase):
    def test_house_without_residents_warns(self):
        t = fact_tree(places_extra={"Вербичи — хата Прокопа": HOUSE})
        self.assertEqual(t.errors, [])
        h = t.places["hse-001-aaa-001"]
        self.assertEqual(h.house["kind"], "hut")
        self.assertEqual(h.house["gone"].ru(), "между 1941 и 1943")
        self.assertIn("никто не жил", " ".join(p.message for p in t.problems if p.level == "warning"))

    def test_residents_from_events(self):
        t = fact_tree(places_extra={"Вербичи — хата Прокопа": HOUSE})
        root = Path(t.places["hse-001-aaa-001"].card).parents[1]  # карточка лежит в <дерево>/places/
        with_event(root / "events", "Жил в хате", ["Прокоп"], "FROM 1920 TO 1941")
        t = cards.load(root)
        rs = t.residents["hse-001-aaa-001"]
        self.assertEqual([(r.person, r.date.ru(), r.what) for r in rs], [("ppl-001-aaa-001", "1920–1941", "ev_residence")])
        self.assertFalse([p for p in t.problems if "никто не жил" in p.message])

    def test_bad_kind_and_no_parent(self):
        fm = HOUSE[0].replace("house_kind: hut", "house_kind: castle").replace('    parent_place: "[[Вербичи]]"\n', "")
        t = fact_tree(places_extra={"Вербичи — хата Прокопа": (fm, "")})
        msgs = " ".join(p.message for p in t.errors)
        self.assertIn("castle", msgs)
        self.assertIn("parent_place", msgs)


class HouseLived(unittest.TestCase):
    """Когда в доме жили наши — одинаково на странице дома и в списке домов на карте."""

    def lived(self, *dates, extra=""):
        t = house_tree(extra, dates)
        e, pl = Export(t), t.places["hse-001-aaa-001"]
        keys = ("from", "to", "from_after")
        page, entry = ({k: h[k] for k in keys if k in h} for h in (e.house(pl), e.house_entry(pl)))
        self.assertEqual(page, entry)
        return page

    def test_open_and_closed(self):
        self.assertEqual(self.lived("FROM 1958", "BET 1957 AND 1965"), {"from": 1957})
        self.assertEqual(self.lived("AFT 1960", "BET 1957 AND 1965"), {"from": 1957})

    def test_only_closed(self):
        self.assertEqual(self.lived("FROM 1958 TO 1960", "BET 1957 AND 1965"), {"from": 1957, "to": 1965})
        self.assertEqual(self.lived("BEF 1943"), {"to": 1943})
        self.assertEqual(self.lived("TO 1950"), {"to": 1950})

    def test_open_ends_when_house_is_gone(self):
        self.assertEqual(self.lived("FROM 1920", extra="gone: 1943"), {"from": 1920, "to": 1943})
        self.assertEqual(self.lived("FROM 1920", extra="gone: BET 1941 AND 1943"), {"from": 1920, "to": 1943})
        self.assertEqual(self.lived("FROM 1920", extra="gone: AFT 1943"), {"from": 1920})

    def test_one_year(self):
        self.assertEqual(self.lived("1985"), {"from": 1985, "to": 1985})
        self.assertEqual(self.lived("FROM 1985"), {"from": 1985})

    def test_after_is_not_exact_start(self):
        self.assertEqual(self.lived("AFT 1944"), {"from": 1944, "from_after": True})
        self.assertEqual(self.lived("AFT 1944", "FROM 1950 TO 1960"), {"from": 1944, "from_after": True})
        self.assertEqual(self.lived("AFT 1944", "FROM 1945 TO 1960"), {"from": 1945}, "точный год — сразу после")


class HouseStates(unittest.TestCase):
    """У дома — государства города только за годы, когда дом стоял."""
    ALL = ["до 1915", "1921–1939", "1939–1991", "1941–1944", "с 1991"]

    def shown(self, extra="", lived=(), place="hse-001-aaa-001"):
        t = house_tree(extra, lived)
        self.rows = Export(t).place(t.places[place]).get("states", [])
        return [s["date"]["ru"] for s in self.rows]

    def main(self):
        return [s["date"]["ru"] for s in self.rows if s.get("main")]

    def test_built_after_war(self):
        self.assertEqual(self.shown("built: 1958"), ["1958–1991", "с 1991"])
        self.assertEqual(self.main(), [], "главная эпоха отброшена — другая жирной не стала")

    def test_gone_before_1939(self):
        self.assertEqual(self.shown("built: 1925; gone: 1935"), ["1925–1935"])
        self.assertEqual(self.main(), ["1925–1935"])
        self.assertEqual(self.shown("gone: BEF 1939"), ["до 1915", "1921–1938"])
        self.assertEqual(self.shown("gone: 1905"), ["по 1905"])

    def test_vague_dates_keep_the_doubtful(self):
        self.assertEqual(self.shown("built: BET 1956 AND 1957"), ["1956–1991", "с 1991"])
        self.assertEqual(self.shown("built: ABT 1941"), ["1939", "1941–1991", "1941–1944", "с 1991"])
        self.assertEqual(self.shown("built: ABT 1945"), ["1944", "1945–1991", "с 1991"], "по порядку лет")
        self.assertEqual(self.shown("built: ABT 1971"), ["1971–1991", "с 1991"])
        self.assertEqual(self.shown("built: BEF 1950"), self.ALL)
        self.assertEqual(self.shown("built: AFT 1945"), ["1945–1991", "с 1991"])
        self.assertEqual(self.shown("gone: AFT 1945"), self.ALL)
        self.assertEqual(self.shown("gone: BET 1941 AND 1943"), ["до 1915", "1921–1939", "1939–1943", "1941–1943"])

    def test_no_built_uses_first_year_lived(self):
        self.assertEqual(self.shown(lived=["FROM 1960 TO 1970", "1955"]), ["1955–1991", "с 1991"])
        self.assertEqual(self.shown(lived=["1955", "BEF 1930"]), self.ALL, "жил и раньше, с какого года — неизвестно")
        self.assertEqual(self.shown(lived=["BEF 1960"]), self.ALL)
        self.assertEqual(self.shown(), self.ALL)

    def test_built_wins_over_residents(self):
        self.assertEqual(self.shown("built: 1950", lived=["1960"]), ["1950–1991", "с 1991"])

    def test_one_period_left(self):
        self.assertEqual(self.shown("built: 1995"), ["с 1995"])

    def test_village_is_the_same(self):
        self.assertEqual(self.shown("built: 1958", place="plc-001-aaa-001"), self.ALL)
        self.assertEqual(self.main(), ["1921–1939"])


class PublicAddress(unittest.TestCase):
    def test_only_the_open_house_keeps_its_number(self):
        p = Privacy(["Гродно — Луговая, 5", "Лесогорск — Садовая, 12"], ["Гродно — Луговая, 5"])
        self.assertEqual(p.text("умерла дома, на Луговой, 5, на кухне"), "умерла дома, на Луговой, 5, на кухне")
        self.assertEqual(p.text("г. Гродно, ул. Луговая, 5"), "г. Гродно, ул. Луговая, 5")
        self.assertEqual(p.text("соседи с Луговой, 12"), "соседи с Луговой")
        self.assertEqual(p.text("на Садовой, 12-34"), "на Садовой")

    def test_closed_by_default(self):
        p = Privacy(["Гродно — Луговая, 5"])
        self.assertEqual(p.text("на Луговой, 5"), "на Луговой")


if __name__ == "__main__":
    unittest.main()
