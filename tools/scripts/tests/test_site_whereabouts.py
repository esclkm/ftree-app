"""«Кто где был» (site_data/whereabouts.py): места по годам, что считать переездом, а что нет. Люди и места вымышленные."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401 — первым: FTREE_ROOT = вымышленное дерево
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dates  # noqa: E402
from cards.model import Person, Place, Tree  # noqa: E402
from site_data.time_machine import _late  # noqa: E402
from site_data.whereabouts import Whereabouts, kind_of, steps  # noqa: E402

card = dates.parse_card
PLACES = [("land", "Залесье", "country", None), ("ver", "Вербичи", "village", "land"), ("dub", "Заречинск", "town", "land"),
          ("mill", "Мельники", "village", "dub"), ("house", "Заречинск — дом у реки", "house", "dub"), ("port", "Заморск", "city", None)]


def link(*ids):
    names = {i: n for i, n, *_ in PLACES}
    return " → ".join(f"[{names[i]}](place:{i})" for i in ids)


class Where(unittest.TestCase):
    def of(self, *lines, events=(), born=None, died=None, kid=None, sex="F"):
        """Человек «a» (родился в Вербичах, если дан born; ребёнок kid = (год, место)) → (places, moves)."""
        def person(pid, b, d, spot, s):
            return Person(pid, pid, pid, s, card(b), card(d), spot, None, [], [], [], [], [], [], {})
        people = {"a": person("a", born, died, "ver" if born else None, sex)}
        if kid:
            people["kid"] = person("kid", kid[0], None, kid[1], "M")
            people["a"].children.append("kid")
        places = {i: Place(i, n, n, t, True, [], up, None, []) for i, n, t, up in PLACES}
        rows = [{"event_type": t, "date": d, "place": f"[[{places[i].stem}]]", "persons": ["[[a]]"]} for t, d, i in events]
        tree = Tree(people, places, {}, rows, {}, [])
        return Whereabouts(tree).of(people["a"], [(dates.parse_ru(d), where, text) for d, where, text in lines], _late)

    def moves(self, *lines, **more):
        return [(m["from"], m.get("to"), m["a"].get("place", m["a"].get("name")), m["b"].get("place", m["b"].get("name")), m["kind"])
                for m in self.of(*lines, **more)[1]]

    def test_repeated_place_is_one_record_and_no_move(self):
        places, moves = self.of(("1930", link("ver"), "Родилась дочь"), events=[("residence", "FROM 1925 TO 1940", "ver")], born="1900", kid=("1932", "ver"))
        self.assertEqual([(p["from"], p.get("to"), p["place"]) for p in places], [(1900, None, "ver"), (1925, 1940, "ver")])
        self.assertEqual(moves, [])

    def test_words_tell_a_move_from_a_trip(self):
        self.assertEqual(self.moves(("1928", link("ver", "dub"), "Семья переехала к брату")), [(1928, None, "ver", "dub", "move")])
        self.assertEqual(self.moves(("1928", link("ver", "dub"), "Призван, служил в полку")), [(1928, None, "ver", "dub", "temp")])
        self.assertEqual(self.moves(("1928", link("dub", "ver"), "Вернулся домой")), [(1928, None, "dub", "ver", "back")])

    def test_no_words_no_guess(self):
        """Путь записан, а какой он, не сказано: вида нет. Уехал учиться — насовсем или нет, тоже не сказано."""
        for text in ("Провёл тяжёлый поезд", "Поступил в институт", "Уезжает учиться", "Остановились у брата по дороге"):
            places, moves = self.of(("1939", link("ver", "dub"), text))
            self.assertEqual(moves, [{"from": 1939, "a": {"place": "ver"}, "b": {"place": "dub"}, "basis": "line"}], text)
        self.assertEqual({(p["place"], p["kind"]) for p in places}, {("ver", "was"), ("dub", "was")})

    def test_quoted_words_do_not_count(self):
        self.assertIsNone(kind_of("Вышла замуж «ещё до того, как он вернулся» (потом переехала)"))
        self.assertIsNone(kind_of("Вышла замуж до его возвращения"))

    def test_there_and_back(self):
        self.assertEqual(self.moves(("1956", link("ver", "port", "ver"), "Восемь месяцев на стройке")),
                         [(1956, None, "ver", "port", "temp"), (1956, None, "port", "ver", "back")])

    def test_same_year_keeps_the_order_of_the_lifeline(self):
        self.assertEqual([m[3] for m in self.moves(("1944", link("port", "ver"), "Семья переехала"), ("1944", link("ver", "dub"), "Семья переехала"))], ["ver", "dub"])

    def test_return_is_the_last_step(self):
        """«Заморск → Вербичи → Заречинск, вернулись»: вернулись в последнее место, а Вербичи — по дороге."""
        self.assertEqual([m.get("kind") for m in self.of(("1944", link("port", "ver", "dub"), "Семья вернулась домой"))[1]], [None, "back"])

    def test_recorded_home_starts_a_move(self):
        self.assertEqual(self.moves(events=[("residence", "FROM 1905 TO 1950", "dub")], born="1900"), [(1905, None, "ver", "dub", "move")])

    def test_move_without_words_is_confirmed_by_the_home(self):
        self.assertEqual(self.moves(("1928", link("ver", "dub"), "С семьёй — на станцию"), events=[("residence", "FROM 1928 TO 1950", "dub")]),
                         [(1928, None, "ver", "dub", "move")])

    def test_camp_is_a_trip_and_a_long_home_is_a_move(self):
        def kinds(text, years):
            places, moves = self.of(("1942", link("ver", "dub"), text), events=[("residence", years, "dub")])
            return [m["kind"] for m in moves], [p["kind"] for p in places if p["place"] == "dub"]
        self.assertEqual(kinds("Семью высылают в лагерь", "FROM 1942 TO 1944"), (["temp"], ["temp"]))
        self.assertEqual(kinds("Эвакуация", "FROM 1942 TO 1960"), (["move"], ["home"]))
        self.assertEqual(kinds("Поступил в училище", "FROM 1942 TO 1944"), (["move"], ["home"]))

    def test_order_unclear_no_move(self):
        home = [("residence", "FROM 1935 TO 1950", "dub")]
        self.assertEqual(self.moves(events=home, born="1900"), [])   # между 1900 и 1935 — неизвестно что
        self.assertEqual(self.moves(events=[*home, ("custom", "1933", "port")], born="1928"), [])   # приехал из Заморска или из Вербичей?

    def test_child_or_a_paper_elsewhere_is_not_a_move(self):
        places, moves = self.of(events=[("residence", "1910", "dub")], born="1900", kid=("1925", "port"))
        self.assertEqual(moves, [])
        self.assertEqual([p["place"] for p in places], ["ver", "dub", "port"])

    def test_child_says_less_about_the_father(self):
        self.assertTrue(self.of(kid=("1925", "port"), sex="M")[0][0]["unsure"])
        self.assertNotIn("unsure", self.of(kid=("1925", "port"))[0][0])

    def test_house_belongs_to_its_town(self):
        places, moves = self.of(("1930", link("dub"), "Построил дом"), events=[("residence", "FROM 1930 TO 1940", "house")])
        self.assertEqual([(p["place"], p.get("at")) for p in places], [("dub", "house")])
        self.assertEqual(moves, [])

    def test_village_near_a_town_is_another_place(self):
        """Деревня записана внутри города — но это другое место; страна и город в ней — одно."""
        self.assertEqual(self.moves(("1944", link("dub", "mill"), "Переехали")), [(1944, None, "dub", "mill", "move")])
        self.assertEqual(self.moves(("1944", link("land", "dub"), "Переехали")), [])

    def test_place_without_a_card_is_a_word(self):
        self.assertEqual(steps("[Вербичи](place:ver)? → Лесоград, Речица"),
                         [[({"place": "ver"}, True)], [({"name": "Лесоград"}, False), ({"name": "Речица"}, False)]])
        self.assertEqual(self.moves(("1914", f"{link('ver')} → Лесоград", "Призван в армию")), [(1914, None, "ver", "Лесоград", "temp")])

    def test_only_years_that_say_when(self):
        self.assertEqual(self.of(("до 1941", link("dub"), "Работала"), ("после 1945", link("dub"), "Работала"),
                                 ("между 1900 и 1930", link("ver", "dub"), "Переехала")), ([], []))

    def test_move_somewhere_between(self):
        self.assertEqual(self.moves(("1941 – 1943", link("ver", "dub"), "Жил у бабушки, потом переехал к отцу")), [(1941, 1943, "ver", "dub", "move")])

    def test_not_after_death(self):
        places, moves = self.of(("1950", link("ver", "dub"), "Семья переехала"), events=[("residence", "FROM 1925 TO 1960", "ver")], died="1940")
        self.assertEqual((places, moves), ([{"from": 1925, "to": 1940, "place": "ver", "kind": "home", "basis": "ev_residence"}], []))

    def test_work_at_home_is_not_a_trip(self):
        self.assertEqual({p["kind"] for p in self.of(events=[("occupation", "1920", "ver"), ("education", "1910", "ver")], born="1900")[0]}, {"home", "was"})


if __name__ == "__main__":
    unittest.main()
