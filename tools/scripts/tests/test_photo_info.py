"""Год снимка (photo_info.year): дата присылки и дата рассказа — не год съёмки. Имена вымышленные."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401 — первым: FTREE_ROOT = вымышленное дерево
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import photo_info  # noqa: E402

NOTHING = {"caption": "", "rows": [], "origin": ""}


def by_name(name):
    return photo_info.year(name + ".jpg", NOTHING)


def by_row(col, text):
    return photo_info.year("Анна-Ясенева_портрет.jpg", {"caption": "", "rows": [(col, text)], "origin": ""})


class YearInName(unittest.TestCase):
    def test_sent_date_is_not_a_year(self):
        for name in ("Анна-Ясенева_в-ателье_мамин-архив-2026-12-15", "Анна-Ясенева_присылка-Ивана-Дубняка_2026-12-23-3",
                     "Анна-Ясенева_присылка-Ивана-Дубняка_2026-12-23", "Анна-Ясенева_присылка-2026-11-28-архив-37",
                     "2026-12-24_Иван-Дубняк_Viber_1-Анна-Ясенева"):
            self.assertIsNone(by_name(name), name)

    def test_real_year_stays(self):
        for name, y in (("Анна-Ясенева_1965_присылка-Ивана-Дубняка_2026-12-26", 1965),
                        ("План-дома-1965_мамин-архив-2026-12-15", 1965),
                        ("Анна-Ясенева_1985-08-02_присылка-2026-11-28-архив-37", 1985)):
            self.assertEqual(by_name(name), y, name)

    def test_date_of_the_shot(self):
        for name, y in (("Анна-Ясенева_могила_2026-11-07", 2026), ("Анна-Ясенева_1985-08-02_у-реки", 1985),
                        ("Анна-Ясенева_семейный-архив_1985-08-02", 1985), ("Анна-Ясенева_фото-профиля-Viber_2026-12-21", 2026),
                        ("1827-10-16_брак_Иван_Дубняк_и_Анна_Ясенева", 1827), ("Анна-Ясенева_1960-е", 1965)):
            self.assertEqual(by_name(name), y, name)


class YearInInventory(unittest.TestCase):
    def test_reference_to_another_message(self):
        self.assertEqual(by_row("Где и когда", "Двор: тот же забор, что на присылка-2026-11-28-архив-37 и архив-07; около 1965"), 1965)
        self.assertIsNone(by_row("Где и когда", "Двор: тот же забор, что на присылка-2026-11-28-архив-37"))

    def test_day_of_the_story(self):
        self.assertEqual(by_row("Где и когда", "У хаты, со слов Анны 26.12.2026; около зимы 1984/85"), 1984)
        self.assertIsNone(by_row("Подпись", "портрет"))
        self.assertIsNone(photo_info.year("x.jpg", {"caption": "портрет. Подтвердил Иван 25.09.2026.", "rows": [], "origin": ""}))

    def test_rough_year(self):
        for name, rough in (("Иван_1965.jpg", False), ("Иван_1965-08-02_двор.jpg", False), ("Иван_1960-е.jpg", True), ("Иван_1970-80е.jpg", True),
                            ("Иван_ок1965.jpg", True), ("Иван_ок. 1965.jpg", True)):
            y = photo_info.year(name, {})
            self.assertEqual((y is not None, photo_info.year_is_rough(name, y, {})), (True, rough), name)
        self.assertFalse(photo_info.year_is_rough("Иван.jpg", None, {}))

    def test_inventory_beats_sent_date(self):
        inf = {"caption": "", "rows": [("Где и когда", "Вербичи, 1957")], "origin": ""}
        self.assertEqual(photo_info.year("Анна-Ясенева_мамин-архив-2026-12-15.jpg", inf), 1957)


if __name__ == "__main__":
    unittest.main()
