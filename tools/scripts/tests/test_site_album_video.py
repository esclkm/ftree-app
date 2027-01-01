"""Альбом событий с семейным видео (albums.toml: videos, shots, year) — на вымышленном дереве.

Альбом из одного видео без снимков виден; видео, названное только в альбоме, закрыто паролем так же, как в карточках;
семейный снимок находится по имени; чего нет — выгрузка останавливается и говорит, чего. Готовый mp4 не пережимается.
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
from PIL import Image  # noqa: E402
from test_site_build import SITE_MJS, node  # noqa: E402
from test_site_video import FFMPEG, TOOLS, VISIT  # noqa: E402

WEB = TOOLS.parent / "web"
FILM, OPENED, SHOT, SCAN = "Праздник_фильм_1985.mp4", "Плёнка_старая_1950.mp4", "Праздник_за-столом_1985.jpg", "Паспорт_1990.jpg"
ALBUMS = f"""
[[album]]
slug = "prazdnik"
ru = "Праздник"
en = "The feast"
year = 1985
videos = ["{FILM}"]

[[album]]
slug = "plenka"
ru = "Плёнка"
year = 1950
videos = ["{OPENED}"]
shots = ["{SHOT}"]
"""
SOURCE = f"""---
cr_type: source
origin: "семья"
cr_id: vid-002-aaa-002
title: "Старая плёнка"
source_type: custom
media:
  - "[[{OPENED}]]"
media_open:
  - "[[{OPENED}]]"
---
# Старая плёнка
"""


def ff(*args):
    return subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", *map(str, args)], capture_output=True, text=True, check=True).stdout


def packets(f):
    """Сумма сжатых картинки и звука: одинаковая — дорожки не пережимали."""
    return ff("-i", f, "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", "-f", "streamhash", "-")


@unittest.skipUnless(FFMPEG, "нет ffmpeg")
class SiteAlbumVideo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="ftree-album-video-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.root, cls.out = sample_tree._build().resolve(), cls.tmp / "export"
        cls.folder = cls.root / "1_sources" / "family" / "video"
        cls.folder.mkdir(parents=True)
        for name in (FILM, OPENED):
            ff("-f", "lavfi", "-i", "testsrc=size=960x540:rate=10:duration=1,noise=alls=20:allf=t", "-f", "lavfi", "-i", "sine=duration=1", "-pix_fmt", "yuv420p",
               "-c:v", "libx264", "-qp", "1", "-c:a", "aac", "-metadata", "location=+52.1234+024.5678/", "-metadata", "title=СЕКРЕТ",
               "-metadata:s:v", "handler_name=ТАЙНА", "-movflags", "use_metadata_tags", cls.folder / name)
        for name in (SHOT, SCAN):
            Image.new("RGB", (60, 40), "teal").save(cls.folder / name)
        cls.tree = cls.root / "3_research" / "tree"
        (cls.tree / "sources" / "Старая плёнка.md").write_text(SOURCE, encoding="utf-8")
        r = cls.export(ALBUMS)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
        cls.site = json.loads((cls.out / "site.json").read_text(encoding="utf-8"))
        cls.albums = {a["slug"]: a for a in json.loads((cls.out / "data" / "gallery.json").read_text(encoding="utf-8"))["albums"]}

    @classmethod
    def env(cls):
        env = {k: v for k, v in os.environ.items() if not k.startswith("FTREE_")}
        return {**env, "FTREE_ROOT": str(cls.root), "FTREE_ENV_FILE": str(cls.root.parent / "no-env"), "FFMPEG": FFMPEG}

    @classmethod
    def export(cls, albums, out=None, *args):
        (cls.tree / "albums.toml").write_text(albums, encoding="utf-8")
        return subprocess.run([str(TOOLS / "py"), str(TOOLS / "scripts" / "site_export.py"), *args], cwd=cls.root,
                              env={**cls.env(), "FTREE_SITE_EXPORT": str(out or cls.out)}, capture_output=True, text=True)

    def copy_of(self, slug):
        return self.out / self.albums[slug]["videos"][0]["url"][1:]

    def test_album_of_one_video_without_photos(self):
        a = self.albums["prazdnik"]
        self.assertEqual((a["kind"], a["year"], a["photos"], len(a["videos"])), ("theme", 1985, [], 1))
        for k in ("url", "thumb"):
            self.assertTrue((self.out / a["videos"][0][k][1:]).stat().st_size)

    def test_family_shot_by_exact_name(self):
        (p,) = self.albums["plenka"]["photos"]
        self.assertEqual(p["year"], 1985, "год — самого снимка, а не альбома")
        self.assertTrue((self.out / p["url"][1:]).exists() and (self.out / p["thumb"][1:]).exists())

    def test_video_named_only_in_album_is_closed(self):
        closed, opened = (self.albums[s]["videos"][0] for s in ("prazdnik", "plenka"))
        self.assertEqual((closed["private"], opened["private"]), (True, False))
        for k in ("url", "thumb"):
            self.assertIn(closed[k], self.site["private_files"], "видео и заставка — вместе")
            self.assertNotIn(opened[k], self.site["private_files"])

    @unittest.skipUnless(node(), "нет Node")
    def test_login_check_guards_album_video(self):
        script = self.tmp / "visit.mjs"
        script.write_text(VISIT, encoding="utf-8")
        paths = [self.albums[s]["videos"][0][k] for s in ("prazdnik", "plenka") for k in ("url", "thumb")]
        r = subprocess.run([node(), str(script), str(SITE_MJS), str(self.out / "site.json"), str(self.tmp / "mw")],
                           input=json.dumps(paths), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout)
        self.assertEqual([got[p] for p in paths], [[403, 200], [403, 200], [200, 200], [200, 200]], "[без входа, после входа]")

    @unittest.skipUnless(node() and (WEB / "node_modules" / "ajv").exists(), "нет Node или библиотек сайта")
    def test_data_fits_schema(self):
        r = subprocess.run([node(), str(WEB / "scripts" / "check-data.mjs"), str(self.out / "data")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])

    def test_ready_mp4_is_copied_without_hidden_marks(self):
        copy = self.copy_of("prazdnik")
        self.assertEqual(packets(copy), packets(self.folder / FILM))
        data = copy.read_bytes()
        self.assertLess(data.index(b"moov"), data.index(b"mdat"), "оглавление впереди: играет, не дожидаясь конца файла")
        for mark in (b"+52.1234", "СЕКРЕТ".encode(), "ТАЙНА".encode()):
            self.assertIn(mark, (self.folder / FILM).read_bytes())
            self.assertNotIn(mark, data)

    def test_squeezed_copy_of_ready_mp4_is_replaced(self):
        """В выгрузке лежит свежая по дате копия, сжатая до 640 точек старой версией, — на сайт идёт копия без пережатия."""
        out = self.tmp / "old"
        folder = out / "media" / "v"
        folder.mkdir(parents=True)
        name = self.copy_of("prazdnik").name.replace("_asis.mp4", "")
        ff("-i", self.folder / FILM, "-vf", "scale=640:-2", "-c:v", "libx264", folder / f"{name}.mp4")
        shutil.copy(self.out / self.albums["prazdnik"]["videos"][0]["thumb"][1:], folder)
        for turn in range(2):  # второй раз — копия уже есть, заново её не делаем
            r = self.export(ALBUMS, out)
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            (copy,) = [f for f in folder.glob("*.mp4") if f.name.startswith(name)]
            self.assertEqual(packets(copy), packets(self.folder / FILM), "старой сжатой копии больше нет")
            made = copy.stat().st_mtime_ns if turn == 0 else made
        self.assertEqual(copy.stat().st_mtime_ns, made)

    def test_length_and_frame_size(self):
        v = self.albums["prazdnik"]["videos"][0]
        self.assertEqual((round(v["seconds"]), v["width"], v["height"]), (1, 960, 540))

    def test_poster_frame(self):
        """Красный титр 11 с (больше 50 кадров, из которых выбирает ffmpeg), дальше синее. Сама — синий кадр, по poster_at — названный; новая секунда — новый файл заставки,
        а видео заново не делается. Альбом главнее карточки; непонятная или лишняя секунда останавливает выгрузку."""
        name, out, card = "Титр_1990.mov", self.tmp / "poster", self.tree / "sources" / "Титр.md"
        ff("-f", "lavfi", "-i", "color=red:size=160x90:rate=5:duration=11", "-f", "lavfi", "-i", "color=blue:size=160x90:rate=5:duration=40",
           "-filter_complex", "concat=n=2", "-c:v", "libx264", self.folder / name)
        self.addCleanup((self.folder / name).unlink)
        self.addCleanup(card.unlink)
        code = f"import json, site_export as b; v = b.video({name!r}); print(json.dumps([v['url'], v['poster']]))"

        def run(album="", source=""):
            card.write_text(SOURCE.replace("vid-002-aaa-002", "vid-003-aaa-003").replace(OPENED, name).replace("media_open", source + "media_open"), encoding="utf-8")
            (self.tree / "albums.toml").write_text(f'[[album]]\nslug = "t"\nru = "Титр"\nyear = 1990\nvideos = ["{name}"]\n{album}', encoding="utf-8")
            return subprocess.run([str(TOOLS / "py"), "-c", code], cwd=TOOLS / "scripts", env={**self.env(), "FTREE_SITE_EXPORT": str(out)},
                                  capture_output=True, text=True)
        posters, made = set(), set()
        for album, source, want in (("", "", "blue"), ("poster_at = 0.5", "", "red"), ('poster_at = "0:15"', "poster_at: 1\n", "blue"), ("", "poster_at: 1\n", "red")):
            with self.subTest(album=album, source=source):
                r = run(album, source)
                self.assertEqual(r.returncode, 0, r.stderr[-1500:])
                url, poster = json.loads(r.stdout.splitlines()[-1])
                with Image.open(out / poster) as im:
                    red, _, blue = im.convert("RGB").getpixel((80, 45))
                self.assertEqual("red" if red > blue else "blue", want)
                posters.add(poster)
                made.add((out / url).stat().st_mtime_ns)
        self.assertEqual((len(posters), len(made)), (4, 1))
        for album in ('poster_at = "потом"', "poster_at = [1, 2]", "poster_at = 99"):
            r = run(album)
            self.assertNotEqual(r.returncode, 0, album)
            self.assertIn("poster_at = ", r.stderr)

    def test_too_big_copy_is_squeezed_as_before(self):
        """Копия без пережатия вдруг больше предела — вместо неё сжатая, и она в пределе."""
        size = (self.folder / FILM).stat().st_size
        code = ("import site_export as b; b.video_ready = lambda *_: True; b.MAX_FILE = " + str(size // 2)
                + f"; v = b.video({FILM!r}); print(v and v['url'])")
        out = self.tmp / "squeezed"
        r = subprocess.run([str(TOOLS / "py"), "-c", code], cwd=TOOLS / "scripts", env={**self.env(), "FTREE_SITE_EXPORT": str(out)},
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        copy = out / r.stdout.split()[-1]
        self.assertLessEqual(copy.stat().st_size, size // 2)
        self.assertNotEqual(packets(copy), packets(self.folder / FILM))

    def test_only_ready_files_are_copied(self):
        line = "Input #0, mov,mp4\n  Stream #0:0[0x1](und): Video: {} (High) (avc1 / 0x31637661), {}(tv, progressive), 960x540\n"
        sound = "  Stream #0:1[0x2](und): Audio: {} (LC), 48000 Hz\n"
        cases = [(FILM, line.format("h264", "yuv420p") + sound.format("aac"), True), (FILM, line.format("h264", "yuv420p"), True),
                 (FILM, line.format("hevc", "yuv420p"), False), (FILM, line.format("h264", "yuv420p10le"), False),
                 (FILM, line.format("h264", "yuv420p") + sound.format("mp3"), False), (SHOT, line.format("h264", "yuv420p"), False)]
        code = ("import json, sys, site_export as b; from pathlib import Path; "
                "print(json.dumps([b.video_ready(Path(p), i) for p, i in json.load(sys.stdin)]))")
        r = subprocess.run([str(TOOLS / "py"), "-c", code], cwd=TOOLS / "scripts", env=self.env(), capture_output=True, text=True,
                           input=json.dumps([(str(self.folder / n), i) for n, i, _ in cases]))
        self.assertEqual(json.loads(r.stdout.splitlines()[-1]), [want for *_, want in cases], r.stderr[-1500:])

    def test_mistakes_in_albums_stop_the_export(self):
        card = sorted((self.tree / "people").glob("*.md"))[0]
        text = card.read_text(encoding="utf-8")
        self.addCleanup(card.write_text, text, encoding="utf-8")
        head = '[[album]]\nslug = "x"\nru = "Икс"\n'
        living = text.replace("---\n", f'---\nmedia:\n  - "[[{SCAN}]]"\n', 1)
        living = "".join(x for x in living.splitlines(True) if not x.startswith(("born:", "died:"))).replace("---\n", "---\nborn: 1990\n", 1)
        for albums, said, body in ((head + 'year = 1985\nvideos = ["нет.mp4"]', "нет видео «нет.mp4»", text),
                                   (head + 'shots = ["нет.jpg"]', "нет снимка «нет.jpg»", text),
                                   (head + f'videos = ["{FILM}"]', "нужен год события", text),
                                   (head + f'shots = ["{SCAN}"]', "закрыт паролем", living)):
            with self.subTest(said):
                card.write_text(body, encoding="utf-8")
                r = self.export(albums, self.tmp / "broken")
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(said, r.stderr)
                if "нет." not in albums:  # год и закрытый скан проверяем и без медиа
                    r = self.export(albums, self.tmp / "broken", "--data")
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(said, r.stderr)

    def test_data_only_needs_no_media(self):
        """Чистая копия коммита (GitHub, проверка перед push): медиа нет или на его месте пустышки — данные собираются."""
        for name in ("нет.mp4", "нет.jpg"):
            self.addCleanup((self.folder / name).unlink, missing_ok=True)
        albums = ('[[album]]\nslug = "x"\nru = "Икс"\nyear = 1985\nvideos = ["нет.mp4"]\nshots = ["нет.jpg"]\n'
                  f'[[album]]\nslug = "y"\nru = "Игрек"\nshots = ["{SHOT}", "нет.jpg"]\n')
        for stubs in (False, True):
            with self.subTest(stubs=stubs):
                if stubs:
                    for name in ("нет.mp4", "нет.jpg"):
                        (self.folder / name).touch()
                out = self.tmp / f"data-{stubs}"
                r = self.export(albums, out, "--data")
                self.assertEqual(r.returncode, 0, r.stderr[-1500:])
                got = json.loads((out / "data" / "gallery.json").read_text(encoding="utf-8"))["albums"]
                self.assertEqual([(a["slug"], len(a["photos"])) for a in got], [("y", 1)], "пустого альбома нет, остальное на месте")


if __name__ == "__main__":
    unittest.main()
