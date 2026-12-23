"""Снимки детей из соцсетей (site_export.social_photos_of_minors) — на сайте только по паролю, у кого бы они ни висели.

Вымышленное дерево: ребёнок, человек с неясным возрастом и взрослая; снимки — цветные квадраты. Выгрузка (site_export.py)
и настоящая проверка входа (_middleware.js), как на сайте.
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
from PIL import Image  # noqa: E402
from test_site_build import SITE_MJS, node  # noqa: E402
from test_site_video import VISIT  # noqa: E402

TOOLS = Path(__file__).resolve().parents[2]
YEAR = datetime.date.today().year
SOCIAL, FAMILY = "1_sources/found/social_profiles", "1_sources/family/photos"
SHOTS = {"kid": SOCIAL, "unclear": SOCIAL, "adult": SOCIAL, "kid_family": FAMILY, "kid_face": FAMILY, "mother_face": FAMILY}
CLOSED = {"kid", "unclear", "kid_face", "mother_face"}  # лица вырезаны из закрытого снимка — тоже закрыты
CARDS = {  # кто → (born, media, avatar, avatar_from)
    "kid": (f"{YEAR - 10}-01-01", ["kid", "kid_family"], "kid_face", "kid"),
    "unclear": (f"BET {YEAR - 30} AND {YEAR - 10}", ["unclear"], None, None),
    "mother": ("1980-05-01", ["adult", "kid"], "mother_face", "kid"),
}


def link(shot):
    return f'"[[zz_{shot}.jpg]]"'


class SocialPhotosOfMinors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="ftree-minors-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        root, cls.out, cls.ids = sample_tree._build().resolve(), cls.tmp / "export", {}
        for i, (shot, folder) in enumerate(SHOTS.items()):
            (root / folder).mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (60, 60), (40 * i, 90, 120)).save(root / folder / f"zz_{shot}.jpg")
        (root / "media").mkdir(exist_ok=True)
        (root / "media" / "manifest.jsonl").touch()  # опись медиа: без неё выгрузка с фото не идёт (avatar.media_paths)
        tree = root / "3_research" / "tree"
        alive = [c for c in sorted((tree / "people").glob("*.md")) if not re.search(r"^died:.*\d", c.read_text(encoding="utf-8"), re.M)
                 and re.search(r"^born: *\S", c.read_text(encoding="utf-8"), re.M)]
        assert len(alive) >= len(CARDS), len(alive)
        for (who, (born, media, avatar, origin)), card in zip(CARDS.items(), alive):
            text = re.sub(r"^born:.*$", f"born: {born}", card.read_text(encoding="utf-8"), count=1, flags=re.M)
            head = "media:\n" + "".join(f"  - {link(m)}\n" for m in media)
            head += f"avatar: {link(avatar)}\navatar_from: {link(origin)}\n" if avatar else ""
            card.write_text(text.replace("---\n", "---\n" + head, 1), encoding="utf-8")
            cls.ids[who] = re.search(r"^cr_id: *\"?([\w-]+)", text, re.M)[1]
        place = sorted((tree / "places").glob("*.md"))[0]  # тот же снимок — и на странице места
        place.write_text(place.read_text(encoding="utf-8").replace("---\n", f"---\nmedia:\n  - {link('kid')}\n", 1), encoding="utf-8")
        cls.place = re.search(r"^cr_id: *\"?([\w-]+)", place.read_text(encoding="utf-8"), re.M)[1]
        env = {k: v for k, v in os.environ.items() if not k.startswith("FTREE_")}
        env.update(FTREE_ROOT=str(root), FTREE_ENV_FILE=str(root.parent / "no-env"), FTREE_SITE_EXPORT=str(cls.out))
        r = subprocess.run([str(TOOLS / "py"), str(TOOLS / "scripts" / "site_export.py")], cwd=root, env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
        cls.closed = set(json.loads((cls.out / "site.json").read_text(encoding="utf-8"))["private_files"])

    def data(self, rel):
        return json.loads((self.out / "data" / rel).read_text(encoding="utf-8"))

    def test_every_copy_is_closed(self):
        """Все копии снимка в выгрузке, а не только та, что в галерее; снимки взрослых и семейные — открыты."""
        copies = {shot: ["/" + f.relative_to(self.out).as_posix() for f in self.out.rglob(f"*zz_{shot}.jpg")] for shot in SHOTS}
        for shot, urls in copies.items():
            self.assertTrue(urls, shot)
            for u in urls:
                self.assertEqual(u in self.closed, shot in CLOSED, u)

    def test_marked_private_everywhere(self):
        """Метка «по паролю» — у ребёнка, у матери, на странице места и у кружков с лицом."""
        for who in CARDS:
            person = self.data(f"people/{self.ids[who]}.json")
            for m in person["media"] + ([person["avatar"]] if person.get("avatar") else []):
                shot = re.search(r"zz_(\w+)\.jpg", m["url"])[1]
                self.assertEqual(m["private"], shot in CLOSED, (who, shot))
        self.assertEqual([m["private"] for m in self.data(f"places/{self.place}.json")["media"]], [True])

    def test_closed_avatar_not_in_lists(self):
        """В списках и на дереве закрытого лица нет: там кружок с буквами."""
        text = (self.out / "data" / "index.json").read_text(encoding="utf-8")
        for shot in CLOSED:
            self.assertNotIn(f"zz_{shot}.jpg", text)

    @unittest.skipUnless(node(), "нет Node")
    def test_password_even_while_site_is_open(self):
        script = self.tmp / "visit.mjs"
        script.write_text(VISIT, encoding="utf-8")
        r = subprocess.run([node(), str(script), str(SITE_MJS), str(self.out / "site.json"), str(self.tmp / "mw.mjs")],
                           input=json.dumps([f"/media/zz_{s}.jpg" for s in SHOTS]), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout)
        for s in SHOTS:
            self.assertEqual(got[f"/media/zz_{s}.jpg"], [403 if s in CLOSED else 200, 200], s)


if __name__ == "__main__":
    unittest.main()
