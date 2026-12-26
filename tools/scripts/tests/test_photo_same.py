"""photo_same.py на нарисованных картинках: семейных снимков в репозитории нет и быть не должно.

Нужен OpenCV. Его нет в окружении скриптов — тогда эти же тесты запускает Python окружения для фото; нет и его — пропуск.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец, не живое
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paths  # noqa: E402

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None

if cv2 is None:
    PHOTO_PY = paths.PHOTO_VENV / "bin" / "python"

    class InPhotoVenv(unittest.TestCase):
        @unittest.skipUnless(PHOTO_PY.exists(), "нет OpenCV: окружение для фото не поставлено (tools/setup/photo.sh)")
        def test_all(self):
            r = subprocess.run([str(PHOTO_PY), __file__], capture_output=True, text=True, timeout=600)
            self.assertEqual(r.returncode, 0, r.stderr[-4000:])
            self.assertIn("OK", r.stderr)
else:
    import _photo_align as al
    import _photo_merge as pm
    import photo_same as ps

    H, W = 900, 700

    def noise(seed, scale, shape=(H, W)):
        rnd = np.random.default_rng(seed).normal(size=(shape[0] // scale + 2, shape[1] // scale + 2)).astype("f4")
        return cv2.resize(rnd, shape[::-1], interpolation=cv2.INTER_CUBIC)

    def figure(img, x, y, seed=5):
        """«Человек»: пятно со своим рисунком — чтобы было видно, на месте ли он."""
        shape = np.zeros(img.shape, "u1")
        cv2.ellipse(shape, (x, y), (75, 95), 0, 0, 360, 1, -1)
        cv2.rectangle(shape, (x - 110, y + 80), (x + 110, y + 330), 1, -1)
        own = np.roll(150 + 28 * noise(seed, 9) + 22 * noise(seed + 1, 30), (y - 300, x - 300), (0, 1))
        img[shape > 0] = own[shape > 0]

    def scene(x=300, y=300, seed=1, person=5):
        img = 120 + 24 * noise(seed, 8) + 26 * noise(seed + 50, 40)
        rnd = np.random.default_rng(seed)
        for _ in range(25):
            a, b = rnd.integers(0, W, 2), rnd.integers(0, H, 2)
            cv2.line(img, (int(a[0]), int(b[0])), (int(a[1]), int(b[1])), float(rnd.integers(40, 210)), 3)
        figure(img, x, y, person)
        return np.clip(img, 5, 235)

    def shoot(img, tilt=0., seed=0, light=0.):
        """Переснять карточку: наклон, своё освещение, шум."""
        h, w = img.shape
        d = tilt * w
        M = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]),
                                        np.float32([[d, d * .5], [w - d * .3, 0], [w, h - d], [0, h - d * .2]]))
        out = cv2.warpPerspective(img.astype("f4"), M, (w, h), borderMode=cv2.BORDER_REPLICATE)
        out = out * (1 + light * np.linspace(-1, 1, w, dtype="f4")) + np.random.default_rng(seed).normal(0, 2, out.shape)
        return np.clip(out, 0, 255).astype("u1")

    def glare(img, x, y, r):
        yy, xx = np.mgrid[0:img.shape[0], 0:img.shape[1]]
        k = np.clip(1.6 - 1.6 * np.hypot(xx - x, yy - y) / r, 0, 1)
        return np.clip(img * (1 - k) + 255 * k, 0, 255).astype("u1")

    def form(seed):
        """Бланк: одинаковые линейки и печатные слова, вписанное — своё у каждого."""
        img = np.full((H, W), 225, "f4") + 2 * noise(77, 6)
        for i in range(9):
            y = 120 + i * 85
            cv2.line(img, (60, y), (W - 60, y), 90, 2)
            cv2.putText(img, ["Name", "Born", "City", "Issued", "Number", "Sign", "Date", "Office", "Page"][i], (60, y - 12),
                        cv2.FONT_HERSHEY_SIMPLEX, .9, 60, 2)
        rnd = np.random.default_rng(seed)
        for i in range(9):   # «почерк»
            x = np.arange(230, W - 70, 6)
            pts = np.stack([x, 100 + i * 85 + rnd.normal(0, 13, len(x))], 1).astype("i4")
            cv2.polylines(img, [pts], False, 40, 3)
        cv2.rectangle(img, (480, 640), (640, 840), 120, -1)
        cv2.circle(img, (560, 720), 45, float(rnd.integers(150, 230)), -1)
        img[640:840, 480:640] += 25 * noise(seed + 9, 12)[640:840, 480:640]
        return img

    def judge(a, b):
        r = ps.compare_gray(a, al.features(a), b, al.features(b))
        return ps.verdict(r)[0] if r else "none"

    class Judge(unittest.TestCase):
        """Кто это друг другу."""

        def test_retake_with_glare_and_tilt_is_same(self):
            a = shoot(scene(), .01, 1)
            b = glare(shoot(scene(), .06, 2, .25), 520, 200, 150)
            self.assertEqual(judge(a, b), "same")

        def test_compressed_copy(self):
            a = shoot(scene(), 0, 1)
            b = cv2.imdecode(cv2.imencode(".jpg", cv2.resize(a, None, fx=.8, fy=.8, interpolation=cv2.INTER_AREA),
                                          [cv2.IMWRITE_JPEG_QUALITY, 80])[1], 0)
            self.assertEqual(judge(a, b), "copy")

        def test_moved_figure_is_not_same(self):
            """Фон тот же, человек сдвинулся: кадр другой, сводить нельзя — ни сильно, ни чуть-чуть."""
            for dx in (12, 25, 60):
                with self.subTest(dx=dx):
                    self.assertIn(judge(shoot(scene(), .01, 1), shoot(scene(300 + dx), .03, 2)), ("other", "look"))

        def test_far_moved_figure_is_other(self):
            self.assertEqual(judge(shoot(scene(), .01, 1), shoot(scene(360), .03, 2)), "other")

        def test_crop_is_not_same(self):
            big = scene()
            part = cv2.resize(big[180:520, 170:430], None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
            self.assertEqual(judge(shoot(big, .01, 1), shoot(part, .02, 2)), "crop")

        def test_same_blank_is_not_same(self):
            for a, b in ((1, 2), (3, 4), (5, 6)):
                with self.subTest(a=a):
                    self.assertNotIn(judge(shoot(form(a), .01, 1), shoot(form(b), .02, 2)), ("same", "copy"))

        def test_each_bound(self):
            """Каждая граница приговора решает сама: всё хорошо, испорчено только одно."""
            good = dict(cells=300, seen=.9, corr=.97, diff=6, match=.95, clash=.02, hole=0, moved=0, face=.99, cover_a=.95, cover_b=.95)
            self.assertEqual(ps.verdict(good)[0], "same")
            for bad, want in ((dict(corr=.999, diff=1, cover_a=1, cover_b=1), "copy"), (dict(cells=10), "look"), (dict(seen=.1), "look"),
                              (dict(match=.4), "other"), (dict(clash=.3), "other"), (dict(hole=.2), "other"), (dict(moved=.03), "other"),
                              (dict(moved=.01), "look"), (dict(match=.6), "look"), (dict(clash=.2), "look"), (dict(hole=.1), "look"), (dict(face=.91), "look"),
                              (dict(cover_a=.3), "crop"), (dict(cover_a=.5, cover_b=.5), "look")):
                with self.subTest(**bad):
                    self.assertEqual(ps.verdict({**good, **bad})[0], want)

        def test_different_pictures(self):
            self.assertIn(judge(shoot(scene(seed=1), 0, 1), shoot(scene(seed=30, person=40), 0, 2)), ("none", "other"))

    class Groups(unittest.TestCase):
        def test_chain_does_not_glue(self):
            """A–B и B–C похожи, A–C — нет: в одну группу все трое не попадают, а лишняя пара не теряется."""
            got, left = ps.groups(list("abc"), {("a", "b"): "same", ("b", "c"): "same", ("a", "c"): "other"})
            self.assertEqual(([sorted(g) for g in got], left), ([["a", "b"]], [("b", "c")]))

        def test_three_together(self):
            got, left = ps.groups(list("abc"), {("a", "b"): "same", ("b", "c"): "same"}, lambda p: "same")
            self.assertEqual(([sorted(g) for g in got], left), ([["a", "b", "c"]], []))

    class Blemish(unittest.TestCase):
        """Что считать дефектом основы: замена должна лечить, а не портить."""
        SPOT = np.s_[330:370, 330:370]

        def setUp(self):
            self.wall = 150 + 2 * noise(3, 3)   # ровная стена с зерном
            self.stain = self.wall.copy()
            cv2.circle(self.stain, (350, 350), 40, 95., -1)
            self.sure = np.ones((H, W), bool)

        def found(self, a, b):
            return pm.blemishes(*[cv2.merge([np.float32(x)] * 3) for x in (a, b)], self.sure, 15)[self.SPOT].mean()

        def test_stain_on_base_goes(self):
            self.assertGreater(self.found(self.stain, self.wall), .9)

        def test_stain_on_other_is_not_taken(self):
            self.assertEqual(self.found(self.wall, self.stain), 0)

        def test_washed_out_place_is_not_clean(self):
            """На втором снимке вокруг пусто, потому что место выжжено: чистым его считать нельзя."""
            busy = 150 + 8 * noise(8, 4)
            post = busy.copy()
            post[330:370, 330:370] = 40
            self.assertGreater(self.found(post, busy), .9)
            self.assertEqual(self.found(post, 150 + noise(9, 3)), 0)

        def test_seam_must_be_quiet(self):
            """Вокруг куска снимки одинаковы — берём; расходятся рисунком — был бы виден шов, не берём."""
            mask = np.hypot(*(np.mgrid[0:H, 0:W] - 350)) < 40
            a, b = [cv2.merge([np.float32(x)] * 3) for x in (self.stain, self.wall)]
            self.assertTrue(pm.good_seams(a, b, mask, 15)[350, 350])
            self.assertFalse(pm.good_seams(a, b + np.float32(30 * noise(12, 6))[..., None], mask, 15).any())

        def test_stained_photo_scores_lower(self):
            pics = [cv2.merge([np.clip(x, 0, 255).astype("u1")] * 3) for x in (self.stain, self.wall)]
            marks = pm.rate(pics, [self.sure, self.sure], 15)
            self.assertGreater(marks[0]["dirt"], .005)
            self.assertEqual(marks[1]["dirt"], 0)
            same = dict(marks[1], dirt=marks[0]["dirt"])
            self.assertLess(pm.score(same, 1, 1), pm.score(marks[1], 1, 1) - .05)

        def test_strip_along_the_edge_is_not_a_blemish(self):
            """Полоса у края кадра — край карточки или стол, а не пятно; лампа у того же края — пятно."""
            strip, lamp = self.wall.copy(), self.wall.copy()
            strip[:30, 200:500] = 60
            cv2.circle(lamp, (350, 0), 45, 230., -1)
            for pic, want in ((strip, 0), (lamp, .9)):
                bad = pm.blemishes(*[cv2.merge([np.float32(x)] * 3) for x in (pic, self.wall)], self.sure, 15)
                self.assertGreaterEqual(bad[2:20, 330:370].mean(), want)
                self.assertTrue(want or not bad.any())

        def test_speck_goes_only_from_base(self):
            dirty = self.wall.copy()
            cv2.circle(dirty, (200, 500), 3, 230., -1)
            con = np.ones((H, W), "f4")
            a, b = np.float32(dirty), np.float32(self.wall)
            self.assertTrue(pm.specks(a, b, con, con, 15)[500, 200])
            self.assertFalse(pm.specks(b, a, con, con, 15).any())

        def test_hair_goes_whole_or_stays(self):
            """Волосок с бледными концами закрывается весь; слишком большой не трогаем совсем — половинок не бывает."""
            one = np.ones((H, W), "f4")
            for half, whole in ((22, True), (70, False)):
                hair = self.wall.copy()
                for i in range(-half, half + 1):   # середина яркая, концы бледнее
                    cv2.circle(hair, (350 + i, 350 + i // 3), 1, 174. if abs(i) > half * .5 else 240., -1)
                got = pm.specks(np.float32(hair), np.float32(self.wall), one, one, 15)
                line = [got[350 + i // 3, 350 + i] for i in range(-half, half + 1)]
                self.assertEqual((all(line), any(line)), (whole, whole), half)

        def test_hair_with_a_faint_tail_stays(self):
            """Хвост волоска почти не виден: закрыть удалось бы только середину, поэтому волосок остаётся целым."""
            one, wall = np.ones((H, W), "f4"), np.full((H, W), 150, "f4")
            hair = wall.copy()
            hair[349:352, 330:371] += 90
            self.assertTrue(pm.specks(hair, wall, one, one, 15)[350, 350])
            hair[349:352, 371:430] += 11
            self.assertFalse(pm.specks(hair, wall, one, one, 15).any())

        def test_only_dots_are_replaced_on_a_face(self):
            """Точка на лице — соринка; пятно крупнее восьмой доли лица и точка в стороне сюда не относятся."""
            mask = np.zeros((H, W), bool)
            mask[300:310, 300:310] = mask[340:380, 300:340] = mask[600:610, 600:610] = True
            got = pm.small_on_faces(mask, [(240, 240, 160, 200)])
            self.assertEqual((got[305, 305], got[360, 320], got[605, 605]), (True, False, False))

    class OnDisk(unittest.TestCase):
        def setUp(self):
            self.tmp = tempfile.TemporaryDirectory()
            self.addCleanup(self.tmp.cleanup)
            self.dir = Path(self.tmp.name).resolve()
            old = ps.CACHE
            ps.CACHE = self.dir / "cache" / "photo_same"
            env = unittest.mock.patch.dict(os.environ, FTREE_CACHE=str(self.dir / "cache"))   # для процессов, которых зовёт find
            env.start()
            self.addCleanup(env.stop)
            self.addCleanup(setattr, ps, "CACHE", old)
            find_faces = al.faces
            al.faces = lambda img: []   # нарисованных лиц распознавание не знает; где нужно, тест подставит рамку сам
            self.addCleanup(setattr, al, "faces", find_faces)

        def put(self, name, img):
            f = self.dir / name
            cv2.imwrite(str(f), img, [cv2.IMWRITE_JPEG_QUALITY, 96])
            return f

        def merge(self, *files, checked=False):
            out, said = self.dir / "out" / "one.jpg", io.StringIO()
            with contextlib.redirect_stdout(said):
                code = pm.command(list(files), out, checked)
            return code, said.getvalue(), cv2.imread(str(out), 0) if out.exists() else None

        def test_glare_goes_and_sources_stay(self):
            clean = shoot(scene(), 0, 1)
            a, b = self.put("a.jpg", glare(clean, 520, 200, 130)), self.put("b.jpg", glare(shoot(scene(), .02, 2, .1), 150, 750, 130))
            before = a.read_bytes(), b.read_bytes()
            code, said, got = self.merge(a, b)
            self.assertEqual(code, 0, said)
            self.assertEqual((a.read_bytes(), b.read_bytes()), before)
            truth = clean if "→ a.jpg" in said else shoot(scene(), .02, 3, .1)
            x, y = (520, 200) if "→ a.jpg" in said else (150, 750)
            spot = np.s_[y - 60:y + 60, x - 60:x + 60]
            near = np.corrcoef(cv2.GaussianBlur(got, (0, 0), 2)[spot].ravel(), cv2.GaussianBlur(truth, (0, 0), 2)[spot].ravel())[0, 1]
            self.assertGreater(near, .9, said)
            for tail in ("_карта.png", "_сравнение.jpg"):
                self.assertTrue((self.dir / "out" / f"one{tail}").exists())

        def test_face_comes_from_one_photo(self):
            """Блик задел край лица: на карте внутри лица — один источник, границы через лицо нет."""
            a, b = self.put("a.jpg", glare(shoot(scene(), 0, 1), 400, 300, 120)), self.put("b.jpg", glare(shoot(scene(), .01, 2), 150, 780, 160))
            al.faces = lambda img: [(225, 205, 150, 190)]
            _, who, _, _, _ = pm.merge([a, b])
            self.assertEqual(len(np.unique(who[230:380, 250:350])), 1)
            self.assertGreater(len(np.unique(who)), 1)

        def test_dot_on_a_face_goes(self):
            """Точка на лице закрыта с другого снимка, остальное лицо — своё."""
            dirty = shoot(scene(), 0, 1)
            cv2.circle(dirty, (330, 330), 4, (30, 50, 90), -1)
            a, b = self.put("a.jpg", glare(dirty, 150, 780, 110)), self.put("b.jpg", shoot(scene(), 0, 2))
            al.faces = lambda img: [(225, 205, 150, 190)]
            _, who, _, _, _ = pm.merge([a, b], chosen=0)
            self.assertEqual(who[330, 330], 1)
            self.assertLess((who[210:390, 230:370] == 1).mean(), .05)

        def test_colour_blot_leaves_the_drawing(self):
            """Цветная клякса поверх рисунка: цвет уходит, а рисунок и зерно остаются от основы."""
            clean, other = [cv2.merge([shoot(scene(), 0, n)] * 3) for n in (1, 2)]
            blot = clean.astype("f4")
            spot = cv2.GaussianBlur(np.float32(np.hypot(*(np.mgrid[0:clean.shape[0], 0:clean.shape[1]] - 500)) < 28), (0, 0), 3)
            blot += spot[..., None] * np.float32([45, -30, -15])
            a = self.put("a.png", np.clip(blot, 0, 255).astype("u1"))
            b = self.put("b.png", other)
            res, _, _, _, report = pm.merge([a, b], chosen=0)
            here = np.s_[480:520, 480:520]
            tint = lambda x: (x[here].astype("f4") - x[here].mean(2, keepdims=True)).mean((0, 1))
            self.assertLess(np.abs(tint(res) - tint(clean)).max(), 6)
            grey = [x[here].mean(2) - x[here].mean() for x in (res.astype("f4"), np.clip(blot, 0, 255))]
            if report["taken"][1]["places"] == 0:   # взят только оттенок — рисунок обязан быть свой
                self.assertLess(np.abs(grey[0] - grey[1]).mean(), 2)

        def test_tint_of_a_large_thing_stays(self):
            """Большая вещь другого оттенка — другой свет при съёмке, а не клякса: цвет не трогаем."""
            clean, other = [cv2.merge([shoot(scene(), 0, n)] * 3) for n in (1, 2)]
            tinted = clean.astype("f4")
            tinted[480:560, 200:560] += np.float32([25, -15, -10])
            a, b = self.put("a.png", np.clip(tinted, 0, 255).astype("u1")), self.put("b.png", other)
            with self.assertRaises(pm.Refuse):
                pm.merge([a, b], chosen=0)

        def test_every_point_has_one_source(self):
            """Итог в заменённом месте — рисунок другого снимка с плавной поправкой света, а не среднее двух."""
            a, b = self.put("a.jpg", glare(shoot(scene(), 0, 1), 520, 200, 130)), self.put("b.jpg", glare(shoot(scene(), .01, 2, .2), 150, 780, 130))
            res, who, base, laid, _ = pm.merge([a, b])
            for j, img in laid.items():
                part = who == j
                gap = (cv2.cvtColor(res, cv2.COLOR_BGR2GRAY).astype("f4") - cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
                rough = np.abs(gap - cv2.GaussianBlur(gap, (0, 0), 3))[cv2.erode(part.astype("u1"), np.ones((25, 25))) > 0]
                self.assertLess(float(np.median(rough)), 1.5, f"снимок {j}")

        def test_other_expression_is_refused(self):
            """Всё совпало, кроме лица: выражение другое. Не повтор, и свести нельзя даже с --checked."""
            other = scene()
            other[265:320, 265:335] = scene(person=60)[265:320, 265:335]
            a, b = self.put("a.jpg", shoot(scene(), 0, 1)), self.put("b.jpg", shoot(other, .01, 2))
            al.faces = lambda img: [(250, 240, 100, 100)]
            grays = [al.gray(p) for p in (a, b)]
            self.assertEqual(judge(*grays), "look")
            code, said, got = self.merge(a, b, checked=True)
            self.assertEqual((code, got), (1, None))
            self.assertIn("лицо", said)

        def test_base_can_be_chosen_by_eye(self):
            a, b = self.put("a.jpg", glare(shoot(scene(), 0, 1), 520, 200, 130)), self.put("b.jpg", glare(shoot(scene(), .02, 2, .1), 150, 750, 130))
            self.assertEqual([pm.merge([a, b], chosen=k)[2] for k in (0, 1)], [0, 1])

        def test_two_prints_are_named(self):
            a, b = self.put("a.jpg", glare(shoot(scene(), 0, 1), 520, 200, 130)), self.put("b.jpg", glare(shoot(scene(), .02, 2, .1), 150, 750, 130))
            said, names = io.StringIO(), []
            real, pm.sheet = pm.sheet, lambda tiles, out: names.extend(t for t, _ in tiles)
            self.addCleanup(setattr, pm, "sheet", real)
            with contextlib.redirect_stdout(said):
                self.assertEqual(pm.command([a, b], self.dir / "two.jpg", False, True), 0, said.getvalue())
            self.assertIn("итог — из двух разных отпечатков", names)

        def test_nothing_to_gain(self):
            code, said, got = self.merge(self.put("a.jpg", shoot(scene(), 0, 1)), self.put("b.jpg", shoot(scene(), .01, 2)))
            self.assertEqual((code, got), (1, None))
            self.assertIn("незачем", said)

        def test_other_shot_is_refused(self):
            """Другой кадр не сводим даже с --checked."""
            code, said, got = self.merge(self.put("a.jpg", shoot(scene(), 0, 1)), self.put("b.jpg", shoot(scene(360), .01, 2)), checked=True)
            self.assertEqual((code, got), (1, None), said)
            self.assertIn("другой кадр", said)

        def test_lamp_at_the_edge_goes(self):
            """Лампа у верхнего края: вокруг неё сверху сверять нечего, но с боков снимки совпали."""
            clean = shoot(scene(), 0, 1)
            a, b = self.put("a.jpg", glare(clean, 400, 10, 230)), self.put("b.jpg", shoot(scene(), 0, 2))
            res, who, _, _, _ = pm.merge([a, b], chosen=0)
            self.assertGreater((who[:60, 370:430] == 1).mean(), .95)

        def test_soft_shadow_is_evened(self):
            """Тень от руки на трети лучшего снимка: пиксели остаются свои, тень слабеет хотя бы на треть."""
            yy, xx = np.mgrid[0:H, 0:W]
            shade = 1 - .45 * np.exp(-(((xx - 180) / 170.)**2 + ((yy - 250) / 200.)**2))
            clean = shoot(scene(), 0, 1)
            a = self.put("a.jpg", np.clip(clean * shade, 0, 255).astype("u1"))
            b = self.put("b.jpg", cv2.GaussianBlur(shoot(scene(), .01, 2), (0, 0), 1.6))   # ровный, но мягкий
            res, _, base, _, rep = pm.merge([a, b])
            self.assertEqual(base, 0)
            self.assertGreater(rep["light"], .08)
            spot = np.s_[200:300, 130:230]
            gap = [abs(float(x[spot].mean()) - float(clean[spot].mean())) for x in (cv2.imread(str(a), 0), cv2.cvtColor(res, cv2.COLOR_BGR2GRAY))]
            self.assertLess(gap[1], .65 * gap[0], gap)

        def test_never_writes_over(self):
            a, b = self.put("a.jpg", shoot(scene(), 0, 1)), self.put("b.jpg", shoot(scene(), .01, 2))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(pm.command([a, b], a, False), 2)
                self.assertEqual(pm.command([a, b], paths.SOURCES / "x.jpg", False), 2)

        def test_find_and_new(self):
            d = self.dir / "photos"
            d.mkdir()
            self.put("photos/a.jpg", shoot(scene(), 0, 1))
            self.put("photos/b.jpg", glare(shoot(scene(), .03, 2), 520, 200, 120))
            self.put("photos/c.jpg", shoot(scene(seed=30, person=40), 0, 3))
            (d / "bad.jpg").write_bytes(b"not a picture")
            res = ps.find([d], [], 2, say=lambda *a, **k: None)
            names = [sorted(Path(f).name for f in g["files"]) for g in res["groups"]["same"]]
            self.assertEqual(names, [["a.jpg", "b.jpg"]])
            self.assertEqual([Path(p).name for p, _ in res["broken"]], ["bad.jpg"])
            # снимок удалили: память о сверенных парах не пропадает, старые со старыми заново не сверяются
            gone = self.put("photos/gone.jpg", shoot(scene(seed=90, person=20), 0, 6))
            quiet = {"say": lambda *a, **k: None}
            ps.find([d], [], 2, **quiet)
            gone.unlink()
            memo = ps.CACHE / f"v{ps.VERSION}" / "rough.json"
            before = memo.read_text()
            self.put("photos/late.jpg", shoot(scene(seed=95, person=25), 0, 7))
            ps.find([d], [], 2, **quiet)
            self.assertEqual(len(json.loads(memo.read_text())["keys"]), len(json.loads(before)["keys"]) + 1)
            new = self.put("new.jpg", glare(shoot(scene(seed=30, person=40), .03, 4), 200, 200, 100))
            res = ps.find([d], [new], 2, say=lambda *a, **k: None)
            self.assertEqual([sorted(Path(f).name for f in g["files"]) for g in res["groups"]["same"]], [["c.jpg", "new.jpg"]])


if __name__ == "__main__":
    unittest.main()
