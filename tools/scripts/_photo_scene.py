"""Для photo_groups.py: на каких двух снимках одна и та же неподвижная обстановка — забор, ёлка, ковёр. Сам не запускается руками.

Люди между кадрами двигаются, а стена и забор — нет: много общих точек, которые все разом ложатся одна на другую простым
сдвигом, поворотом и наклоном, — это одна обстановка (или тот же кадр ещё раз). Нужен OpenCV, он стоит в окружении для
фото (tools/setup/photo.sh), поэтому это отдельный запуск: на входе JSON {"files": {ключ: путь}, "pairs": [[ключ, ключ]],
"seconds": предел, "cache": папка}, на выходе — {"pairs": [[ключ, ключ, общих точек, доля кадра]], "broken": [[ключ, ошибка]],
"late": [[ключ, ключ]]}. Сверяем только названные пары, по порядку; вышло время — остаток в "late", сделанное помним.
"""
import hashlib
import json
import multiprocessing as mp
import os
import sys
import time
from pathlib import Path

for _v in ("OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "OMP_NUM_THREADS"):
    os.environ.setdefault(_v, "1")   # иначе каждый процесс берёт все ядра
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

cv2.setNumThreads(1)
VERSION = "1"      # поменяли признаки или сверку — поднять: старый кэш не подойдёт
JOBS = 3
SIDE, POINTS = 900, 700
LEAST = 12         # меньше общих точек — случайность


def features(path: str):
    with Image.open(path) as im:
        im.draft("L", (SIDE, SIDE))                    # большой jpg читается сразу уменьшенным — быстрее в разы
        im = ImageOps.exif_transpose(im).convert("L")
        im.thumbnail((SIDE, SIDE))
        g = np.asarray(im)
    pts, desc = cv2.SIFT_create(POINTS).detectAndCompute(cv2.createCLAHE(2.0, (8, 8)).apply(g), None)
    if desc is None:
        return np.zeros((0, 2), "f4"), np.zeros((0, 128), "f4"), g.shape
    top = np.argsort([-p.response for p in pts], kind="stable")[:POINTS]      # заметные — первыми
    desc = np.sqrt(desc / (desc.sum(1, keepdims=True) + 1e-6))
    return np.float32([p.pt for p in pts])[top], desc[top].astype("f4"), g.shape


def matches(da, db):
    """Какие точки первого снимка нашли на втором свою, и только свою: (подошла ли, номер). Своя — заметно лучше второй."""
    s = da @ db.T
    rows, best, back = np.arange(len(da)), s.argmax(1), s.argmax(0)
    first = s[rows, best]
    s[rows, best] = -1
    return (2 - 2 * first < .64 * (2 - 2 * s.max(1))) & (back[best] == rows), best


def same_scene(a, b) -> tuple[int, float]:
    """(сколько точек сошлось, какую долю меньшего по охвату кадра они занимают); (0, 0) — не сошлось."""
    (pa, da, sa), (pb, db, sb) = a, b
    if len(pa) < LEAST or len(pb) < LEAST:
        return 0, 0.
    ok, best = matches(da, db)
    if ok.sum() < LEAST:
        return 0, 0.
    x, y = pa[ok], pb[best[ok]]
    H, mask = cv2.findHomography(x, y, cv2.RANSAC, 6., maxIters=3000)
    if H is None:
        return 0, 0.
    inl = mask.ravel().astype(bool)
    # разные точки, а не одна и та же несколько раз; и преобразование не выворачивает кадр
    n = len({(int(u) // 4, int(v) // 4) for u, v in x[inl]})
    if n < LEAST or not .1 < abs(np.linalg.det(H[:2, :2])) < 10:
        return 0, 0.
    spread = min(cv2.contourArea(cv2.convexHull(p[inl])) / (sh[0] * sh[1]) for p, sh in ((x, sa), (y, sb)))
    return n, round(float(spread), 3)


_F: dict = {}


def _load(args):
    """Точки снимка — из кэша по содержимому файла; нет — посчитать и запомнить (сжато до байта: 90 КБ на снимок)."""
    key, path, cache = args
    try:
        h = hashlib.sha256(Path(path).read_bytes()).hexdigest()[:24]
        file = Path(cache) / f"points_v{VERSION}" / f"{h}.npz"
        if not file.exists():
            pts, desc, shape = features(path)
            file.parent.mkdir(parents=True, exist_ok=True)
            tmp = file.with_suffix(f".{os.getpid()}.npz")
            np.savez(tmp, pts=pts, desc=np.round(desc * 255).astype("u1"), shape=shape)
            tmp.replace(file)
        with np.load(file) as z:
            d = z["desc"].astype("f4")
            return key, h, (z["pts"], d / (np.linalg.norm(d, axis=1, keepdims=True) + 1e-6), tuple(z["shape"])), ""
    except Exception as e:   # один битый файл не останавливает прогон: о нём скажет отчёт
        return key, "", None, f"{type(e).__name__}: {e}"


def _set(f):
    _F.update(f)


def _pair(job):
    return job, same_scene(_F[job[0]], _F[job[1]])


def until(end: float, it):
    """Что успело прийти до end; дальше не ждём."""
    while (left := end - time.time()) > 0:
        try:
            yield it.next(left)
        except (StopIteration, mp.TimeoutError):
            return


def main() -> None:
    task = json.load(sys.stdin)
    end = time.time() + task["seconds"]
    memo = Path(task["cache"]) / f"pairs_v{VERSION}.json"
    known = json.loads(memo.read_text()) if memo.exists() else {}      # {"отпечаток отпечаток": [точек, доля]} — и несовпавшие тоже
    asked = [tuple(p) for p in task["pairs"]]
    files = list(dict.fromkeys(k for p in asked for k in p))           # лучшие кандидаты названы первыми — их и читаем раньше
    ctx = mp.get_context("spawn")
    with ctx.Pool(JOBS) as P:
        got = list(until(end, P.imap(_load, [(k, task["files"][k], task["cache"]) for k in files])))
    sha, feat = {k: h for k, h, _, e in got if not e}, {h: f for _, h, f, e in got if not e}

    def name(a, b):
        return " ".join(sorted((sha[a], sha[b])))
    todo = list(dict.fromkeys(tuple(name(a, b).split()) for a, b in asked if a in sha and b in sha and sha[a] != sha[b] and name(a, b) not in known))
    if todo:
        with ctx.Pool(JOBS, _set, (feat,)) as P:
            for (a, b), r in until(end, P.imap(_pair, todo)):
                known[f"{a} {b}"] = r
        memo.parent.mkdir(parents=True, exist_ok=True)
        tmp = memo.with_suffix(f".{os.getpid()}")
        tmp.write_text(json.dumps(known))
        tmp.replace(memo)
    pairs, late, broken = [], [], {k: e for k, _, _, e in got if e}
    for a, b in asked:
        if a in broken or b in broken:
            continue
        r = None if a not in sha or b not in sha else (999, 1.) if sha[a] == sha[b] else known.get(name(a, b))   # 999 — тот же файл
        if r is None:
            late.append([a, b])
        elif r[0]:
            pairs.append([a, b, *r])
    json.dump({"pairs": pairs, "broken": list(broken.items()), "late": late}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
