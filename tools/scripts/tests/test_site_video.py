"""Видео на сайте: пережатая копия без скрытых меток, заставка, подпись — и по умолчанию только по паролю.

Вымышленное дерево: два видео у человека, места и источника, одно названо в `media_open`. Выгрузка (site_export.py), потом
настоящая проверка входа (_middleware.js с подставленным site.json) отвечает открытому посетителю и вошедшему.
"""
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
import media  # noqa: E402
from test_site_build import SITE_MJS, node  # noqa: E402

TOOLS = Path(__file__).resolve().parents[2]
try:
    FFMPEG = media.ffmpeg()
except SystemExit:
    FFMPEG = None
CLOSED, OPENED, LONG = "Двор_с-внуками_2026.mov", "Старая-плёнка_1950.mp4", "Свадьба_час.mp4"
SOURCE = f"""---
cr_type: source
origin: "семья"
cr_id: vid-001-aaa-001
title: "Видео — двор (2026)"
source_type: custom
media:
  - "[[{CLOSED}]]"
  - "[[{OPENED}]]"
media_open:
  - "[[{OPENED}]]"
---
# Видео — двор (2026)

Двор.
"""
VISIT = """
import {readFileSync} from 'node:fs'
import {pathToFileURL} from 'node:url'
const [siteMjs, siteJson, out] = process.argv.slice(2)
const {writeFunctions} = await import(pathToFileURL(siteMjs))
const site = {...JSON.parse(readFileSync(siteJson, 'utf8')), open_until: '2999-01-01', open_countries: ['PL']}
writeFunctions(site, out)
const {onRequest} = await import(pathToFileURL(out + '/_middleware.js'))
const visit = async (path, auth, range) => {
  const request = new Request('https://x.invalid' + encodeURI(path), {headers: {'User-Agent': 'Mozilla/5.0', ...(range && {Range: range}), ...(auth && {Authorization: 'Basic ' + btoa('maria:pw')})}})
  Object.defineProperty(request, 'cf', {value: {country: 'PL'}})
  const r = await onRequest({request, env: {USER_MARIA: 'pw'}, next: async () => new Response('0123456789')})
  return range ? [r.status, r.headers.get('Content-Range'), await r.text()] : r.status
}
const res = {}
for (const p of JSON.parse(readFileSync(0, 'utf8'))) res[p] = [await visit(p, false), await visit(p, true)]
res.range = {}
const closed = Object.keys(res)[0]
for (const x of ['bytes=0-1', 'bytes=4-', 'bytes=-3', 'bytes=8-99', 'bytes=10-']) res.range[x] = await visit(closed, true, x)
res.range.stranger = (await visit(closed, false, 'bytes=0-1'))[0]
res.range.photo = (await visit('/media/x.jpg', true, 'bytes=0-1'))[0]
console.log(JSON.stringify(res))
"""


def add_media(card: Path, names):
    text = card.read_text(encoding="utf-8")
    assert "\nmedia:" not in text, card
    card.write_text(text.replace("---\n", "---\nmedia:\n" + "".join(f'  - "[[{n}]]"\n' for n in names), 1), encoding="utf-8")


@unittest.skipUnless(FFMPEG, "нет ffmpeg")
class SiteVideo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="ftree-video-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.root, cls.out = sample_tree._build().resolve(), cls.tmp / "export"
        folder = cls.root / "1_sources" / "family" / "video"
        folder.mkdir(parents=True)
        for name, size in ((CLOSED, "2000x1000"), (OPENED, "320x568")):
            subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=10:duration=1",
                            "-metadata", "location=+52.1234+024.5678/", "-metadata", "title=СЕКРЕТ", str(folder / name)], check=True)
        subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "color=size=16x16:rate=1:duration=3600",
                        "-pix_fmt", "yuv444p",  # не готовый для сайта: готовый в пределах 25 МБ скопировался бы целиком
                        str(folder / LONG)], check=True)
        tree = cls.root / "3_research" / "tree"
        (tree / "sources" / "Видео — двор (2026).md").write_text(SOURCE, encoding="utf-8")
        cls.person = sorted((tree / "people").glob("*.md"))[0]
        cls.place = sorted((tree / "places").glob("*.md"))[0]
        for card in (cls.person, cls.place):
            add_media(card, [CLOSED, LONG] if card == cls.place else [CLOSED, OPENED])
        cls.export()

    @classmethod
    def export(cls):
        env = {k: v for k, v in os.environ.items() if not k.startswith("FTREE_")}
        env.update(FTREE_ROOT=str(cls.root), FTREE_ENV_FILE=str(cls.root.parent / "no-env"), FTREE_SITE_EXPORT=str(cls.out), FFMPEG=FFMPEG)
        r = subprocess.run([str(TOOLS / "py"), str(TOOLS / "scripts" / "site_export.py")], cwd=cls.root, env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
        cls.log = r.stdout
        cls.site = json.loads((cls.out / "site.json").read_text(encoding="utf-8"))

    def videos(self, kind):
        files = (self.out / "data" / kind).glob("*.json")
        return [m for f in files for m in json.loads(f.read_text(encoding="utf-8")).get("media") or [] if m["kind"] == "video"]

    def test_person_place_source_have_video_with_poster(self):
        for kind, n in (("people", 2), ("places", 1), ("sources", 2)):
            vs = self.videos(kind)
            self.assertEqual(len(vs), n, kind)
            for v in vs:
                self.assertEqual(v["caption"]["ru"], "Видео — двор (2026)")
                self.assertTrue((self.out / v["url"][1:]).stat().st_size and (self.out / v["thumb"][1:]).stat().st_size)

    def test_video_is_not_avatar(self):
        for f in (self.out / "data" / "people").glob("*.json"):
            self.assertNotIn("/media/v/", json.dumps(json.loads(f.read_text(encoding="utf-8")).get("avatar") or {}))

    def test_closed_unless_card_says_open(self):
        by_name = {("closed" if "2026" in v["url"] else "open"): v for v in self.videos("sources")}
        self.assertTrue(by_name["closed"]["private"])
        self.assertFalse(by_name["open"]["private"])
        for k in ("url", "thumb"):
            self.assertIn(by_name["closed"][k], self.site["private_files"], "видео и заставка — вместе")
            self.assertNotIn(by_name["open"][k], self.site["private_files"])

    @unittest.skipUnless(node(), "нет Node")
    def test_login_check_guards_video_and_poster(self):
        vs = {v["private"]: v for v in self.videos("sources")}
        script = self.tmp / "visit.mjs"
        script.write_text(VISIT, encoding="utf-8")
        paths = [vs[p][k] for p in (True, False) for k in ("url", "thumb")]
        r = subprocess.run([node(), str(script), str(SITE_MJS), str(self.out / "site.json"), str(self.tmp / "mw")],
                           input=json.dumps(paths), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout)
        self.assertEqual([got[p] for p in paths], [[403, 200], [403, 200], [200, 200], [200, 200]], "[без входа, после входа]")
        self.assertEqual(got["range"], {
            "bytes=0-1": [206, "bytes 0-1/10", "01"], "bytes=4-": [206, "bytes 4-9/10", "456789"],
            "bytes=-3": [206, "bytes 7-9/10", "789"], "bytes=8-99": [206, "bytes 8-9/10", "89"],
            "bytes=10-": [416, "bytes */10", ""], "stranger": 403, "photo": 200}, "кусками — и только после проверки пароля")

    def test_long_video_is_squeezed_or_named(self):
        """Длинное сжимается сильнее, слишком длинное — названо в выводе выгрузки, а не пропало молча."""
        code = "import site_export as b; print([b.video_plan(s) and b.video_plan(s)[0] for s in (9, 60, 300, 600, 3600)])"
        env = {**os.environ, "FTREE_ROOT": str(self.root), "FFMPEG": FFMPEG}
        r = subprocess.run([str(TOOLS / "py"), "-c", code], cwd=TOOLS / "scripts", env=env, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "[1280, 1280, 854, 640, None]", r.stderr[-1500:])
        self.assertIn(f"ВИДЕО НЕ ВОШЛО НА САЙТ: 1_sources/family/video/{LONG}", self.log)
        self.assertEqual([p.name for p in (self.out / "media" / "v").iterdir() if "Свадьба" in p.name], [])

    def test_copy_is_small_and_has_no_hidden_marks(self):
        originals = [p for p in self.out.rglob("*") if p.suffix.lower() == ".mov" or p.name in (CLOSED, OPENED)]
        self.assertEqual(originals, [], "оригинал на сайт не копируется")
        for f in (self.out / "media" / "v").glob("*.mp4"):
            data = f.read_bytes()
            self.assertNotIn(b"+52.1234", data)
            self.assertNotIn("СЕКРЕТ".encode(), data)
            info = subprocess.run([FFMPEG, "-nostdin", "-i", str(f)], capture_output=True, text=True).stderr
            self.assertIn("h264", info)
            self.assertIn("1280x640" if "2026" in f.name else "320x568", info)

    def test_z_removed_video_leaves_the_site(self):
        """Последним (имя на z): убрали видео из карточек — копии и заставки в выгрузке больше нет."""
        for card in (self.person, self.place, self.root / "3_research" / "tree" / "sources" / "Видео — двор (2026).md"):
            card.write_text(card.read_text(encoding="utf-8").replace(f'  - "[[{CLOSED}]]"\n', ""), encoding="utf-8")
        self.export()
        self.assertEqual([p.name for p in (self.out / "media" / "v").iterdir() if "2026" in p.name], [])


if __name__ == "__main__":
    unittest.main()
