"""Тесты `myheritage_tree.mjs sources` — совпадения MyHeritage по чужим деревьям: порядок, «следим / не следим», неполный
список. Без браузера и сети: ответы сайта — из файла (--from), деревья и люди вымышленные.
Запуск: python3 -m unittest discover tools/scripts/tests"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец, не живое (tests/sample_tree.py)

SCRIPT = Path(__file__).resolve().parents[1] / "myheritage_tree.mjs"
OUR = "OYYV" + "0" * 27
site = lambda ch: "OYYV" + ch * 27  # noqa: E731


def tree(ch, name, manager, matches, number=1):
    return {"id": "collection-1", "name": "Family trees", "matches_count": [{"total": matches, "new": 0}], "tree": {
        "id": f"tree-{site(ch)}-{number}", "name": name, "individual_count": 100,
        "site": {"id": f"site-{site(ch)}", "name": name, "creator": {"name": manager, "country": "Польша"}}}}


def page(rows, count, matches=None):
    if matches is None:
        matches = sum(r["matches_count"][0]["total"] for r in rows or [])
    return {"data": {"site": {"matches_count": {"total": matches}, "matched_collections": {"count": count, "data": rows}}}}


@unittest.skipUnless(shutil.which("node"), "нет Node")
class Sources(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "ftree.toml").write_text(f'[myheritage]\nsite = "{OUR}"\n', encoding="utf-8")
        env = {**os.environ, "FTREE_ROOT": str(self.tmp)}
        code = "import {settings} from './settings.mjs'; console.log(settings().MH_OTHERS)"
        r = subprocess.run(["node", "--input-type=module", "-e", code], cwd=SCRIPT.parent, env=env, capture_output=True, text=True)
        self.env, self.others = env, Path(r.stdout.strip())
        self.assertTrue(self.others.is_relative_to(self.tmp), r.stdout + r.stderr)   # не живое дерево

    def snapshot(self, *matches):
        self.others.mkdir(parents=True)
        (self.others / "2026-01-02.json").write_text(json.dumps({"people": {"1": {"matches": list(matches)}}}), encoding="utf-8")

    def run_it(self, pages, *more):
        f = self.tmp / "saved.json"
        f.write_text(json.dumps({"site": OUR, "status": "8", "read": "2026-01-03T10:00:00Z", "pages": pages}), encoding="utf-8")
        r = subprocess.run(["node", str(SCRIPT), "sources", "--from", str(f), *more], env=self.env, capture_output=True, text=True)
        rows = [[c.strip() for c in line.split(" | ")] for line in r.stdout.splitlines() if line.startswith("| ") and "Дерево" not in line]
        return r, rows

    def test_sorted_across_pages_with_link(self):
        r, rows = self.run_it([page([tree("A", "Малое", "Анна Примерова", 2)], 2, 42), page([tree("B", "Большое", "Иван Образцов", 40)], 2, 42)])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([(x[1], x[2], x[4]) for x in rows], [("Большое", "Иван Образцов", "40"), ("Малое", "Анна Примерова", "2")])
        self.assertIn(f"/discovery-hub/{OUR}/matches-for-source/tree-{site('B')}-1?matchType=2&matchStatus=8", rows[0][7])

    def test_watched(self):
        self.snapshot({"site": site("A"), "site_name": "Первое", "manager": "Анна"},
                      {"site": site("Z"), "site_name": "Второе", "manager": "Иван"})
        r, rows = self.run_it([page([tree("A", "Первое", "Анна", 9), tree("B", "Второе", "Иван", 8),
                                     tree("C", "Второе", "Пётр", 7)], 3)])
        self.assertEqual([x[6] for x in rows], ["да", "похоже, да", "нет"])
        self.assertIn("ещё не следим: 1", r.stdout)

    def test_no_snapshot_is_unknown_not_no(self):
        _, rows = self.run_it([page([tree("A", "Первое", "Анна", 9)], 1)])
        self.assertEqual(rows[0][6], "неизвестно")

    def test_incomplete_list_is_said(self):
        r, _ = self.run_it([page([tree("A", "Первое", "Анна", 9)], 25)])
        self.assertEqual(r.returncode, 1)
        self.assertIn("прочитано 1 из 25", r.stdout)

    def test_wrong_numbers_are_not_shown_as_zero(self):
        row = {**tree("A", "Первое", "Анна", 9), "matches_count": {"other": 9}}
        r, rows = self.run_it([page([row], 1, 9)])
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(rows, [])
        r, _ = self.run_it([page([tree("A", "Первое", "Анна", 9)], 1, 12)])
        self.assertIn("числам не верить", r.stdout)
        r, _ = self.run_it([page([tree("A", "Первое", "Анна", 9)], 1)])
        self.assertNotIn("⚠️", r.stdout)

    def test_document_collection_apart(self):
        base = {"id": "collection-10", "name": "Перепись", "matches_count": [{"total": 5}], "tree": None}
        r, rows = self.run_it([page([base, tree("A", "Первое", "Анна", 9)], 2)])
        self.assertEqual((r.returncode, len(rows)), (0, 1))
        self.assertIn("Перепись — 5", r.stdout)

    def test_empty_and_changed_answer(self):
        r, rows = self.run_it([page(None, 0)])
        self.assertEqual((r.returncode, rows), (0, []))
        self.assertIn("совпадениями нет", r.stdout)
        r, _ = self.run_it([{"data": {"site": None}}])
        self.assertNotEqual(r.returncode, 0)

    def test_report_file_and_bad_status(self):
        out = self.tmp / "report.md"
        r, _ = self.run_it([page([tree("A", "Первое | второе", "Анна", 9)], 1)], "--report", str(out))
        self.assertIn("Первое \\| второе", out.read_text(encoding="utf-8"))
        r = subprocess.run(["node", str(SCRIPT), "sources", "--status", "7"], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
