"""Проверка входа (login_state.mjs): своя вкладка уже на сайте — сайт не грузится. Без браузера и сети."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — первым из своих: тесты идут на вымышленном образце

MODULE = (Path(__file__).resolve().parents[1] / "login_state.mjs").as_uri()

JS = """
import { loginState } from %(module)s;
const [page, opts, loggedIn] = %(args)s;
const site = { check: 'https://www.example.test/search/', login: 'https://www.example.test/search/',
  here: (u) => u.hostname === 'www.example.test', authHost: 'ident.example.test', js: 'JUDGE' };
let loads = 0, current = page;
const tab = {
  evaluate: async (js) => js === 'JUDGE'
    ? { in: current.loggedIn, why: '' }
    : { href: current.href, password: !!current.password, text: current.text || '' },
  navigate: async (url) => { loads++; current = { href: url, loggedIn }; },
};
const s = await loginState(tab, site, opts);
console.log(JSON.stringify({ in: !!s.in, stop: !!s.stop, loads }));
"""

SEARCH = "https://www.example.test/search/"
IDENT = "https://ident.example.test/login"


def check(page, loggedIn=True, **opts):
    code = JS % {"module": json.dumps(MODULE), "args": json.dumps([page, opts, loggedIn])}
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@unittest.skipUnless(shutil.which("node"), "нет node")
class LoginState(unittest.TestCase):
    def result(self, got, in_, loads, stop=False):
        self.assertEqual(got, {"in": in_, "stop": stop, "loads": loads})

    def test_on_site_and_logged_in_is_not_reloaded(self):
        self.result(check({"href": "https://www.example.test/record/1", "loggedIn": True}), True, 0)

    def test_blank_tab_loads_once(self):
        self.result(check({"href": "about:blank", "loggedIn": False}), True, 1)

    def test_stale_logged_out_page_is_reloaded_once(self):
        self.result(check({"href": SEARCH, "loggedIn": False}), True, 1)

    def test_login_form_is_not_reloaded(self):
        self.result(check({"href": IDENT, "loggedIn": False}), False, 0)
        self.result(check({"href": SEARCH, "loggedIn": False, "password": True}), False, 0)

    def test_waiting_does_not_load(self):
        self.result(check({"href": SEARCH, "loggedIn": False}, wait=True), False, 0)
        self.result(check({"href": IDENT, "loggedIn": False}, wait=True), False, 0)

    def test_fresh_reloads(self):
        self.result(check({"href": SEARCH, "loggedIn": True}, loggedIn=False, fresh=True), False, 1)

    def test_rate_limit_page_stops_without_reload(self):
        self.result(check({"href": SEARCH, "loggedIn": True, "text": "Too Many Requests"}), False, 0, stop=True)


if __name__ == "__main__":
    unittest.main()
