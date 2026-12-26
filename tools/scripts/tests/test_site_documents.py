"""Документы на сайте: плитка документа — в профиле человека и на странице места из `places`; закрытый (`access: closed`)
не выгружается вовсе, у документа живого обложка и PDF — по паролю. Дерево — вымышленный образец."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402 — первым: FTREE_ROOT = вымышленное дерево
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paths  # noqa: E402
from cards.notes import read_note  # noqa: E402

TOOLS = Path(__file__).resolve().parents[2]
PEOPLE = {"Умерший Тестовый": "born: 1890\ndied: 1950\n", "Живой Тестовый": "born: 1990\n"}


class SiteDocuments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="ftree-docs-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.root, cls.out = sample_tree._build().resolve(), cls.tmp / "export"
        cards = sorted((cls.root / paths.rel(paths.PLACES)).glob("*.md"))
        cls.place, cls.other = cards[:2]
        for i, (name, dates) in enumerate(PEOPLE.items()):
            (cls.root / paths.rel(paths.PEOPLE) / f"{name}.md").write_text(
                f"---\ncr_type: person\ncr_id: doc-00{i}-aaa-001\nname: {name}\nsex: male\n{dates}---\n", encoding="utf-8")
        cls.add("Умерший Тестовый", 0, "1931", "Открытая книга", [cls.place])
        cls.add("Умерший Тестовый", 0, "1932", "Закрытая книга", [cls.place], "access: closed\n")
        cls.add("Умерший Тестовый", 0, "1933", "Книга без места", [])
        cls.add("Живой Тестовый", 1, "2010", "Книга живого", [cls.place])
        cls.export()

    @classmethod
    def export(cls):
        env = {k: v for k, v in os.environ.items() if not k.startswith("FTREE_")}
        env.update(FTREE_ROOT=str(cls.root), FTREE_ENV_FILE=str(cls.root.parent / "no-env"), FTREE_SITE_EXPORT=str(cls.out))
        r = subprocess.run([str(TOOLS / "py"), str(TOOLS / "scripts" / "site_export.py")], cwd=cls.root, env=env,
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]

    @classmethod
    def add(cls, person, n, year, title, places, extra=""):
        from PIL import Image
        scans = cls.root / paths.rel(paths.FOUND)
        scans.mkdir(parents=True, exist_ok=True)
        image = Image.new("RGB", (300, 400), "#c8b48c")
        image.save(scans / f"{title}.jpg")
        folder = cls.root / paths.rel(paths.DOCUMENTS) / person
        folder.mkdir(parents=True, exist_ok=True)
        md = folder / f"{year} — {title} — {person}.md"
        where = "places:\n" + "".join(f"- '[[{p.stem}]]'\n" for p in places) if places else ""
        md.write_text(f"---\ncr_type: document\ntitle: {title}\nkind: lists\nperson: '[[{person}]]'\n"
                      f"person_id: doc-00{n}-aaa-001\n{where}{extra}obtained: выдумка\npages:\n- file: '[[{title}.jpg]]'\n"
                      f"  date: {year}\n  what: страница\n---\n\n## 1. {year} — страница\n\nТекст.\n", encoding="utf-8")
        image.save(md.with_suffix(".pdf"))

    def data(self, kind, cr_id):
        return json.loads((self.out / "data" / kind / f"{cr_id}.json").read_text(encoding="utf-8"))

    def tiles(self, card):
        return {d["title"]: d for d in self.data("places", read_note(card).fm["cr_id"]).get("documents", [])}

    def test_place_gets_same_tile_as_person(self):
        tile = self.tiles(self.place)["Открытая книга"]
        own = {d["title"]: d for d in self.data("people", "doc-000-aaa-001")["documents"]}
        self.assertEqual(tile, own["Открытая книга"])
        self.assertNotIn("private", tile)
        for k in ("cover", "pdf"):
            self.assertTrue((self.out / tile[k][1:]).exists(), k)

    def test_without_places_only_in_profile(self):
        self.assertIn("Книга без места", [d["title"] for d in self.data("people", "doc-000-aaa-001")["documents"]])
        self.assertNotIn("Книга без места", self.tiles(self.place))
        self.assertNotIn("documents", self.data("places", read_note(self.other).fm["cr_id"]))

    def test_closed_is_nowhere(self):
        self.assertNotIn("Закрытая книга", self.tiles(self.place))
        for f in self.out.rglob("*"):
            self.assertNotIn("Закрытая", f.name)
            if f.suffix == ".json":
                self.assertNotIn("Закрытая книга", f.read_text(encoding="utf-8"), f.name)

    def test_living_owner_is_behind_password(self):
        tile = self.tiles(self.place)["Книга живого"]
        self.assertTrue(tile["private"])
        private = json.loads((self.out / "site.json").read_text(encoding="utf-8"))["private_files"]
        self.assertIn(tile["cover"], private)
        self.assertIn(tile["pdf"], private)

    def test_z_rebuilt_pdf_replaces_old_copy(self):
        """Последним (имя на z): PDF пересобран под тем же именем — новый, а потом возвращён с более старым временем."""
        pdf = next((self.root / paths.rel(paths.DOCUMENTS)).rglob("1931*.pdf"))
        copy = self.out / self.tiles(self.place)["Открытая книга"]["pdf"][1:]
        self.assertEqual(copy.read_bytes(), pdf.read_bytes())
        for shift in (100, -100):
            at = copy.stat().st_mtime + shift
            pdf.write_bytes(pdf.read_bytes() + b"% rebuilt\n")
            os.utime(pdf, (at, at))
            self.export()
            self.assertEqual(copy.read_bytes(), pdf.read_bytes(), shift)


if __name__ == "__main__":
    unittest.main()
