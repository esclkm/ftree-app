"""Проверка GitHub: новое, перемены у тех, за кем следим, список решений. Сеть не нужна — ответы вымышленные."""
import contextlib
import datetime
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import github_watch as gw  # noqa: E402
import paths  # noqa: E402

TODAY = datetime.date(2026, 11, 20)


def repo(name, **kw):
    return {"full_name": name, "private": False, "description": "Поиск по метрикам", "stargazers_count": 3,
            "pushed_at": "2026-11-01T10:00:00Z", "license": {"spdx_id": "MIT"}, **kw}


class FakeGitHub:
    """Отвечает вместо `gh api`: repos — на каждый поиск хранилищ, files — на поиск по файлам, commits — коммиты."""

    def __init__(self, repos=(), files=(), commits=None, total=None, refuse="", incomplete=False):
        self.repos, self.files, self.commits = list(repos), list(files), commits or {}
        self.total, self.refuse, self.incomplete, self.asked = total, refuse, incomplete, []

    def __call__(self, path, **params):
        self.asked.append((path, params))
        if path.startswith("repos/"):
            name = path.removeprefix("repos/").removesuffix("/commits/HEAD")
            if name not in self.commits:
                raise gw.Gone("HTTP 404")
            return {"sha": self.commits[name]}
        if self.refuse and params["q"].startswith(self.refuse):
            raise gw.Refused("HTTP 403: rate limit")
        items = self.repos if path == "search/repositories" else [{"repository": r} for r in self.files]
        start = (params["page"] - 1) * gw.PAGE
        return {"total_count": self.total or len(items), "items": items[start:start + gw.PAGE],
                "incomplete_results": self.incomplete}


class GithubWatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "GITHUB.tsv"

    def seen(self, *rows, last=None):
        gw.write_seen(last, {r[0].lower(): dict(zip(gw.COLS, r)) for r in rows}, self.path)

    def run_check(self, fake):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = gw.check(TODAY, self.path, fake, pause=lambda s: None)
        return code, out.getvalue()

    def run_mark(self, *args, **kw):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = gw.mark(*args, path=self.path, **kw)
        return code, out.getvalue()

    def test_only_new_is_printed_and_date_saved(self):
        self.seen(("Oak/Old", "не нужно", "повтор", "2026-10-01", "aaa"))
        code, out = self.run_check(FakeGitHub([repo("oak/old"), repo("birch/new")], [{"full_name": "ash/skill"}]))
        self.assertEqual(code, 0)
        self.assertIn("Новых хранилищ: 2", out)
        self.assertIn("birch/new — ★3, правили 2026-11-01, лицензия MIT", out)
        self.assertIn("ash/skill — нашлось по файлу SKILL.md", out)
        self.assertNotIn("oak/old", out)                       # регистр букв в имени не важен
        last, rows = gw.read_seen(self.path)
        self.assertEqual(last, TODAY)
        self.assertEqual(list(rows), ["oak/old"])              # новое само в список не попадает

    def test_watched_changes(self):
        self.seen(("oak/same", "следим", "справочник", "2026-10-01", "a" * 40),
                  ("oak/moved", "следим", "навык", "2026-10-01", "b" * 40),
                  ("oak/gone", "следим", "навык", "2026-10-01", "c" * 40),
                  ("oak/taken", "взяли", "таблица", "2026-10-01", "d" * 40))
        fake = FakeGitHub(commits={"oak/same": "a" * 40, "oak/moved": "e" * 40, "oak/taken": "f" * 40})
        code, out = self.run_check(fake)
        self.assertEqual(code, 0)
        self.assertIn("Следим: 3, поменялось: 2", out)
        self.assertIn("https://github.com/oak/moved/compare/bbbbbbbbbbbb...eeeeeeeeeeee", out)
        self.assertIn("oak/gone — пропало или закрыто", out)
        self.assertNotIn("oak/same", out)
        self.assertNotIn("oak/taken", out)
        self.assertEqual(gw.read_seen(self.path)[1]["oak/moved"]["коммит"], "b" * 40)   # пока не решили — напоминать

    def test_failed_query_keeps_old_date(self):
        self.seen(last=datetime.date(2026, 10, 1))
        code, out = self.run_check(FakeGitHub([repo("birch/new")], refuse="myheritage"))
        self.assertEqual(code, 1)
        self.assertIn("birch/new", out)
        self.assertIn("myheritage: HTTP 403", out)
        self.assertEqual(gw.read_seen(self.path)[0], datetime.date(2026, 10, 1))

    def test_truncated_result_is_said(self):
        self.assertIn("familysearch: 1 из 250", self.run_check(FakeGitHub([repo("birch/new")], total=250))[1])

    def test_next_pages_are_read(self):
        code, out = self.run_check(FakeGitHub([repo(f"birch/r{i}") for i in range(150)]))
        self.assertIn("Новых хранилищ: 150", out)
        self.assertNotIn("Просмотрено не всё", out)

    def test_incomplete_answer_is_not_a_full_check(self):
        code, out = self.run_check(FakeGitHub([repo("birch/new")], incomplete=True))
        self.assertEqual(code, 1)
        self.assertFalse(self.path.exists())

    def test_private_repositories_are_dropped(self):
        code, out = self.run_check(FakeGitHub([repo("me/secret", private=True)], [{"full_name": "me/x", "private": True}]))
        self.assertIn("Новых хранилищ: 0", out)
        self.assertNotIn("me/", out)

    def test_only_reads(self):
        fake = FakeGitHub([repo("birch/new")])
        self.run_check(fake)
        self.assertEqual({p for p, _ in fake.asked}, {"search/repositories", "search/code"})   # само находку не открывает

    def test_foreign_text_is_one_clean_line(self):
        out = self.run_check(FakeGitHub([repo("birch/new", description="раз\x1b[31m\nдва\t" + "я" * 300)]))[1]
        self.assertNotIn("\x1b", out)
        self.assertIn("раз [31m два я", out)
        self.assertLess(max(map(len, out.splitlines())), 260)

    def test_mark(self):
        fake = FakeGitHub(commits={"oak/a": "1" * 40})
        code, out = self.run_mark(["oak/a", "oak/none"], "следим", "таблица\tприходов\nи цифры", TODAY, ask=fake)
        self.assertEqual(code, 1)
        self.assertIn("oak/none", out)
        rows = gw.read_seen(self.path)[1]
        self.assertEqual(rows, {"oak/a": {"хранилище": "oak/a", "вердикт": "следим", "почему": "таблица приходов и цифры",
                                          "дата": "2026-11-20", "коммит": "1" * 40}})
        self.assertEqual(self.run_mark(["oak/a/../b"], "взяли", "x", TODAY, ask=fake)[0], 2)
        self.assertEqual(self.run_mark(["oak/a"], "взяли", "  ", TODAY, ask=fake)[0], 2)

    def test_empty_repository_is_marked(self):
        def empty(path, **params):
            raise gw.Refused("gh: Git Repository is empty. (HTTP 409)")
        self.assertEqual(self.run_mark(["oak/empty"], "не нужно", "пустое", TODAY, ask=empty)[0], 0)
        self.assertEqual(gw.read_seen(self.path)[1]["oak/empty"]["коммит"], "")

    def test_changed_decision_is_said(self):
        self.seen(("oak/a", "следим", "метод", "2026-10-01", "aaa"), ("oak/b", "взяли", "метод", "2026-10-01", "bbb"))
        out = self.run_mark(["oak/a", "oak/b"], "взяли", "метод", TODAY,
                            ask=FakeGitHub(commits={"oak/a": "ccc", "oak/b": "ddd"}))[1]
        self.assertIn("oak/a: было «следим», стало «взяли»", out)
        self.assertNotIn("oak/b", out)

    def test_mark_keeps_check_date(self):
        self.seen(last=datetime.date(2026, 10, 1))
        self.run_mark(["oak/a"], "взяли", "таблица", TODAY, commit="2" * 40)
        self.assertEqual(gw.read_seen(self.path)[0], datetime.date(2026, 10, 1))

    def test_decision_written_meanwhile_is_kept(self):
        """Проверка и отметка ждут GitHub минуту и больше: решение, записанное за это время, не теряется."""
        def meanwhile(path, **params):
            if not self.done:
                self.done = True
                self.seen(("elm/other", "взяли", "метод", "2026-11-20", "eee"), last=datetime.date(2026, 10, 1))
            return FakeGitHub(commits={"oak/one": "aaa"})(path, **params)

        for action in (lambda: self.run_check(meanwhile),
                       lambda: self.run_mark(["oak/one"], "следим", "полезно", TODAY, ask=meanwhile)):
            self.done = False
            self.path.unlink(missing_ok=True)
            action()
            self.assertTrue(self.done)
            self.assertIn("elm/other", gw.read_seen(self.path)[1])

    def test_list_lives_in_research_folder(self):
        self.assertEqual(paths.GITHUB_SEEN.parent, paths.PAVEL)
        self.assertEqual(gw.read_seen(self.path), (None, {}))


if __name__ == "__main__":
    unittest.main()
