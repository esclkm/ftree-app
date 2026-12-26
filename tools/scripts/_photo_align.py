"""Общее для photo_same.py: прочитать снимок, положить один на другой, сравнить по клеткам. Сам не запускается.

Как снимок кладут на снимок: общие точки (SIFT) дают наклон и масштаб, потом сетка клеток — плавный изгиб бумаги. Плавный
изгиб двигает соседние клетки почти одинаково; сдвинувшаяся голова или рука так не ложится и остаётся «дырой».
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

for _v in ("OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "OMP_NUM_THREADS"):
    os.environ.setdefault(_v, "1")   # иначе каждый процесс берёт все ядра, и Mac задыхается
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

import paths  # noqa: E402

cv2.setNumThreads(1)
WORK = 1000          # длинная сторона, на которой сверяем пару
CELL, STEP = 48, 20  # клетка сверки и шаг между клетками, точек
MIN_POINTS = 12      # меньше общих точек — снимки не сошлись


def open_image(path: Path) -> Image.Image:
    """Снимок так, как его видит человек (поворот из служебных данных учтён). HEIC — через sips, он есть на Mac."""
    path = Path(path)
    if path.suffix.lower() in (".heic", ".heif"):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "x.png"
            subprocess.run(["sips", "-s", "format", "png", str(path), "--out", str(out)], check=True, capture_output=True)
            im = Image.open(out)
            im.load()
    else:
        im = Image.open(path)
    return ImageOps.exif_transpose(im)


def gray(path: Path, side: int = WORK) -> np.ndarray:
    im = open_image(path).convert("L")
    im.thumbnail((side, side), Image.LANCZOS)
    return np.asarray(im)


def features(g: np.ndarray, count: int = 2000):
    """Точки снимка и их описания; сильные — первыми. Пустой снимок — пустые массивы."""
    even = cv2.createCLAHE(3, (8, 8)).apply(g)
    kp, d = cv2.SIFT_create(count).detectAndCompute(even, None)
    if d is None:
        return np.zeros((0, 2), "f4"), np.zeros((0, 128), "f4")
    order = np.argsort([-k.response for k in kp])[:count]
    d = d[order]
    d = np.sqrt(d / (d.sum(1, keepdims=True) + 1e-6)).astype("f4")
    return np.float32([kp[i].pt for i in order]), d


def homography(fa, fb):
    """Как второй снимок ложится на первый: (матрица, число общих точек) или (None, n)."""
    (ka, da), (kb, db) = fa, fb
    if len(ka) < MIN_POINTS or len(kb) < MIN_POINTS:
        return None, 0
    near = da @ db.T
    two = np.argpartition(-near, 1, 1)[:, :2]
    val = np.take_along_axis(near, two, 1)
    order = np.argsort(-val, 1)
    two, val = np.take_along_axis(two, order, 1), np.take_along_axis(val, order, 1)
    dist = np.sqrt(np.maximum(0, 2 - 2 * val))
    good = dist[:, 0] < .8 * dist[:, 1]
    if good.sum() < MIN_POINTS:
        return None, int(good.sum())
    cv2.setRNGSeed(1)   # один и тот же ответ при каждом запуске
    H, ok = cv2.findHomography(kb[two[good, 0]], ka[good], cv2.USAC_MAGSAC, 4, maxIters=5000, confidence=.999)
    n = int(ok.sum()) if ok is not None else 0
    if H is None or n < MIN_POINTS or not .01 < abs(np.linalg.det(H[:2, :2])) < 100:
        return None, n
    return H, n


def _basis(x, y, h, w):
    x, y = x / w * 2 - 1, y / h * 2 - 1
    return np.stack([np.ones_like(x), x, y, x * x, x * y, y * y, x**3, x * x * y, x * y * y, y**3], -1)


def even_light(g: np.ndarray, blur: float = 2.5):
    """Снимок без медленных перепадов света и его местный контраст."""
    f = cv2.GaussianBlur(g.astype("f4"), (0, 0), blur)
    f -= cv2.GaussianBlur(f, (0, 0), 22)
    s = np.sqrt(np.maximum(cv2.GaussianBlur(f * f, (0, 0), 22), 0))
    return f / (s + 2), s


def cells(a, b, mask, size=CELL, reach=16, step=STEP):
    """Клетки первого снимка на втором. Столбцы: x, y, сдвиг x, сдвиг y, лучшее сходство в пределах reach, сходство на
    своём месте (±2 точки), контраст первого, контраст второго. Клетки, где пусто на обоих, не считаем."""
    (A, sa), (B, sb) = a, b
    out = []
    for y in range(reach, A.shape[0] - size - reach, step):
        for x in range(reach, A.shape[1] - size - reach, step):
            if not mask[y - reach:y + size + reach:8, x - reach:x + size + reach:8].all():
                continue
            ea, eb = sa[y:y + size, x:x + size].mean(), sb[y:y + size, x:x + size].mean()
            if max(ea, eb) < 5:
                continue
            r = cv2.matchTemplate(B[y - reach:y + size + reach, x - reach:x + size + reach], A[y:y + size, x:x + size],
                                  cv2.TM_CCOEFF_NORMED)
            _, best, _, at = cv2.minMaxLoc(r)
            out.append((x + size / 2, y + size / 2, at[0] - reach, at[1] - reach, best,
                        r[reach - 2:reach + 3, reach - 2:reach + 3].max(), ea, eb))
    return np.array(out, "f4").reshape(-1, 8)


def _fit_bend(P, h, w):
    good = (P[:, 4] > .75) & (np.minimum(P[:, 6], P[:, 7]) >= 4)
    if good.sum() < 20:
        return None
    B, D = _basis(P[:, 0], P[:, 1], h, w), P[:, 2:4]
    calm = .05 * np.diag([0, 0, 0] + [1] * 7)   # без нужды не гнуть
    weight = good.astype("f8")
    for i in range(25):
        q = np.sqrt(weight)[:, None]
        C = np.linalg.lstsq(np.r_[B * q, calm], np.r_[D * q, np.zeros((10, 2))], rcond=None)[0]
        off = np.hypot(*(D - B @ C).T)
        weight = good / (1 + (off / max(2, 8 * .7**i))**2)**2
    return C


def positions(H, bend, shape, scale_a=1., scale_b=1., rows=None):
    """Для каждой точки первого снимка — где она на втором (карты для cv2.remap). scale — во сколько раз полный снимок
    больше того, на котором считали H и изгиб."""
    h, w = shape
    y0, y1 = rows or (0, h)
    yy, xx = np.mgrid[y0:y1, 0:w].astype("f4")
    xx, yy = xx / scale_a, yy / scale_a
    if bend is not None and np.any(bend):
        f = (_basis(xx.ravel(), yy.ravel(), h / scale_a, w / scale_a) @ bend).astype("f4")
        xx, yy = xx + f[:, 0].reshape(xx.shape), yy + f[:, 1].reshape(xx.shape)
    G = np.linalg.inv(H)
    d = G[2, 0] * xx + G[2, 1] * yy + G[2, 2]
    d = np.where(np.abs(d) < 1e-6, 1e-6, d)
    u = (G[0, 0] * xx + G[0, 1] * yy + G[0, 2]) / d * scale_b
    v = (G[1, 0] * xx + G[1, 1] * yy + G[1, 2]) / d * scale_b
    return u.astype("f4"), v.astype("f4")


def lay(img, u, v, edge=4, how=cv2.INTER_LINEAR):
    """Снимок, переложенный по картам, и где он на самом деле есть."""
    h, w = img.shape[:2]
    return cv2.remap(img, u, v, how, borderMode=cv2.BORDER_REPLICATE), (u > edge) & (v > edge) & (u < w - 1 - edge) & (v < h - 1 - edge)


def align(ga, gb, H):
    """Плавный изгиб поверх наклона. Возвращает (второй на месте первого, где он есть, изгиб)."""
    a, bend = even_light(ga), np.zeros((10, 2))
    for reach in (26, 12):
        w, m = lay(gb, *positions(H, bend, ga.shape))
        P = cells(a, even_light(w), m, 56, reach, 28)
        more = _fit_bend(P, *ga.shape) if len(P) >= 20 else None
        if more is None:
            break
        bend = bend + more
    w, m = lay(gb, *positions(H, bend, ga.shape))
    return w, m, bend


def compare(ga, gb, H) -> dict:
    """Числа, по которым решают, один ли это кадр. Доли — от клеток, где есть что сравнивать.

    match   — клетка легла на своё место; clash — на обоих снимках чёткие детали, но разные (свет этого не объяснит);
    hole    — самое большое сплошное пятно таких клеток внутри кадра (у края — рамка, стол, соседняя страница);
    moved   — доля клеток в пятнах, содержимое которых нашлось рядом, на другом месте: человек сдвинулся;
    cover_a, cover_b — какая доля каждого снимка есть на другом; seen — на какой доле общей площади есть что сравнивать."""
    w, m, _ = align(ga, gb, H)
    a, b = even_light(ga), even_light(w)
    P = cells(a, b, m)
    room = sum(m[y - 16:y + CELL + 16:8, x - 16:x + CELL + 16:8].all()
               for y in range(16, ga.shape[0] - CELL - 16, STEP) for x in range(16, ga.shape[1] - CELL - 16, STEP))
    out = {"cover_a": float(m.mean()), "cover_b": _back_cover(H, ga.shape, gb.shape), "cells": len(P),
           "seen": len(P) / max(1, room), "match": 0., "clash": 0., "hole": 0., "moved": 0., "corr": 0., "diff": 255.}
    out["corr"], out["diff"] = _tone(ga, w, m)
    if len(P) < 20:
        return out
    both = np.minimum(P[:, 6], P[:, 7]) >= 4
    here = P[:, 5]
    out["match"] = float((both & (here > .75)).sum() / max(1, both.sum()))
    ok = here > .75
    if ok.sum() < 10:
        out["clash"] = 1.
        return out
    ra, rb = P[:, 6] / np.median(P[ok, 6]), P[:, 7] / np.median(P[ok, 7])
    bad = (here < .6) & (np.minimum(ra, rb) > .3) & (np.abs(np.log2(ra / np.maximum(rb, 1e-3))) < 1)
    out["clash"] = float(bad.mean())
    gx, gy = ((P[:, 0] - 40) // STEP).astype(int), ((P[:, 1] - 40) // STEP).astype(int)
    grid = np.zeros((gy.max() + 3, gx.max() + 3), "u1")
    grid[gy[bad] + 1, gx[bad] + 1] = 1
    have = np.zeros_like(grid)
    have[gy + 1, gx + 1] = 1
    inner = cv2.erode(cv2.morphologyEx(have, cv2.MORPH_CLOSE, np.ones((5, 5), "u1")), np.ones((5, 5), "u1"))
    _, lab, st, _ = cv2.connectedComponentsWithStats(grid & inner, connectivity=4)
    out["hole"] = float(st[1:, 4].max() / len(P)) if len(st) > 1 else 0.
    for i, q in enumerate(st[1:], 1):   # у края двигается стол или обложка под снимком — там сдвиг ничего не говорит о людях
        if q[4] >= 5:
            at = [(16 + (x - 1) * STEP, 16 + (y - 1) * STEP) for y, x in np.argwhere(lab == i)]
            if _found_aside(a[0], b[0], m, at[::max(1, len(at) // 12)]):
                out["moved"] += float(q[4] / len(P))
    return out


def face_match(ga, gb, H) -> float:
    """Худшее сходство лица с тем же местом другого снимка (от 0 до 1; лиц нет — 1). Поза и фон могут совпасть целиком,
    а выражение — нет: это уже другой кадр или испорченное лицо. Где под бликом рисунка нет, там и не сравниваем."""
    w, m, _ = align(ga, gb, H)
    (a, ca), (b, cb) = [[x.astype("f4") for x in even_light(g, 1.5)] for g in (ga, w)]
    worst = 1.
    for x, y, fw, fh in faces(ga):
        x, y, fw, fh = int(x), int(y), int(fw), int(fh)
        face, around = np.s_[y:y + fh, x:x + fw], np.s_[y - 4:y + fh + 4, x - 4:x + fw + 4]   # запас на сдвиг в пару точек
        if fw < 30 or min(x, y) < 4 or y + fh + 4 > a.shape[0] or x + fw + 4 > a.shape[1] or m[around].mean() < .9:
            continue
        ratio = np.log2((ca[face] + 1) / (cb[face] + 1))
        clear = np.abs(ratio - np.median(ratio)) < .5
        if clear.mean() < .3:
            continue
        there = b[around]
        worst = min(worst, max(float(np.corrcoef(a[face][clear], there[dy:dy + fh, dx:dx + fw][clear])[0, 1])
                               for dy in range(9) for dx in range(9)))
    return worst


def _found_aside(a, b, m, at, far=130) -> bool:
    """Пятно не легло на своё место. Нашлась ли рядом хотя бы половина его клеток с одним и тем же
    сдвигом? Остальные — фон, который человек закрыл или открыл: его рядом и не будет."""
    shift = []
    for x, y in at:
        X0, Y0, X1, Y1 = max(0, x - far), max(0, y - far), min(a.shape[1], x + CELL + far), min(a.shape[0], y + CELL + far)
        if m[Y0:Y1:8, X0:X1:8].mean() < .8:
            continue
        r = cv2.matchTemplate(b[Y0:Y1, X0:X1], a[y:y + CELL, x:x + CELL], cv2.TM_CCOEFF_NORMED)
        _, best, _, (bx, by) = cv2.minMaxLoc(r)
        hx, hy = x - X0, y - Y0
        here = r[max(0, hy - 2):hy + 3, max(0, hx - 2):hx + 3].max()
        if best > .75 and best - here > .25:
            shift.append((bx - hx, by - hy))
    if len(shift) < max(3, len(at) * .45):
        return False
    shift = np.array(shift)
    mid = np.median(shift, 0)
    return bool(np.hypot(*mid) > 4 and (np.hypot(*(shift - mid).T) < 5).sum() >= max(3, len(at) * .45))


def worth(ga, gb, H) -> bool:
    """Дешёвая прикидка до полной сверки: после одного наклона хоть десятая часть клеток похожа? Нет — снимки разные."""
    small = [cv2.resize(g, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA) for g in (ga, gb)]
    S = np.diag([.5, .5, 1])
    w, m = lay(small[1], *positions(S @ H @ np.linalg.inv(S), None, small[0].shape))
    P = cells(even_light(small[0], 1.5), even_light(w, 1.5), m, 32, 12, 32)
    return len(P) < 8 or float((P[:, 4] > .75).mean()) > .1


def _back_cover(H, sa, sb) -> float:
    u, v = positions(np.linalg.inv(H), None, sb)
    return float(((u >= 0) & (v >= 0) & (u < sa[1]) & (v < sa[0])).mean())


def _tone(a, b, m):
    """Сходство яркостей без всякой поправки и средняя разница: у копии файла — почти 1 и почти 0."""
    p, q = cv2.GaussianBlur(a, (0, 0), 1)[m].astype("f4"), cv2.GaussianBlur(b, (0, 0), 1)[m].astype("f4")
    if len(p) < 100 or p.std() < 1 or q.std() < 1:
        return 0., 255.
    return float(np.corrcoef(p, q)[0, 1]), float(np.abs(p - q).mean())


def faces(img: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Рамки лиц (x, y, w, h). На Mac — распознавание системы (faces.swift, как у avatar.py), иначе — то, что внутри OpenCV."""
    exe = paths.CACHE / "faces"
    if sys.platform == "darwin":
        try:
            if not exe.exists():
                exe.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(["swiftc", "-O", "-o", str(exe), str(paths.SCRIPTS / "faces.swift")], check=True, capture_output=True)
            with tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / "x.png"
                cv2.imwrite(str(f), img)
                got = subprocess.run([str(exe), str(f)], check=True, capture_output=True, text=True, timeout=120).stdout
            return [(q["x"], q["y"], q["w"], q["h"]) for q in json.loads(got)["faces"]]
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            print(f"Лица системой не нашлись ({type(e).__name__}) — ищу запасным способом", file=sys.stderr)
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    k = max(1., max(g.shape) / 1200)
    small = cv2.resize(g, None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA)
    net = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_alt2.xml")
    return [tuple(int(v * k) for v in r) for r in net.detectMultiScale(small, 1.1, 5, minSize=(28, 28))]
