"""Логика семьи по датам (check_family_logic). Имена в тестах — вымышленные."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец, не живое (tests/sample_tree.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_family_logic as L  # noqa: E402


class ParentAge(unittest.TestCase):
    def test_normal(self):
        self.assertIsNone(L.parent_age_problem((1836, 1836), (1861, 1861), L.FATHER))

    def test_too_young_even_with_tolerance(self):
        self.assertIn("не больше", L.parent_age_problem((1850, 1850), (1860, 1860), L.FATHER))

    def test_tolerance_saves_rough_ages(self):
        # матери «51» по возрасту в документе — с допуском ±4 ещё допустимо
        self.assertIsNone(L.parent_age_problem((1820, 1820), (1871, 1871), L.MOTHER))

    def test_too_old_mother(self):
        self.assertIn("не меньше", L.parent_age_problem((1800, 1800), (1860, 1860), L.MOTHER))

    def test_unknown_dates_are_not_errors(self):
        self.assertIsNone(L.parent_age_problem((None, None), (1860, 1860), L.MOTHER))


class MotherByDates(unittest.TestCase):
    def test_single_wife_with_child_nearby(self):
        self.assertEqual(L.mother_candidate((1859, 1860), ["w1"], [("w1", (1861, 1861))]), "w1")

    def test_two_wives_no_guess(self):
        self.assertIsNone(L.mother_candidate((1859, 1860), ["w1", "w2"], [("w1", (1861, 1861))]))

    def test_children_too_far(self):
        self.assertIsNone(L.mother_candidate((1840, 1840), ["w1"], [("w1", (1861, 1861))]))


class Surname(unittest.TestCase):
    def test_inferred_needs_line(self):
        out = L.surname_problems({"surname_inferred": "Тестов — по отцу"}, "### Факты\n\n- **1900:** …", (1900, 1900))
        self.assertTrue(any("Фамилия" in m for _, m in out))

    def test_line_present(self):
        out = L.surname_problems({"surname_inferred": "Тестов — по отцу"}, "- **Фамилия:** в документах нет", (1900, 1900))
        self.assertEqual(out, [])

    def test_old_wife_by_husband(self):
        out = L.surname_problems({"surname_inferred": "Тестова — по мужу"}, "- **Фамилия:** …", (1870, 1870))
        self.assertTrue(any("по отцу" in m for _, m in out))

    def test_modern_wife_by_husband_ok(self):
        self.assertEqual(L.surname_problems({"surname_inferred": "Тестова — по мужу"}, "- **Фамилия:** …", (1950, 1950)), [])


if __name__ == "__main__":
    unittest.main()


class DeathBeforeBirth(unittest.TestCase):
    def test_father_may_die_before_posthumous_child(self):
        self.assertIsNone(L.death_before_birth((1860, 1860), (1861, 1861), "отец"))

    def test_child_long_after_mother_death(self):
        self.assertIn("умер", L.death_before_birth((1850, 1850), (1860, 1860), "мать"))

    def test_rough_age_tolerated(self):
        self.assertIsNone(L.death_before_birth((1860, 1860), (1863, 1863), "мать"))


class FatherByPatronymic(unittest.TestCase):
    index = L._patronymic_index(["Гордей"])

    def test_woman(self):
        self.assertEqual(L.father_by_patronymic("Мелания Акимова", "F", self.index), "Аким")

    def test_man_church_form(self):
        self.assertEqual(L.father_by_patronymic("Савва Иоаннов", "M", self.index), "Иван")

    def test_name_from_tree(self):
        self.assertEqual(L.father_by_patronymic("Анна Гордеева", "F", self.index), "Гордей")

    def test_real_surname_is_not_patronymic(self):
        self.assertIsNone(L.father_by_patronymic("Савва Ясенев", "M", self.index))


class LastAlive(unittest.TestCase):
    @staticmethod
    def fact(year, label, text=""):
        from types import SimpleNamespace
        return SimpleNamespace(date=SimpleNamespace(last_year=year), label=label, text=text)

    def test_latest_living_fact(self):
        fs = [self.fact(1850, "двор 3"), self.fact(1858, "двор 3"), self.fact(1860, "смерть")]
        self.assertEqual(L.last_alive_year(fs)[0], 1858)

    def test_own_birth_is_not_proof(self):
        self.assertEqual(L.last_alive_year([self.fact(1860, "рождение")], 1860), (None, None))


class MotherByWindow(unittest.TestCase):
    def test_single_wife_fertile_window(self):
        self.assertEqual(L.mother_candidate((1870, 1870), ["w1"], [], (1838, 1838)), "w1")

    def test_wife_too_old(self):
        self.assertIsNone(L.mother_candidate((1870, 1870), ["w1"], [], (1810, 1810)))


class Genitive(unittest.TestCase):
    def test_woman(self):
        self.assertEqual(L.genitive("Ирина Платонова", "F"), "Ирины Платоновой")

    def test_man(self):
        self.assertEqual(L.genitive("Савва Платонов", "M"), "Саввы Платонова")

    def test_soft(self):
        self.assertEqual(L.genitive("Феврония Назарова", "F"), "Февронии Назаровой")


class OpenDates(unittest.TestCase):
    def test_after_is_open_above(self):
        import dates
        self.assertEqual(L.years(dates.parse_card("AFT 1861")), (1861, None))
        self.assertIsNone(L.death_before_birth(L.years(dates.parse_card("AFT 1861")), (1870, 1870), "отец"))


class NameOnlyIsNotAlive(unittest.TestCase):
    def test_patronymic_mention_skipped(self):
        fs = [LastAlive.fact(1831, "двор 60"), LastAlive.fact(1868, "его сын записан «Пётр Мартынов»")]
        self.assertEqual(L.last_alive_year(fs)[0], 1831)


class AddToList(unittest.TestCase):
    def test_scalar_becomes_list(self):
        fm = 'name: X\nchildren: "[[A]]"\nsex: female'
        out = L._add_to_list(fm, "children", '"[[B]]"')
        self.assertEqual(out.count("children:"), 1)
        self.assertIn('  - "[[A]]"\n  - "[[B]]"', out)


class LifelineOpenDeath(unittest.TestCase):
    def test_after_is_not_a_death_year(self):
        import check_lifeline as C
        self.assertIsNone(C.death_year("AFT 1925"))
        self.assertEqual(C.death_year("1909-02-22"), 1909)


class SurnameLines(unittest.TestCase):
    def test_kind_wife_before_1900(self):
        self.assertEqual(L.surname_kind("Ковач — по мужу: [[Пётр Ковач]]", "F", True, True)[0], "old_wife")

    def test_old_by_father_is_for_human(self):
        self.assertIsNone(L.surname_kind("Ковач — по отцу: [[Пётр Ковач]]", "M", True, False))

    def test_unexplained_is_for_human(self):
        self.assertIsNone(L.surname_kind(True, "M", False, False))

    def test_married_daughter_kids_surname(self):
        line = L.surname_line("married_father", "Ковач", "Пётр Ковач", "[[S]]", "так в семейных источниках",
                              "Анна Лис", "Лис")
        self.assertIn("по мужу, вероятно, Лис", line)

    def test_old_by_children(self):
        self.assertTrue(L.is_old((None, None), (None, None), [1890]))
        self.assertFalse(L.is_old((1950, 1950), (None, None), [1980]))


class SpousesApart(unittest.TestCase):
    @staticmethod
    def life(born, died):
        import dates
        return tuple(L.years(dates.parse_card(d) if d else None) for d in (born, died))

    def check(self, a, b):
        """Порядок супругов не важен — ответ один и тот же."""
        out = L.spouses_apart(self.life(*a), self.life(*b))
        self.assertEqual(out, L.spouses_apart(self.life(*b), self.life(*a)))
        return out

    def test_born_after_other_died(self):
        self.assertIn("не жили в одно время", self.check(("1800", "1850"), ("1855", "1900")))

    def test_within_tolerance(self):
        self.assertIsNone(self.check(("1800", "1850"), ("1854", "1900")))

    def test_normal_couple(self):
        self.assertIsNone(self.check(("1800", "1850"), ("1805", "1870")))

    def test_no_dates(self):
        self.assertIsNone(self.check((None, None), ("1855", "1900")))
        self.assertIsNone(self.check(("1800", "1850"), (None, None)))

    def test_open_bounds(self):
        self.assertIsNone(self.check(("1800", "AFT 1850"), ("1900", None)))     # умер после 1850 — когда, неизвестно
        self.assertIsNone(self.check(("1800", "1850"), ("BEF 1900", None)))     # родилась до 1900 — может, и в 1810

    def test_known_side_of_open_date_counts(self):
        self.assertIsNotNone(self.check((None, "BEF 1850"), ("AFT 1860", None)))

    def test_range_uses_the_kindest_year(self):
        self.assertIsNone(self.check((None, "BET 1840 AND 1850"), ("BET 1854 AND 1870", None)))
        self.assertIsNotNone(self.check((None, "BET 1840 AND 1850"), ("BET 1855 AND 1870", None)))


class AncestorLoops(unittest.TestCase):
    def test_loop_once_with_chain(self):
        # «низ» ведёт в круг, но сам в него не входит; «а» и «в» — один круг, а не три
        loops = L.ancestor_loops({"низ": ["а"], "а": ["б"], "б": ["в", "м"], "в": ["а"], "м": []})
        self.assertEqual(loops, [["а", "б", "в"]])

    def test_own_parent(self):
        self.assertEqual(L.ancestor_loops({"а": ["а"]}), [["а"]])

    def test_two_separate_loops(self):
        self.assertEqual(L.ancestor_loops({"а": ["б"], "б": ["а"], "в": ["г"], "г": ["в"]}), [["а", "б"], ["в", "г"]])

    def test_ordinary_tree(self):
        self.assertEqual(L.ancestor_loops({"сын": ["отец", "мать"], "отец": ["дед"], "мать": [], "дед": []}), [])

    def test_common_ancestor_is_not_a_loop(self):
        # родители — двоюродные: до прадеда два пути, но круга нет
        self.assertEqual(L.ancestor_loops({"я": ["о", "м"], "о": ["д1"], "м": ["д2"], "д1": ["п"], "д2": ["п"], "п": []}), [])

    def test_parent_without_card(self):
        self.assertEqual(L.ancestor_loops({"а": ["нет карточки"]}), [])

    def test_deep_tree_without_recursion(self):
        n = 50_000
        self.assertEqual(L.ancestor_loops({i: [i + 1] for i in range(n)}), [])
        self.assertEqual(len(L.ancestor_loops({i: [(i + 1) % n] for i in range(n)})[0]), n)


class RunOnCards(unittest.TestCase):
    """Обе проверки — в общем прогоне по карточкам образца: ошибка доходит до списка ошибок (код выхода 1)."""

    def setUp(self):
        import cards
        self.tree = cards.load()

    def new_errors(self, change):
        before = L.run(self.tree)[0]
        change()
        return [e for e in L.run(self.tree)[0] if e not in before]

    def test_sample_is_clean(self):
        errors = L.run(self.tree)[0]
        self.assertFalse([e for e in errors if "собственный предок" in e or "в одно время" in e])

    def test_couple_reported_once(self):
        import dates
        P = self.tree.people
        p = next(p for p in P.values() if len(p.spouses) == 1 and P[p.spouses[0]].spouses == [p.id])
        s = P[p.spouses[0]]

        def change():
            p.born, p.died = dates.parse_card("1700"), dates.parse_card("1750")
            s.born, s.died = dates.parse_card("1800"), dates.parse_card("1850")
        found = [e for e in self.new_errors(change) if "в одно время" in e]
        self.assertEqual(len(found), 1)
        self.assertTrue(p.stem in found[0] and s.stem in found[0])

    def test_loop_reported_once_with_names(self):
        kid = next(p for p in self.tree.people.values()
                   if p.father and self.tree.people[p.father[0]].father)
        dad = self.tree.people[kid.father[0]]
        grandad = self.tree.people[dad.father[0]]
        found = [e for e in self.new_errors(lambda: grandad.father.append(kid.id)) if "собственный предок" in e]
        self.assertEqual(len(found), 1)
        for p in (kid, dad, grandad):
            self.assertIn(f"[[{p.stem}]]", found[0])
