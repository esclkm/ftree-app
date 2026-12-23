"""Профили в соцсетях (site_data/profiles.py): только взрослые, только подтверждённые, только своим.

Вымышленное дерево: у людей в «Контактах (не публикуются)» — вымышленные аккаунты. Выгрузка (site_export.py), сборка
(site.mjs) и настоящая проверка входа (_middleware.js) — как на сайте. Главное: имени аккаунта нет ни в одном открытом
файле, а закрытый не отдаётся ни посетителю, ни вошедшему по общему паролю. Кому отдаётся — test_site_google.py.
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402 — первым: FTREE_ROOT = вымышленное дерево
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dates  # noqa: E402
from site_data import profiles  # noqa: E402
from test_site_build import SITE_MJS, WEB, node  # noqa: E402
from test_site_video import VISIT  # noqa: E402

TOOLS = Path(__file__).resolve().parents[2]
TODAY = datetime.date(2026, 12, 23)


def row(address, sure="высокая", note="в друзьях у сестры", label="Ссылка"):
    return f"- **{label}:** {address} — {note} — *источник: [[Интернет-находки]], Facebook, просмотрено 05.10.2026 · уверенность: {sure}*\n"


def contacts(*rows):
    return "\n### Контакты (не публикуются)\n\n" + "".join(rows)


class Age(unittest.TestCase):
    def group(self, born):
        return profiles.age_group(dates.parse_card(born), TODAY)

    def test_17_18_unknown(self):
        for born, want in {
            "2008-12-23": "adult",        # 18 исполнилось сегодня
            "2008-12-24": "minor",        # завтра — ещё 17
            "2009-06-01": "minor", "2015": "minor", "BET 2010 AND 2012": "minor",
            "2007": "adult", "2008-11": "adult",
            "2008": "unknown", "2008-12": "unknown",  # день рождения мог ещё не наступить
            "BET 1980 AND 2000": "adult", "BET 2006 AND 2010": "unknown",
            "ABT 2002": "adult", "ABT 2005": "unknown",  # «около» — плюс-минус 5 лет
            "BEF 1990": "adult", "AFT 1990": "unknown", None: "unknown",
        }.items():
            self.assertEqual(self.group(born), want, born)

    def test_leap_day(self):
        self.assertEqual(profiles.age_group(dates.parse_card("2008-02-29"), datetime.date(2026, 2, 28)), "minor")
        self.assertEqual(profiles.age_group(dates.parse_card("2008-02-29"), datetime.date(2026, 3, 1)), "adult")


class Address(unittest.TestCase):
    def test_profile(self):
        for address, want in {
            "https://www.instagram.com/anna.yasenev/": ("instagram", "anna.yasenev"),
            "instagram.com/_anna_?igsh=abc": ("instagram", "_anna_"),
            "https://www.facebook.com/anna.yasenev": ("facebook", "anna.yasenev"),
            "https://m.facebook.com/profile.php?id=10000000000001&sk=about": ("facebook", "profile.php?id=10000000000001"),
        }.items():
            self.assertEqual(profiles.account(address), want, address)

    def test_not_profile(self):
        for address in ("https://www.instagram.com/p/AbCdEf/", "https://www.instagram.com/anna/p/AbCdEf/", "https://www.instagram.com/reel/x",
                        "https://www.instagram.com/stories/anna/1", "https://www.instagram.com/", "https://www.instagram.com/explore",
                        "https://www.facebook.com/groups/123456", "https://www.facebook.com/profile.php", "https://www.facebook.com/photo.php?fbid=1",
                        "https://instagram.com.evil.example/anna", "https://evil.example/instagram.com/anna", "javascript:instagram.com/anna",
                        'https://www.instagram.com/an"onload=x', "https://www.linkedin.com/in/anna"):
            self.assertIsNone(profiles.account(address), address)

    def test_only_confirmed(self):
        body = contacts(row("https://www.instagram.com/first_one/"), row("https://www.instagram.com/low_one/", "низкая"),
                        row("https://www.instagram.com/maybe_one/", note="кандидат: совпало имя"),
                        row("https://www.instagram.com/other_one/", label="Не она"), row("https://www.facebook.com/groups/1234567"))
        self.assertEqual(profiles.accounts(body), ({"instagram": ["first_one"]}, 3))


@unittest.skipUnless(node() and (WEB / "node_modules").exists(), "нет Node или web/node_modules (npm ci в web/)")
class Site(unittest.TestCase):
    """Кому что вписали: взрослый — оба профиля; остальные на сайт не идут."""
    NAMES = {"adult": "zz_adult.acc", "adult_fb": "zz.adult.fb", "teen": "zz_teen_acc", "unknown": "zz_unknown_acc",
             "low": "zz_low_acc", "bare": "zz_bare_acc"}

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="ftree-profiles-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        root, cls.out, cls.site = sample_tree._build().resolve(), cls.tmp / "export", cls.tmp / "site"
        n, cards = cls.NAMES, {}
        for card in sorted((root / "3_research" / "tree" / "people").glob("*.md")):
            text = card.read_text(encoding="utf-8")
            if re.search(r"^died:.*\d", text, re.M) or not re.search(r"^born: *\S", text, re.M):
                continue
            cards[card] = text
        year = datetime.date.today().year
        plan = [("adult", "1980-05-01", [row(f"https://www.instagram.com/{n['adult']}/", note=f"подписан `{n['bare']}`"),
                                         row(f"https://www.facebook.com/{n['adult_fb']}")]),
                ("teen", f"{year - 10}-01-01", [row(f"https://www.instagram.com/{n['teen']}/")]),
                ("unknown", None, [row(f"https://www.instagram.com/{n['unknown']}/")]),
                ("low", "1981", [row(f"https://www.instagram.com/{n['low']}/", "низкая")])]
        assert len(cards) >= len(plan), len(cards)
        cls.ids = {}
        for (who, born, rows), (card, text) in zip(plan, cards.items()):
            text = re.sub(r"^born:.*$", f"born: {born or ''}", text, count=1, flags=re.M)
            # имена аккаунтов — ещё и словом в открытом тексте: их сайт обязан спрятать сам
            if who == "adult":
                text = re.sub(r"^occupation:.*\n", "", text, flags=re.M).replace(
                    "---\n", f"---\noccupation: \"фотограф, снимки — {n['adult']} и {n['bare']}\"\n", 1)
            assert text.count("\n## Источники") == 1, card
            card.write_text(text.replace("\n## Источники", contacts(*rows) + "\n## Источники"), encoding="utf-8")
            cls.ids[who] = re.search(r"^cr_id: *\"?([\w-]+)", text, re.M)[1]
        env = {k: v for k, v in os.environ.items() if not k.startswith("FTREE_")}
        env.update(FTREE_ROOT=str(root), FTREE_ENV_FILE=str(root.parent / "no-env"), FTREE_SITE_EXPORT=str(cls.out),
                   PATH=str(Path(node()).parent) + os.pathsep + env.get("PATH", ""))
        r = subprocess.run([str(TOOLS / "py"), str(TOOLS / "scripts" / "site_export.py")], cwd=root, env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
        cls.log, cls.env = r.stdout, env
        r = cls.build(cls.out, cls.site)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]

    @classmethod
    def build(cls, data, out, cmd="build"):
        dist = WEB / "dist-app" / "index.html"
        return subprocess.run([node(), str(SITE_MJS), cmd, *(["--no-app"] if dist.exists() else []), "--data", str(data), "--out", str(out)],
                              env=cls.env, capture_output=True, text=True, timeout=600)

    def test_only_adult_in_closed_file(self):
        got = json.loads((self.site / "data" / profiles.FILE).read_text(encoding="utf-8"))
        self.assertEqual(got, {"schema": "profiles/1", "people": {
            self.ids["adult"]: {"instagram": [self.NAMES["adult"]], "facebook": [self.NAMES["adult_fb"]]}}})

    def test_no_account_in_open_files(self):
        """Ни имени, ни адреса — ни в одном файле сайта и выгрузки, кроме закрытого; site.json на сайт не идёт."""
        for folder in (self.site, self.out):
            checked = 0
            for f in folder.rglob("*"):
                rel = f.relative_to(folder).as_posix()
                if not f.is_file() or rel == "data/" + profiles.FILE:
                    continue
                checked += 1
                text = rel + f.read_bytes().decode("utf-8", "ignore").lower()
                for name in self.NAMES.values():
                    self.assertNotIn(name, text, rel)
            self.assertGreater(checked, 30)

    def test_open_person_says_nothing_about_profile(self):
        """В открытом файле человека нет и признака, что профиль есть."""
        person = json.loads((self.site / "data" / "people" / f"{self.ids['adult']}.json").read_text(encoding="utf-8"))
        self.assertFalse([k for k in person if re.search("profile|social|insta|facebook", k)])
        self.assertIn("[профиль скрыт]", person["occupation"])  # только слово вместо имени, вписанного в открытое поле

    def test_closed_to_guest_and_to_common_password(self):
        script = self.tmp / "visit.mjs"
        script.write_text(VISIT, encoding="utf-8")
        tricks = ["/data//private/profiles.json", "//data/private/profiles.json", "/DATA/Private/profiles.json", "/data/private/profiles.json/",
                  "/data/../data/private/profiles.json", "/books/..\\data/private/profiles.json"]
        r = subprocess.run([node(), str(script), str(SITE_MJS), str(self.out / "site.json"), str(self.tmp / "mw.mjs")],
                           input=json.dumps([profiles.URL, "/data/index.json", *tricks]), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout)
        self.assertEqual(got[profiles.URL], [403, 403], "[без входа, вошёл по общему паролю]")
        self.assertEqual(got["/data/index.json"], [200, 200])
        for address in tricks:  # тот же файл другим написанием адреса
            self.assertEqual(got[address], [403, 403], address)

    def test_lock_not_bypassed_by_encoded_address(self):
        code = (f"import {{middleware}} from {json.dumps(SITE_MJS.as_uri())}; import {{writeFileSync}} from 'node:fs';"
                f"writeFileSync({json.dumps(str(self.tmp / 'mw2.mjs'))}, middleware({{social_files: [{json.dumps(profiles.URL)}], private_files: ['/media/Скан Й.jpg'],"
                "open_until: '2999-01-01', open_countries: ['PL']}));"
                f"const {{onRequest}} = await import({json.dumps((self.tmp / 'mw2.mjs').as_uri())});"
                "const out = {}; for (const p of ['/books/..%2Fdata%2Fprivate%2Fprofiles.json', '/data%2Fprivate%2Fprofiles.json', '/data/%70rivate/profiles.json',"
                "'/media/%D0%A1%D0%BA%D0%B0%D0%BD%20%D0%98%CC%86.jpg', '/books/x.html', '/media/x.jpg', '/books/..%2Fdata%2Findex.json']) {"
                "const request = new Request('https://x.invalid' + p, {headers: {'User-Agent': 'Mozilla/5.0'}});"
                "Object.defineProperty(request, 'cf', {value: {country: p.endsWith('index.json') ? 'XX' : 'PL'}});"  # XX — вход без пароля закрыт
                "out[p] = (await onRequest({request, env: {}, next: async () => new Response('x')})).status} console.log(JSON.stringify(out))")
        r = subprocess.run([node(), "--input-type=module", "-e", code], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(list(json.loads(r.stdout).values()), [403, 403, 403, 403, 200, 200, 401], r.stdout)

    def test_closed_even_when_nobody_has_profile(self):
        """Файл есть и закрыт у любого дерева: по ответу хостинга не узнать, есть ли у кого-то профиль."""
        out = self.tmp / "empty"
        sample_tree._site(out, data_only=False)
        self.assertEqual(json.loads((out / "data" / profiles.FILE).read_text(encoding="utf-8"))["people"], {})
        self.assertIn(profiles.URL, json.loads((out / "site.json").read_text(encoding="utf-8"))["social_files"])

    def test_builder_refuses_unlisted_private_file(self):
        bad = self.tmp / "bad"
        shutil.copytree(self.out, bad)
        site = json.loads((bad / "site.json").read_text(encoding="utf-8"))
        site["social_files"].remove(profiles.URL)
        site["private_files"].append(profiles.URL)  # закрыт, но по общему паролю — тоже мало
        (bad / "site.json").write_text(json.dumps(site), encoding="utf-8")
        r = self.build(bad, self.tmp / "bad-site")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(profiles.URL, r.stderr)
        self.assertFalse((self.tmp / "bad-site" / "data").exists())

    def test_folder_hosting_gets_no_profiles(self):
        """Хостинг «папка» — без проверки входа: туда закрытый файл не кладём вовсе."""
        data, www = self.tmp / "folder", self.tmp / "www"
        shutil.copytree(self.out, data)
        site = json.loads((data / "site.json").read_text(encoding="utf-8"))
        site["deploy"] = {"targets": [{"kind": "folder", "role": "main", "name": str(www)}]}
        (data / "site.json").write_text(json.dumps(site), encoding="utf-8")
        r = self.build(data, self.tmp / "folder-site", "publish")
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertTrue((www / "data" / "index.json").exists())
        self.assertFalse((www / "data" / "private").exists())
        self.assertFalse((www / "functions").exists(), "в проверке входа — список закрытого и привязанных")

    def test_summary_counts_and_names_no_accounts(self):
        self.assertIn("людей 1, с Инстаграмом 1, с Фейсбуком 1", self.log)
        for why in ("возраст по карточке не установить: 1", "младше 18: 1", "профиль не подтверждён или адрес не профиля: 1"):
            self.assertIn(why, self.log)
        self.assertNotIn("zz_", self.log)

    def test_schema(self):
        code = (f"import {{checkData}} from {json.dumps((WEB / 'scripts' / 'check-data.mjs').as_uri())};"
                f"console.log(JSON.stringify(checkData({json.dumps(str(self.out / 'data'))}).bad))")
        r = subprocess.run([node(), "--input-type=module", "-e", code], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "[]", r.stderr[-1000:])


if __name__ == "__main__":
    unittest.main()
