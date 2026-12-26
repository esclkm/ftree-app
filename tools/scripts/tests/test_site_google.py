"""Вход на сайт через Google и привязка почты к человеку (site_data/access.py, functions/_middleware.js, зеркала).

Google подставной (google_visit.mjs), люди и почты вымышленные. Главное: профили в соцсетях видят только владелец и те, чья
почта привязана; испорченный ответ Google, поддельный или просроченный вход — отказ; почты нет ни в одном файле сайта.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402 — первым: FTREE_ROOT = вымышленное дерево
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import site_export  # noqa: E402
from site_data import access, profiles  # noqa: E402
from test_site_build import SITE_MJS, WEB, node  # noqa: E402

TOOLS = Path(__file__).resolve().parents[2]
MAIL = "zz.anna@example.com"


def card(name, *mails, section="Контакты (не публикуются)"):
    rows = "".join(f"- **{access.LABEL}:** {m} — *источник: семья · уверенность: высокая*\n" for m in mails)
    return SimpleNamespace(id=f"id-{name}", stem=name, body=f"## Факты и заметки\n\n### {section}\n\n{rows}\n## Источники\n")


def tree(*people):
    return SimpleNamespace(people={p.id: p for p in people})


class Linked(unittest.TestCase):
    def test_print_only(self):
        got = access.linked(tree(card("Анна", "Anna@Example.com", "anna2@example.com"), card("Иван")))
        self.assertEqual(got, {access.mail_print("anna@example.com"): "id-Анна", access.mail_print("anna2@example.com"): "id-Анна"})
        self.assertNotIn("@", json.dumps(got))

    def test_common_mail_row_gives_nothing(self):
        p = card("Анна", MAIL)
        p.body = p.body.replace(access.LABEL, "Почта")
        self.assertEqual(access.linked(tree(p)), {})

    def test_errors(self):
        for people, words in (((card("Анна", MAIL), card("Иван", MAIL.upper())), ("у двух людей", "Анна", "Иван")),
                              ((card("Анна", "не-почта"),), ("нужна почта", "Анна")),
                              ((card("Анна", MAIL, section="Заметки"),), ("не в разделе", "Анна"))):
            with self.assertRaises(SystemExit) as e:
                access.linked(tree(*people))
            for w in words:
                self.assertIn(w, str(e.exception))
            self.assertNotIn("example.com", str(e.exception).lower(), "в вывод почта не идёт")


class NotesTarget(unittest.TestCase):
    """Куда сайт шлёт заметки: [tree] repo; нет — не шлёт; приложение (оно открытое) и не «владелец/имя» — стоп."""

    def target(self, repo=None, **site):
        with mock.patch.object(site_export.paths, "CONFIG", {"tree": {"repo": repo} if repo else {}, "site": site}):
            return site_export.notes_target()

    def test_settings(self):
        self.assertEqual(self.target(), {})
        self.assertEqual(self.target("someone/family"), {"notes": {"repo": "someone/family", "per_day": 50, "new_per_day": 30}})
        self.assertEqual(self.target("someone/family", notes_per_day=5)["notes"]["per_day"], 5)
        self.assertEqual(self.target("someone/family", new_people_per_day=7)["notes"]["new_per_day"], 7)

    def test_refused(self):
        for repo, site in (("someone/ftree-app", {}), ("someone/FTREE-APP", {}), ("https://github.com/someone/family", {}), ("family", {}),
                           ("someone/family", {"notes_per_day": 0}), ("someone/family", {"notes_per_day": "много"}), ("someone/family", {"notes_per_day": True}), ("someone/family", {"new_people_per_day": 0})):
            with self.assertRaises(SystemExit, msg=(repo, site)):
                self.target(repo, **site)


@unittest.skipUnless(node(), "нет Node")
class Login(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp(prefix="ftree-google-"))
        cls.addClassCleanup(shutil.rmtree, tmp, ignore_errors=True)
        r = subprocess.run([node(), str(Path(__file__).with_name("google_visit.mjs")), str(SITE_MJS), str(tmp / "mw")], capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr[-3000:]
        cls.r = json.loads(r.stdout)

    def test_who_sees_what(self):
        """[соцсети, закрытый документ, открытые данные]"""
        r = self.r
        self.assertEqual(r["guest"], [403, 403, 200])
        self.assertEqual(r["password"], [403, 200, 200], "общий пароль соцсетей не открывает")
        self.assertEqual(r["owner"], [200, 200, 200])
        self.assertEqual(r["linked"], [200, 200, 200])
        self.assertEqual(r["password_and_linked"], [200, 200, 200])
        self.assertEqual(r["wrong_password"], [403, 403, 200])
        self.assertEqual(r["owner_from_guest_name"], [403, 403, 200])
        self.assertEqual(r["tricks"], [[403, 200]] * 3, "другое написание адреса: [пароль, привязанный]")

    def test_request_to_google(self):
        ask = self.r["ask"]
        self.assertEqual((ask["at"], ask["scope"], ask["response_type"], ask["code_challenge_method"], ask["redirect_uri"]),
                         ("https://accounts.google.com/o/oauth2/v2/auth", "openid email profile", "code", "S256", "https://main.example/login/google/return"))
        self.assertTrue(len(ask["state"]) > 40 and len(ask["nonce"]) > 40)
        self.assertNotIn("hush", json.dumps(ask))
        self.assertEqual(self.r["token_request"], {"url": "https://oauth2.googleapis.com/token", "secret": "hush", "grant": "authorization_code"})

    def test_session_cookie(self):
        done = self.r["after_login"]
        self.assertEqual((done["status"], done["to"]), (302, "/ru/people/x"))
        cookie = next(c for c in done["cookies"] if c.startswith("__Host-ftree="))
        for flag in ("Path=/", "HttpOnly", "Secure", "SameSite=Lax", "Max-Age=7776000"):
            self.assertIn(flag, cookie)
        self.assertFalse(self.r["cookie_has_mail"])

    def test_removed_mail_loses_access(self):
        self.assertEqual(self.r["removed"], [403, 403, 200])

    def test_bad_answers_refused(self):
        for why, got in self.r["refused"].items():
            self.assertEqual(got, [403, False], why)
        self.assertEqual(self.r["old_attempt"], 403)
        self.assertEqual(self.r["cancelled"], [200, True])

    def test_bad_cookies_refused(self):
        for why, got in self.r["bad_cookie"].items():
            self.assertEqual(got, [403, 403], why)
        self.assertEqual(self.r["old_session"], [403, 403, 200])
        self.assertEqual(self.r["other_secret"], [403, 403, 200])

    def test_stranger_gets_clear_page(self):
        self.assertEqual(self.r["stranger_page"], {"status": 403, "unlinked": True, "escaped": True, "old_session_removed": True})

    def test_back_only_to_this_site(self):
        back = self.r["back"]
        for how in ("", "по паролю: "):
            self.assertEqual(back.pop(how + "/pl/people/x?a=1"), "/pl/people/x?a=1")
        for asked, to in back.items():
            self.assertTrue(re.match(r"/(?![/\\])", to) and "log" not in to, (asked, to))

    def test_return_address_from_list(self):
        main, mirror = "https://main.example/login/google/return", "https://mirror.example/login/google/return"
        self.assertEqual(self.r["sites"], {"main": main, "mirror": mirror, "fake_header": main, "fake_key": None, "evil_with_key": None,
                                           "old_mirror": None, "preview": None, "folder": None})
        self.assertEqual(self.r["mirror_login"], [302, "/ru/people/x"])

    def test_bot(self):
        self.assertEqual(self.r["bot"], {"seen": [403, 401, 401], "google": 401})

    def test_without_google_settings_as_before(self):
        for why, got in self.r["unset"].items():
            self.assertEqual(got, {"login": [401, True], "closed_page": [401, True], "google": 401, "session": [403, 403], "password": "/"}, why)

    def test_login_page(self):
        self.assertEqual(self.r["page"], {"status": 200, "window": False, "google": True, "password": True, "hint": True, "cache": "no-store"})
        self.assertEqual(self.r["languages"], {"ru": "ru", "pl": "pl", "es": "es", "en": "en", "de": "ru"})

    def test_password_login_still_works(self):
        r = self.r["password_login"]
        self.assertEqual((r["ask"], r["entered"], r["wrong"]), ([401, True], [302, "/pl/x"], 401))

    def test_after_open_period(self):
        """[код, окно пароля?, куда]: вошедший через Google окна не видит, вошедшему по паролю — как раньше."""
        self.assertEqual(self.r["closed"], {
            "guest_page": [302, False, "/login?back=%2Fru%2Fpeople%2Fx%3Fa%3D1"], "guest_data": [403, False, None], "login": [200, False, None],
            "linked_page": [200, False, None], "linked": [200, 200, 200], "linked_abroad": [200, 200, 200], "expired_data": [403, False, None],
            "password_user": [401, True, None], "password": [403, 200, 200]})
        self.assertEqual(self.r["logout"], [302, "/login", True])


@unittest.skipUnless(node(), "нет Node")
class Mirrors(unittest.TestCase):
    def js(self, code):
        r = subprocess.run([node(), "--input-type=module", "-e", code], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return json.loads(r.stdout)

    def test_worker_passes_cookies_and_redirects(self):
        worker = Path(tempfile.mkdtemp(prefix="ftree-worker-")) / "index.mjs"
        self.addCleanup(shutil.rmtree, worker.parent, ignore_errors=True)
        shutil.copy(WEB / "site_assets" / "worker" / "index.js", worker)
        got = self.js(f"""const w = (await import({json.dumps(worker.as_uri())})).default; const out = []
let seen; for (const to of ['https://accounts.google.com/o?redirect_uri=https%3A%2F%2Fmain.example%2Fx&u=https://main.example/', '/ru/x', 'https://main.example/a']) {{
  globalThis.fetch = async (url, init) => {{ seen = [String(url), init.headers.get('Cookie'), init.headers.get('X-Visitor-Origin'), init.headers.get('X-Proxy-Key'), init.redirect]
    return new Response(null, {{status: 302, headers: [['Location', to], ['Set-Cookie', 'a=1; Secure'], ['Set-Cookie', 'b=2; Secure']]}}) }}
  const r = await w.fetch(new Request('https://mirror.example/login/google?back=%2Fx', {{headers: {{Cookie: 'c=3', 'X-Visitor-Origin': 'https://evil.example'}}}}), {{ORIGIN: 'main.example', PROXY_KEY: 'k'}})
  out.push([r.status, r.headers.get('Location'), r.headers.getSetCookie()]) }}
console.log(JSON.stringify({{seen, out}}))""")
        self.assertEqual(got["seen"], ["https://main.example/login/google?back=%2Fx", "c=3", "https://mirror.example", "k", "manual"])
        cookies = ["a=1; Secure", "b=2; Secure"]
        self.assertEqual(got["out"], [
            [302, "https://accounts.google.com/o?redirect_uri=https%3A%2F%2Fmain.example%2Fx&u=https://main.example/", cookies],
            [302, "/ru/x", cookies], [302, "https://mirror.example/a", cookies]])

    def test_netlify_names_its_address(self):
        toml = self.js(f"""import {{netlifyToml}} from {json.dumps(SITE_MJS.as_uri())}
console.log(JSON.stringify(netlifyToml({{open_countries: ['PL'], deploy: {{targets: [{{role: 'main', url: 'https://main.example'}}]}}}}, 'k', 'https://mirror.example/')))""")
        self.assertEqual(toml.count('X-Proxy-Key = "k", X-Visitor-Origin = "https://mirror.example"}'), 2)


@unittest.skipUnless(node() and (WEB / "node_modules").exists(), "нет Node или web/node_modules (npm ci в web/)")
class NoMailOnSite(unittest.TestCase):
    """Выгрузка и сборка вымышленного дерева с одной привязанной почтой: почты нет нигде, отпечаток — только в проверке входа."""

    def test_export_and_build(self):
        tmp = Path(tempfile.mkdtemp(prefix="ftree-mail-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        root, out, site = sample_tree._build().resolve(), tmp / "export", tmp / "site"
        people = sorted((root / "3_research" / "tree" / "people").glob("*.md"))[:2]
        texts = [p.read_text(encoding="utf-8") for p in people]
        row = f"\n### Контакты (не публикуются)\n\n- **{access.LABEL}:** {MAIL} — *источник: семья · уверенность: высокая*\n\n## Источники"
        people[0].write_text(texts[0].replace("\n## Источники", row, 1), encoding="utf-8")
        config = root / "ftree.toml"
        config.write_text(config.read_text(encoding="utf-8").replace("[tree]\n", '[tree]\nrepo = "someone/family-notes"\n', 1), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("FTREE_")}
        env.update(FTREE_ROOT=str(root), FTREE_ENV_FILE=str(root.parent / "no-env"), FTREE_SITE_EXPORT=str(out),
                   PATH=str(Path(node()).parent) + os.pathsep + env.get("PATH", ""))

        def export():
            return subprocess.run([str(TOOLS / "py"), str(TOOLS / "scripts" / "site_export.py")], cwd=root, env=env, capture_output=True, text=True)
        r = export()
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertIn("Вход через Google: привязано почт 1, людей 1", r.stdout)
        app = ["--no-app"] if (WEB / "dist-app" / "index.html").exists() else []
        b = subprocess.run([node(), str(SITE_MJS), "build", *app, "--data", str(out), "--out", str(site)], env=env, capture_output=True, text=True, timeout=600)
        self.assertEqual(b.returncode, 0, b.stderr[-2000:])
        self.assertNotIn(MAIL, r.stdout + b.stdout)
        with_print, with_notes = [], []
        for folder in (out, site):
            for f in (f for f in folder.rglob("*") if f.is_file()):
                text = f.read_bytes().decode("utf-8", "ignore")
                self.assertNotIn(MAIL, text, f)
                if re.search("someone/family-notes|GITHUB_ISSUES_TOKEN|SESSION_SECRET", text):
                    with_notes.append(f.relative_to(tmp).as_posix())
                if access.mail_print(MAIL) in text:
                    with_print.append(f.relative_to(tmp).as_posix())
        self.assertEqual(sorted(with_print), ["export/site.json", "site/functions/_middleware.js"])
        self.assertEqual(sorted(with_notes), ["export/site.json", "site/functions/_middleware.js", "site/functions/_notes.js", "site/functions/_people.js"], "адрес репозитория и секреты — только на сервере")
        settings = json.loads((out / "site.json").read_text(encoding="utf-8"))
        self.assertEqual(settings["notes"], {"repo": "someone/family-notes", "per_day": 50, "new_per_day": 30})
        self.assertEqual(settings["social_files"], [profiles.URL])
        self.assertNotIn(profiles.URL, settings["private_files"])
        people[1].write_text(texts[1].replace("\n## Источники", row, 1), encoding="utf-8")  # та же почта у второго
        r = export()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("у двух людей", r.stderr)


if __name__ == "__main__":
    unittest.main()
