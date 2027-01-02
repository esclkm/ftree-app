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
                     "2026-12-24_Иван-Дубняк_Viber_1-Анна-Ясенева", "2026-05-04_сканер_снимок-9", "2026-05-04_сканер_Анна-Ясенева", "2026-05-04_101112_40001",
                     "2026-05-04_дед-Иван_снимок-01_исходник", "2026-05-04_Мама-сообщ-412", "Ясеневы_мамин-архив_2026-05-04_сообщ-412"):
            self.assertIsNone(by_name(name), name)

    def test_real_year_stays(self):
        for name, y in (("Анна-Ясенева_1965_присылка-Ивана-Дубняка_2026-12-26", 1965),
                        ("План-дома-1965_мамин-архив-2026-12-15", 1965),
                        ("Анна-Ясенева_1985-08-02_присылка-2026-11-28-архив-37", 1985)):
            self.assertEqual(by_name(name), y, name)

    def test_date_of_the_shot(self):
        for name, y in (("Анна-Ясенева_могила_2026-11-07", 2026), ("Анна-Ясенева_1985-08-02_у-реки", 1985),
                        ("Анна-Ясенева_семейный-архив_1985-08-02", 1985), ("Анна-Ясенева_фото-профиля-Viber_2026-12-21", 2026),
                        ("1985-08-02_Анна-Ясенева_снимок-3", 1985), ("2026-11-07_Анна-Ясенева_у-реки", 2026),
                        ("1827-10-16_брак_Иван_Дубняк_и_Анна_Ясенева", 1827), ("Анна-Ясенева_1960-е", 1965),
                        ("Анна-Ясенева_ателье_1960е-18", 1965), ("Анна-Ясенева_начало-1960-х", 1965), ("Анна-Ясенева_1970-80е", 1970)):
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

    def test_scanner_date_in_text(self):
        self.assertIsNone(by_row("Где и когда", "❓ где; второй отпечаток — № 3 из сканера (04.05.2026), сведён"))
        self.assertEqual(by_row("Где и когда", "1957; второй отпечаток — № 3 из сканера (04.05.2026)"), 1957)


class Range(unittest.TestCase):
    """Год снимка с запасом: «1930-е» — всё десятилетие."""

    def test_words(self):
        for text, want in (("1965", (1965, 1965)), ("1960-е", (1960, 1969)), ("1960е", (1960, 1969)), ("начало 1960-х", (1960, 1969)),
                           ("1970-80е", (1970, 1989)), ("1970-80-е", (1970, 1989)), ("1970–1980-е", (1970, 1989)),
                           ("1955–1957", (1955, 1957)), ("около 1983–1985", (1978, 1990)), ("ок. 1965", (1960, 1970)),
                           ("до 1965", (None, 1965)), ("не раньше 1965", (1965, None)), ("02.08.1985", (1985, 1985))):
            inf = {"caption": "", "rows": [("Когда", text)], "origin": ""}
            y = photo_info.year("Анна.jpg", inf)
            self.assertEqual(photo_info.year_range("Анна.jpg", y, inf), want, text)

    def test_joined_word_in_name(self):
        """«до1965» в имени файла — слитно, но это не сам 1965 год."""
        self.assertEqual(photo_info.year_range("Иван_до1965.jpg", 1965, NOTHING), (None, 1965))

    def test_date_in_name(self):
        self.assertEqual(photo_info.year_range("Анна_1985-08-02_у-реки.jpg", 1985, NOTHING), (1985, 1985))


if __name__ == "__main__":
    unittest.main()
