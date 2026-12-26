"""Для photo_groups.py: на каких двух снимках одна и та же неподвижная обстановка — забор, ёлка, ковёр. Сам не запускается руками.

Люди между кадрами двигаются, а стена и забор — нет: много общих точек, которые все разом ложатся одна на другую простым
сдвигом, поворотом и наклоном, — это одна обстановка (или тот же кадр ещё раз). Нужен OpenCV, он стоит в окружении для
фото (tools/setup/photo.sh), поэтому это отдельный запуск: на входе JSON {"files": {ключ: путь}, "new": [ключи],
"cache": папка}, на выходе — {"pairs": [[ключ, ключ, общих точек, доля кадра]], "broken": [[ключ, ошибка]]}.
"""
import hashlib
import json
import multiprocessing as mp
import os
import sys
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
FIRST = 200        # столько самых заметных точек смотрим сначала: девять пар из десяти отпадают сразу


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
    """Какие точки первого снимка нашли на втором свою, и только свою: (подошла ли, номер)."""
    s = da @ db.T
    back = s.argmax(0)
    ok, best = clear(s)
    return ok & (back[best] == np.arange(len(da))), best


def clear(s):
    """По последней оси: самая похожая точка заметно лучше второй? (да/нет, номер). s портит."""
    best = s.argmax(-1)[..., None]
    first = np.take_along_axis(s, best, -1)[..., 0]
    np.put_along_axis(s, best, -1, -1)
    return 2 - 2 * first < .64 * (2 - 2 * s.max(-1)), best[..., 0]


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


def alike(a: str, others: list[str]) -> list[str]:
    """Грубый отсев: на ком из others есть хоть пять самых заметных точек снимка a. Все разом — так на порядок быстрее."""
    da, out = _F[a][1][:FIRST], []
    for i in range(0, len(others), 64):
        part = others[i:i + 64]
        rest = np.zeros((len(part), FIRST, 128), "f4")
        for j, b in enumerate(part):
            d = _F[b][1][:FIRST]
            rest[j, :len(d)] = d
        s = (da @ rest.reshape(-1, 128).T).reshape(len(da), len(part), FIRST)
        n = clear(s)[0].sum(0)
        out += [b for b, k in zip(part, n) if k >= 5]
    return out


def _row(job):
    a, others = job
    return [(a, b, *r) for b in alike(a, others) if (r := same_scene(_F[a], _F[b]))[0]]


def main() -> None:
    task = json.load(sys.stdin)
    memo = Path(task["cache"]) / f"scene_v{VERSION}.json"
    old = json.loads(memo.read_text()) if memo.exists() else {"seen": [], "pairs": {}}
    ctx = mp.get_context("spawn")
    with ctx.Pool(JOBS) as P:
        got = P.map(_load, [(k, p, task["cache"]) for k, p in task["files"].items()], chunksize=8)
    broken = [[k, e] for k, _, _, e in got if e]
    sha, feat = {k: h for k, h, _, e in got if not e}, {h: f for _, h, f, e in got if not e}
    hashes, seen = sorted(feat), set(old["seen"])
    fresh = [h for h in hashes if h not in seen]                       # уже сверенные друг с другом второй раз не смотрим
    done = [h for h in hashes if h in seen]

    def save(upto):    # снимок изменился или пропал — он просто выпадает из памяти; звать надо всегда со всеми снимками
        memo.parent.mkdir(parents=True, exist_ok=True)
        tmp = memo.with_suffix(f".{os.getpid()}")
        tmp.write_text(json.dumps({"seen": done + fresh[:upto], "pairs": old["pairs"]}))
        tmp.replace(memo)
    if fresh:
        with ctx.Pool(JOBS, _set, (feat,)) as P:       # каждый — с теми, кто до него: прервали — сверенное не пропадает
            for i, rows in enumerate(P.imap(_row, [(h, done + fresh[:i]) for i, h in enumerate(fresh)]), 1):
                old["pairs"].update({" ".join(sorted((a, b))): [n, s] for a, b, n, s in rows})
                if i % 50 == 0 or i == len(fresh):
                    save(i)
    names: dict[str, list[str]] = {}
    for k, h in sha.items():
        names.setdefault(h, []).append(k)
    new = set(task.get("new") or [])
    pairs = [[ks[0], k, 999, 1.] for ks in names.values() for k in ks[1:]]   # один и тот же файл под двумя именами
    for p, (n, s) in old["pairs"].items():
        a, b = p.split(" ")
        pairs += [[x, y, n, s] for x in names.get(a, []) for y in names.get(b, [])]
    json.dump({"pairs": [p for p in pairs if not new or p[0] in new or p[1] in new], "broken": broken}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
