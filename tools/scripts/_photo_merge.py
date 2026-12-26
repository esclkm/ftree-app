"""Сведение для photo_same.py: из нескольких снимков одной карточки — один чистый. Сам не запускается.

Правило: каждая точка итога взята с одного настоящего снимка, поправлены только яркость и цвет. Снимки не усредняем (теряется
резкость) и ничего не дорисовываем. Основа — лучший снимок; с других берём только те места, где у основы явный дефект —
блик, пятно, соринка, — а у другого там чисто. Мягкую тень основы осветляем по другому снимку, рисунок остаётся её. С цветной
кляксы берём с другого только оттенок. Лицо — целиком с одного снимка, кроме маленьких точек. Сомнение —
не берём: итог не должен выйти хуже лучшего исходника.
"""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import _photo_align as al
import paths
import photo_same as ps

DIRT = 15            # пятно на сотой доле карточки перевешивает разницу в резкости на 15 %
UNEVEN = .08         # свет правим, только если он неровен хотя бы на такой доле кадра: мелкая правка — сама пятно
MEASURE = 1600       # длинная сторона, на которой меряем качество
COLORS = [(90, 90, 90), (0, 140, 255), (255, 120, 0), (0, 200, 0), (200, 0, 200), (0, 200, 200)]   # BGR: первая, серая, — основа


class Refuse(Exception):
    """Сводить нельзя или незачем — с причиной для человека; report — оценки снимков, если до них дошло."""

    def __init__(self, why, report=None):
        super().__init__(why)
        self.report = report


def read(path: Path) -> np.ndarray:
    return cv2.cvtColor(np.asarray(al.open_image(path).convert("RGB")), cv2.COLOR_RGB2BGR)


def lum(img) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def shrink(g, side):
    k = min(1., side / max(g.shape[:2]))
    return cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else g


def smooth(x, s, keep=None):
    """Размытие; keep — где данные есть (вес от 0 до 1), остальное заполняется с соседей."""
    small = max(1, int(s / 6))   # широкое размытие — на уменьшенном: то же самое, но в разы быстрее
    size = (max(1, x.shape[1] // small), max(1, x.shape[0] // small))
    w = np.ones(x.shape[:2], "f4") if keep is None else keep.astype("f4")
    wx = w[..., None] if x.ndim == 3 else w
    num = cv2.GaussianBlur(cv2.resize(x * wx, size, interpolation=cv2.INTER_AREA), (0, 0), s / small)
    den = cv2.GaussianBlur(cv2.resize(w, size, interpolation=cv2.INTER_AREA), (0, 0), s / small)
    if keep is not None:   # в глубине большой дыры соседей не видно — берём пошире, и так до общего среднего
        far, dfar, k = num, den, 2.
        while dfar.min() < 1e-3 and k < 64:
            far = cv2.GaussianBlur(num, (0, 0), s / small * k)
            dfar = cv2.GaussianBlur(den, (0, 0), s / small * k)
            mix = np.clip(1 - den / .02, 0, 1)
            num = num + far * (mix[..., None] if x.ndim == 3 else mix) * 1e-1
            den = den + dfar * mix * 1e-1
            k *= 2
    out = num / (np.maximum(den, 1e-6)[..., None] if x.ndim == 3 else np.maximum(den, 1e-6))
    return cv2.resize(out, (x.shape[1], x.shape[0]), interpolation=cv2.INTER_LINEAR)


# ── Качество ────────────────────────────────────────────────────────────────────────────────────────────────────────

def look(img, detail) -> dict:
    """Пересвет и местный контраст снимка по точкам. detail — длина «мелкой детали» в точках."""
    g = lum(img).astype("f4")
    f = cv2.GaussianBlur(g, (0, 0), max(.8, detail / 6))
    mean = smooth(f, detail * 2)
    con = np.sqrt(np.maximum(smooth((f - mean)**2, detail * 2), 0))
    return {"g": g, "mean": mean, "con": con, "blown": smooth((g > 250).astype("f4"), detail / 2)}


def sharpness(g) -> float:
    """Крутизна контуров: доля самых мелких деталей в деталях покрупнее, на клетках с контурами. От яркости не зависит."""
    f = g.astype("f4")
    fine = cv2.GaussianBlur(f, (0, 0), .8) - cv2.GaussianBlur(f, (0, 0), 1.8)
    wide = cv2.GaussianBlur(f, (0, 0), 1.8) - cv2.GaussianBlur(f, (0, 0), 6)
    a, b = [cv2.resize(x * x, (x.shape[1] // 32, x.shape[0] // 32), interpolation=cv2.INTER_AREA) for x in (fine, wide)]
    top = b >= np.quantile(b, .7)
    return float(np.sqrt(np.median(a[top] / (b[top] + 1e-3))))


def rate(imgs, seen, detail) -> list[dict]:
    """Оценка каждого снимка на общем месте. imgs — уже наложены друг на друга, seen — где каждый есть."""
    common = np.logical_and.reduce(seen)
    if common.mean() < .05:
        raise Refuse("у снимков почти нет общего места")
    whole = np.logical_or.reduce(seen).sum()
    ls = [look(i, detail) for i in imgs]
    lit = [np.log(x["mean"] + 8) for x in ls]
    lit = [x - np.median(x[common]) for x in lit]
    con = [x["con"] / (np.median(x["con"][common]) + 1e-3) for x in ls]
    ys, xs = np.nonzero(common)
    box = np.s_[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    span = np.mean([v[common].std() for v in lit])
    even = [v / (v[common].std() + 1e-3) * span for v in lit]   # размах яркости у всех одинаковый
    out = []
    for i, x in enumerate(ls):
        others = [j for j in range(len(ls)) if j != i]
        brighter = np.min([lit[i] - lit[j] for j in others], 0)
        darker = np.min([lit[j] - lit[i] for j in others], 0)
        wrong = np.min([fault(even[i], even[j], detail) for j in others], 0) > .4
        less = np.min([con[j] - con[i] for j in others], 0)   # насколько хуже видно рисунок, чем на лучшем из других
        faded = (less > .35) | ((less > -.1) & wrong)
        mine = imgs[i].astype("f4")
        dirt = min(blemishes(mine, np.clip(same_tone(mine, imgs[j], common), 0, 255), common, detail).mean() for j in others)
        out.append({"dirt": float(dirt), "sharp": sharpness(x["g"][box]), "full": float(seen[i].sum() / whole),
                    "blown": float((x["blown"] > .5)[common].mean()), "glare": float(((brighter > .15) & faded)[common].mean()),
                    "shadow": float(((darker > .3) | (darker > .12) & wrong)[common].mean()), "contrast": float(np.median(x["con"][common]))})
    return out


def score(r, best_sharp, best_con) -> float:
    """Полнота весит меньше резкости: лишним часто оказывается стол вокруг карточки. Блик дороже всего: под ним пусто.
    dirt — пятна, которых на другом снимке нет; выше 3 % — скорее чужой фон вокруг карточки, дальше не растёт."""
    return (r["sharp"] / best_sharp + r["contrast"] / best_con + .7 * r["full"]
            - 5 * (r["blown"] + r["glare"]) - 2 * r["shadow"] - DIRT * min(r["dirt"], .03))


# ── Точное наложение ────────────────────────────────────────────────────────────────────────────────────────────────

def lay_exact(base, other, H, bend, ka, kb):
    """Другой снимок на месте основы, в полном разрешении: наклон и изгиб с уменьшенного, потом сетка местных сдвигов.
    Возвращает (снимок, где ему можно верить, сходство клеток, остаточный сдвиг в точках). Верим там, где клетки совпали, и
    внутри дыр между ними (там и лежит блик); поля, стол, край листа не совпадают — оттуда ничего не берём."""
    u, v = al.positions(H, bend, base.shape[:2], ka, kb)
    a = lum(base)
    cell, step = max(48, int(max(a.shape) / 32)), max(24, int(max(a.shape) / 60))
    reach = max(6, int(4 * ka))
    ea = al.even_light(a, 1.5)
    for turn in range(3):
        w, m = al.lay(lum(other), u, v)
        P = al.cells(ea, al.even_light(w, 1.5), m, cell, reach, step)
        good = P[:, 4] > .7
        if good.sum() < 12:
            raise Refuse("снимки не легли друг на друга: слишком мало совпавших мест")
        # вдоль ровного края клетка скользит свободно: сдвиг считаем, только если на своём месте она и правда хуже
        off = np.where(P[good, 4] - P[good, 5] < .03, np.minimum(np.hypot(P[good, 2], P[good, 3]), 2), np.hypot(P[good, 2], P[good, 3]))
        if turn == 2:
            break
        # сетка сдвигов: клетка верит соседям, одиночный скачок (сдвинутый человек, грязь) её не тянет
        gh, gw = a.shape[0] // step + 2, a.shape[1] // step + 2
        D, W = np.zeros((gh, gw, 2), "f4"), np.zeros((gh, gw), "f4")
        gx, gy = (P[good, 0] / step).astype(int), (P[good, 1] / step).astype(int)
        D[gy, gx], W[gy, gx] = P[good, 2:4], (P[good, 4] - .6)**2
        for _ in range(3):
            near = smooth(D, 2.5, W)
            W *= 1 / (1 + (np.hypot(*np.moveaxis(D - near, 2, 0)) / 1.5)**2)
        near = cv2.resize(near, (gw * step, gh * step), interpolation=cv2.INTER_CUBIC)[:a.shape[0], :a.shape[1]]
        yy, xx = np.mgrid[0:a.shape[0], 0:a.shape[1]].astype("f4")
        xx, yy = xx + near[..., 0], yy + near[..., 1]
        u, v = cv2.remap(u, xx, yy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE), cv2.remap(v, xx, yy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    big = np.sqrt(abs(np.linalg.det(H[:2, :2]))) * ka / kb   # другой снимок заметно крупнее — ужимаем без ряби
    src = cv2.GaussianBlur(other, (0, 0), .45 / big) if big < .7 else other
    w, m = al.lay(src, u, v, 0, cv2.INTER_LANCZOS4)   # до самого края: иначе от блика у края останется полоска
    sure = np.zeros((a.shape[0] // step + 1, a.shape[1] // step + 1), "u1")
    fit = P[:, 5] > .7
    sure[(P[fit, 1] / step).astype(int), (P[fit, 0] / step).astype(int)] = 1
    # клетка не влезает вплотную к краю: крайним рядам верим так же, как ближайшему проверенному
    rim = (reach + cell // 2) // step

    def edges(t):
        for side in (t, t[::-1], t.T, t.T[::-1]):
            side[:rim] |= side[rim:rim + 2].max(0)
    edges(sure)
    # ровное на обоих снимках (небо, стена) клеток не даёт, но спорить там не о чем — тоже верим
    laid = al.lay(lum(other), u, v)[0]
    plain = [cv2.resize(x, sure.shape[::-1], interpolation=cv2.INTER_AREA) < 4 for x in (ea[1], al.even_light(laid, 1.5)[1])]
    sure |= (plain[0] & plain[1]).astype("u1")
    sure = cv2.copyMakeBorder(sure, 9, 9, 9, 9, cv2.BORDER_CONSTANT)   # иначе закрытие дыр прилипает к краю листа
    sure = cv2.morphologyEx(cv2.morphologyEx(sure, cv2.MORPH_CLOSE, _disk(1)), cv2.MORPH_OPEN, _disk(1))   # без одиночек
    sure = cv2.morphologyEx(sure, cv2.MORPH_CLOSE, _disk(8))[9:-9, 9:-9].copy()
    # дыра открыта в край листа (лампа сверху): круг её не закроет, но с боков она зажата проверенными местами. Стол вокруг
    # карточки тянется вдоль всего края и так не закрывается
    wide = np.ones((1, 17), "u1")
    for side in (sure, sure[::-1], sure.T, sure.T[::-1]):
        strip = cv2.copyMakeBorder(side[:8].copy(), 0, 0, 9, 9, cv2.BORDER_CONSTANT)
        side[:8] |= cv2.morphologyEx(strip, cv2.MORPH_CLOSE, wide)[:, 9:-9]
    edges(sure)   # ещё раз: блик у самого края закрылся только сейчас
    sure = cv2.resize(sure, (sure.shape[1] * step, sure.shape[0] * step), interpolation=cv2.INTER_NEAREST)[:a.shape[0], :a.shape[1]]
    return w, m & (sure > 0), float(np.median(P[good, 4])), float(np.quantile(off, .8))


def same_tone(a, b, ok):
    """Кривая яркости b → a по каждому цвету: ступени распределения на общем чистом месте."""
    q = np.linspace(.5, 99.5, 34)
    out = np.empty(b.shape, "f4")
    for c in range(3):
        x, y = np.percentile(b[..., c][ok], q), np.percentile(a[..., c][ok], q)
        x, i = np.unique(x, return_index=True)
        y = y[i]
        if len(x) < 3:
            out[..., c] = b[..., c].astype("f4") + y.mean() - x.mean()
            continue
        lo, hi = [np.clip((y[e[1]] - y[e[0]]) / max(1, x[e[1]] - x[e[0]]), .3, 3) for e in ((0, 2), (-3, -1))]
        f = b[..., c].astype("f4")
        out[..., c] = np.interp(f, x, y) + np.minimum(f - x[0], 0) * lo + np.maximum(f - x[-1], 0) * hi
    return out


# ── Что откуда взять ────────────────────────────────────────────────────────────────────────────────────────────────

def _disk(r):
    r = max(1, int(round(r)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def blemishes(a, b, sure, detail):
    """Дефекты основы: блик, отражение лампы, подтёк, капля. Цветные a и b уже одного тона; sure — где второму верим.

    Пятно — где снимки расходятся. Снимок чаще портит замена, чем лечит, поэтому берём её только в двух ясных случаях:
    пятно на ровном месте — основа выбивается из своего окружения, а второй продолжает его ровно; блик на рисунке —
    основа светлее своего окружения и рисунка на ней не видно, а на втором он есть. И всегда: рядом с пятном второй снимок видит не меньше
    основы, иначе «чистое» место — просто выжженное. Границы подобраны на размеченных глазами заменах с настоящих карточек."""
    s = max(1.2, detail / 10)
    fa, fb = cv2.GaussianBlur(a, (0, 0), s), cv2.GaussianBlur(b, (0, 0), s)
    d = fa - fb
    d -= smooth(d, detail * 6, sure & (np.abs(d).max(2) < 25))
    noise = 1.48 * float(np.median(np.abs(d[sure])))
    differ = (np.abs(d).max(2) > max(7, 3.5 * noise)) & sure
    differ = cv2.morphologyEx(differ.astype("u1"), cv2.MORPH_OPEN, _disk(detail / 8))   # тонкое — ошибка наложения на контуре
    differ = cv2.morphologyEx(differ, cv2.MORPH_CLOSE, _disk(detail / 4))
    differ = cv2.dilate(differ, _disk(detail / 5))
    n, lab, st, _ = cv2.connectedComponentsWithStats(differ)
    ga, gb = fa.mean(2), fb.mean(2)
    fine_a, fine_b = [np.abs(g - cv2.GaussianBlur(g, (0, 0), detail / 4)) for g in (ga, gb)]
    keep, halo, pad = np.zeros(n, bool), np.zeros(n, bool), int(detail) + 2
    for i in range(1, n):
        x, y, w, h, area = st[i]
        spot = np.s_[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
        own = lab[spot] == i
        ring = (cv2.dilate(own.astype("u1"), _disk(detail * .8)) > 0) & (lab[spot] == 0) & sure[spot]
        if area > .15 * lab.size or ring.sum() < 50:
            continue
        # полоса вдоль края кадра — это край карточки или стол, и окружение у неё видно только с одной стороны
        along, deep = (w, h) if y == 0 or y + h == lab.shape[0] else (h, w) if x == 0 or x + w == lab.shape[1] else (0, 1)
        if along > 2 * deep:
            continue
        around_a, around_b = fine_a[spot][ring].mean(), fine_b[spot][ring].mean()
        if around_a > 3 and around_b < .7 * around_a:   # до 3 — зерно и пыль, не рисунок
            continue
        # по каждому цвету: синяя капля яркости почти не меняет, а жёлтое пятно второго снимка по яркости — «ровно»
        inks_a, inks_b = [(f[spot] - smooth(f[spot], detail / 2, ring))[own] for f in (fa, fb)]
        off_a, off_b = [np.median(np.abs(k), 0).max() for k in (inks_a, inks_b)]
        plain = off_b < min(5, off_a / 2.8) and np.abs(np.median(inks_a - inks_b, 0)).max() > 6
        step_a, step_b = inks_a.mean(1), inks_b.mean(1)
        depth = np.median(step_a - step_b)
        lamp = depth > 15 and np.median(step_a) > 2 * abs(np.median(step_b)) and fine_a[spot][own].mean() < .8 * fine_b[spot][own].mean()
        keep[i] = plain or lamp
        halo[i] = keep[i] and depth > 15 and area > detail**2
    found = keep[lab] & sure
    if halo.any():   # вокруг лампы — ореол слабее порога: без него на чистом месте осталось бы рыжее пятно
        soft = cv2.GaussianBlur(ga - gb, (0, 0), detail / 5)
        soft -= smooth(soft, detail * 6, sure & (np.abs(d).max(2) < 25))
        core = halo[lab]
        glow = (soft > max(3, 1.5 * noise)) & sure & (cv2.dilate(core.astype("u1"), _disk(detail * 1.5)) > 0) | core
        glow = cv2.morphologyEx(glow.astype("u1"), cv2.MORPH_OPEN, _disk(detail / 4)) | core.astype("u1")
        _, parts = cv2.connectedComponents(glow)
        found |= np.isin(parts, np.unique(parts[core])) & (parts > 0) & sure
    return found


def good_seams(a, b, mask, detail):
    """Оставить только те куски, которые лягут незаметно: вокруг куска оба снимка показывают одно и то же. Если рядом с
    куском снимки расходятся — это край листа, чужая грязь или ошибка наложения, и кусок не берём."""
    n, lab = cv2.connectedComponents(mask.astype("u1"))
    keep = np.zeros(n, bool)
    ink = cv2.GaussianBlur(a, (0, 0), 1.2) - cv2.GaussianBlur(b, (0, 0), 1.2)   # по цветам: клякса заметна цветом, а не яркостью
    fa, fb = [cv2.GaussianBlur(x.mean(2), (0, 0), 1.2) for x in (a, b)]
    pad = int(detail) + 2
    for i in range(1, n):
        ys, xs = np.nonzero(lab == i)
        spot = np.s_[max(0, ys.min() - pad):ys.max() + pad, max(0, xs.min() - pad):xs.max() + pad]
        own = (lab[spot] == i).astype("u1")
        ring = (cv2.dilate(own, _disk(detail * .8)) > 0) & (mask[spot] == 0)
        if ring.sum() < 50:
            continue
        gap = (fa - fb)[spot]
        tone = smooth(gap, detail / 2, ring)
        gap = np.abs(gap - tone)[ring]
        drawing = fa[spot][ring].std()
        depth = np.median(np.abs(ink[spot][own > 0] - np.median(ink[spot][ring], 0)), 0).max()   # насколько заметен сам дефект
        # свет вокруг тоже должен расходиться одинаково: иначе с одной стороны кусок ляжет ровно, с другой — ступенью
        keep[i] = np.quantile(gap, .8) < max(5, .3 * drawing, .4 * depth) and np.ptp(np.quantile(tone[ring], (.1, .9))) < 25
    return keep[lab]


def specks(a, b, ca, cb, detail):
    """Соринки основы: маленькое пятно, которого на другом снимке нет. Берём осторожно — три условия разом: на другом снимке
    в этом месте ровно; вокруг пятна снимки одинаковы (значит, легли точно); место там видно не хуже (cb и ca — контраст)."""
    r = max(2, detail / 5)
    size = int(r * 4) | 1
    fa, fb = cv2.GaussianBlur(a, (0, 0), 1), cv2.GaussianBlur(b, (0, 0), 1)
    k = min(1., 31 / size)   # медиана большим окном медленная — считаем её на уменьшенном

    def ground(f):
        s = cv2.resize(np.clip(f, 0, 255).astype("u1"), None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        return cv2.resize(cv2.medianBlur(s, max(3, int(size * k) | 1)), (f.shape[1], f.shape[0]), interpolation=cv2.INTER_LINEAR).astype("f4")
    da, db = fa - ground(fa), fb - ground(fb)
    noise = max(3., 1.48 * float(np.median(np.abs(da))))
    other = cv2.dilate(np.abs(db), _disk(max(2, r / 2)))   # с запасом на сдвиг в пару точек
    m = (np.abs(da) > np.maximum(14, 5 * noise)) & (other < np.maximum(6, 2 * noise)) & (other < np.abs(da) / 3) & (cb > .7 * ca)
    # сильное место — лишь часть соринки: берём её всю, до слабых концов. Закрытая наполовину волосинка хуже целой
    weak = (np.abs(da) > np.maximum(10, 3.5 * noise)) & (np.abs(da) > 2 * np.abs(db))
    weak = cv2.morphologyEx(np.pad((weak | m).astype("u1"), 9), cv2.MORPH_CLOSE, _disk(3))[9:-9, 9:-9]   # разрывы волоска
    weak = cv2.dilate(weak, _disk(1.5))
    _, whole = cv2.connectedComponents(weak)
    strong = cv2.dilate(m.astype("u1"), _disk(1.5))
    m = np.isin(whole, np.unique(whole[m])).astype("u1") * weak
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    if n > 30000:   # это не соринки, а зерно или сетка печати
        return np.zeros(m.shape, bool)
    near = cv2.dilate(lab.astype("f4"), _disk(r)).astype("i4")
    ring = (near > 0) & (cv2.dilate(m, _disk(2)) == 0)
    apart = np.bincount(near[ring], np.abs(fa - fb)[ring], n) / np.maximum(1, np.bincount(near[ring], minlength=n))
    peak = np.bincount(lab[strong > 0], np.abs(da)[strong > 0], n) / np.maximum(1, np.bincount(lab[strong > 0], minlength=n))
    big = np.maximum(st[:, 2], st[:, 3]) > detail   # точку берём и у края рисунка, крупное — только на ровном: это может быть узор
    busy = np.bincount(near[ring], np.where(big[near], np.abs(da), np.minimum(np.abs(da), np.abs(da - db)))[ring], n) / np.maximum(1, np.bincount(near[ring], minlength=n))
    keep = np.zeros(n, "u1")   # busy: вокруг пятна у основы свой рисунок, которого на другом нет, — тогда и пятно может быть рисунком
    keep[1:] = ((st[1:, 4] >= 6) & (st[1:, 4] < 2 * detail**2) & (np.maximum(st[1:, 2], st[1:, 3]) < detail * 6) & (apart < .3 * peak)[1:] & (busy < .2 * peak)[1:])
    # у волоска за краем найденного виден ещё более бледный хвост: закрыть только середину — порвать волосок. Такой не трогаем
    faint = cv2.morphologyEx(np.pad(((np.abs(da) > 2.5 * noise) & (np.abs(da) > 2 * np.abs(db)) | (m > 0)).astype("u1"), 9), cv2.MORPH_CLOSE, _disk(5))[9:-9, 9:-9]
    _, long, box, _ = cv2.connectedComponentsWithStats(faint)
    for i in np.flatnonzero(keep):
        x, y, w, h = st[i][:4]
        tail = box[np.unique(long[y:y + h, x:x + w][lab[y:y + h, x:x + w] == i])]
        keep[i] = tail[:, 2:4].max() < max(1.8 * max(w, h), 1.2 * detail)
    return cv2.dilate(keep[lab], _disk(max(2, detail / 9))) > 0


def fault(la, lb, detail):
    """Снимки расходятся в свете — кто неправ? Тот, кто в этом месте отличается от собственных окрестностей: блик светлее
    своего соседства, а на чистом снимке там ровно. Пятно грязи на втором снимке — наоборот, и основа тогда права.
    la, lb — логарифм яркости; ответ от 0 (неправ второй или неясно) до 1 (неправ первый)."""
    a, b = smooth(la, detail / 2), smooth(lb, detail / 2)
    d = a - b
    far = np.abs(d - np.median(d)) > .1
    calm = ~(cv2.dilate(far.astype("u1"), _disk(detail / 2)) > 0)
    if calm.mean() < .1:
        return np.zeros(la.shape, "f4")
    own, other = np.abs(a - smooth(a, detail * 3, calm)), np.abs(b - smooth(b, detail * 3, calm))
    return np.clip((own - other) / (np.abs(d) + .02), 0, 1) * far


def level(a, b, la, lb, ok, wide, rough, sure):
    """Медленная поправка света основы: осветлить её тень, притушить пятно лампы и вернуть под ним контраст. Ответ — во
    сколько раз менять яркость (логарифм; оттенок не трогаем) и во сколько — контраст (не больше полутора). Какой из двух снимков
    неправ: на испорченном свет лежит неровнее (rough от 0 до 1), а пятно света ещё и съедает контраст."""
    ra, rb = np.log(np.clip(a, 1, 255) + 8), np.log(np.clip(b, 1, 255) + 8)
    d = smooth(rb - ra, wide, ok)
    d -= np.median(d[ok], 0)
    grey = d.mean(2)
    fade = smooth(np.log((lb["con"] + 2) / (la["con"] + 2)), wide, ok)
    fade -= np.median(fade[ok])
    lift = np.clip((grey - .08) / .15, 0, 1) * rough       # основа темнее: тень
    calm = np.clip((-grey - .08) / .15, 0, 1) * rough * np.clip((fade + .1) / .2, 0, 1)   # основа светлее и бледнее: лампа
    # у края, где второму снимку уже не верим, поправка плавно сходит на нет
    part = smooth(np.maximum(lift, calm).astype("f4"), wide / 2) * np.clip(2 * smooth(sure.astype("f4"), wide / 2) - 1, 0, 1)
    under_lamp = smooth(calm.astype("f4"), wide / 2) * (part > 0)
    return np.clip(grey * part, -.7, .7)[..., None], np.exp(np.clip(fade, 0, .4) * under_lamp)


def fit_edge(out, b, mask, detail):
    """Кусок другого снимка подогнать по свету к месту, куда он ложится: плавная добавка, чтобы на границе не было
    ступени. Меняется только яркость и цвет, рисунок — его собственный."""
    ring = (cv2.dilate(mask.astype("u1"), _disk(detail)) > 0) & ~mask
    diff = cv2.GaussianBlur(out - b, (0, 0), max(1, detail / 4))
    return b + smooth(diff, detail, ring)


def small_on_faces(mask, boxes):
    """Точки на лице: не больше восьмой доли его ширины. Черта лица крупнее, а рядом с точкой оба снимка одинаковы (это
    проверит good_seams) — значит, лицо остаётся тем же, и менять его целиком незачем."""
    out = np.zeros_like(mask)
    _, lab, st, mid = cv2.connectedComponentsWithStats(mask.astype("u1"))
    for x, y, fw, fh in boxes:
        for i in range(1, len(st)):
            near = x - .2 * fw < mid[i][0] < x + 1.2 * fw and y - .35 * fh < mid[i][1] < y + 1.2 * fh
            if near and max(st[i][2:4]) < max(8, fw / 8):
                out |= lab == i
    return out


def whole_faces(mask, boxes, lk_a, lk_b, seen_b):
    """Лицо — всё с одного снимка. Дефект задел лицо основы: или берём лицо с другого целиком (если там оно видно не хуже), или не трогаем совсем."""
    h, w = mask.shape
    for x, y, fw, fh in boxes:
        x0, y0, x1, y1 = max(0, int(x - .2 * fw)), max(0, int(y - .35 * fh)), min(w, int(x + 1.2 * fw)), min(h, int(y + 1.2 * fh))
        spot = np.s_[y0:y1, x0:x1]
        oval = np.zeros((y1 - y0, x1 - x0), "u1")
        cv2.ellipse(oval, ((x1 - x0) // 2, (y1 - y0) // 2), ((x1 - x0) // 2, (y1 - y0) // 2), 0, 0, 360, 1, -1)
        oval = oval > 0
        hurt = mask[spot][oval].mean()
        better = seen_b[spot][oval].all() and np.median(lk_b["con"][spot][oval]) > .9 * np.median(lk_a["con"][spot][oval])
        mask[spot] = np.where(oval, hurt > .05 and better, mask[spot])
    return mask


# ── Вся работа ──────────────────────────────────────────────────────────────────────────────────────────────────────

def merge(paths_in: list[Path], checked=False, chosen: int | None = None, only_best=False):
    """Свести; chosen — номер основы, если её выбрал человек; only_best — назвать лучший и остановиться (отказ с report). Возвращает (итог, карта источников, номер основы, наложенные снимки, отчёт). Refuse — почему нельзя."""
    imgs = [read(p) for p in paths_in]
    small = [shrink(lum(i), al.WORK) for i in imgs]
    feats = [al.features(g) for g in small]
    n = len(imgs)
    for i in range(n):
        for j in range(i + 1, n):
            r = ps.compare_gray(small[i], feats[i], small[j], feats[j])
            kind, why = ps.verdict(r) if r else ("other", "общих точек нет")
            if r and r["face"] < ps.FACE:   # и с --checked: чужое выражение лица в итог попасть не должно
                raise Refuse(f"«{paths_in[i].name}» и «{paths_in[j].name}»: {why}")
            if kind in ("other", "crop") or (kind == "look" and not checked):
                hint = " Если глазами видно, что это один кадр, — повторить с --checked." if kind == "look" else ""
                raise Refuse(f"«{paths_in[i].name}» и «{paths_in[j].name}»: {ps.KINDS[kind].lower()} ({why}).{hint}")

    def onto(i, j):
        H, _ = al.homography(feats[i], feats[j])
        if H is None:
            raise Refuse(f"«{paths_in[j].name}» не лёг на «{paths_in[i].name}»")
        _, _, bend = al.align(small[i], small[j], H)
        return H, bend, max(imgs[i].shape) / max(small[i].shape), max(imgs[j].shape) / max(small[j].shape)

    # 1. основа: все снимки кладём на первый и сравниваем качество на общем месте
    k = min(1., MEASURE / max(imgs[0].shape[:2]))
    size = (int(imgs[0].shape[0] * k), int(imgs[0].shape[1] * k))
    laid, seen = [shrink(imgs[0], MEASURE)], []
    laid[0] = cv2.resize(laid[0], size[::-1])
    seen.append(np.ones(size, bool))
    for j in range(1, n):
        H, bend, ka, kb = onto(0, j)
        f = np.sqrt(abs(np.linalg.det(H[:2, :2]))) * ka * k / kb   # во сколько раз этот снимок ужмётся
        src = cv2.GaussianBlur(imgs[j], (0, 0), .45 / f) if f < .8 else imgs[j]
        w, m = al.lay(src, *al.positions(H, bend, size, ka * k, kb))
        laid.append(w)
        seen.append(m)
    # полнота — доля всей карточки: то, что у других вышло за край первого, считаем по обратному наложению
    marks = rate(laid, seen, MEASURE / 60)
    for j in range(1, n):
        H = al.homography(feats[0], feats[j])[0]
        marks[j]["full"] = max(marks[j]["full"], 1.) if al._back_cover(H, small[0].shape, small[j].shape) < .97 and seen[j].mean() > .97 else marks[j]["full"]
        marks[0]["full"] = min(marks[0]["full"], al._back_cover(H, small[0].shape, small[j].shape))
    top = max(m["sharp"] for m in marks), max(m["contrast"] for m in marks)
    for m in marks:
        m["score"] = score(m, *top)
    base = int(np.argmax([m["score"] for m in marks])) if chosen is None else chosen
    report = {"marks": marks, "base": base, "taken": {}, "fit": {}, "light": 0.}
    if only_best:
        raise Refuse("черновик не делался: вышло время на пачку", report)

    # 2. остальные — на основу, в полном разрешении
    A = imgs[base]
    h, w = A.shape[:2]
    detail = max(h, w) / 60
    out = A.astype("f4")
    who = np.full((h, w), base, "u1")
    boxes = al.faces(A)
    report["faces"], report["dyed"] = len(boxes), np.zeros((h, w), bool)
    warped, full = {}, {}
    for j in sorted((j for j in range(n) if j != base), key=lambda j: -marks[j]["score"]):
        B, m, sim, off = lay_exact(A, imgs[j], *onto(base, j))
        report["fit"][j] = {"match": sim, "shift": off}
        if off > max(2.5, max(h, w) / 700):
            raise Refuse(f"«{paths_in[j].name}» не лёг точно на «{paths_in[base].name}»: расходится на {off:.1f} точки")
        warped[j], full[j] = B, m
    for j, B in warped.items():
        m = full[j]
        inside = m
        la, raw = look(np.clip(out, 0, 255).astype("u1"), detail), look(B, detail)
        ok = inside & (la["blown"] < .05) & (raw["blown"] < .05)
        if ok.mean() < .1:
            continue
        T = same_tone(np.clip(out, 0, 255), B, ok)
        lb = look(np.clip(T, 0, 255).astype("u1"), detail)
        rough = fault(np.log(la["mean"] + 8), np.log(lb["mean"] + 8), detail)
        inks = np.clip(out, 0, 255), np.clip(T, 0, 255)
        bad = np.zeros((h, w), bool)
        if marks[j]["sharp"] > .8 * marks[base]["sharp"]:
            bad = blemishes(*inks, inside, detail)
        dots = small_on_faces(bad, boxes)
        bad = whole_faces(bad & ~dots, boxes, la, lb, inside) | dots
        good = ok & ~(cv2.dilate(bad.astype("u1"), _disk(detail)) > 0)
        if good.mean() > .1:
            shift, gain = level(out, T, la, lb, good, detail * 5, rough, inside)
            uneven = float((np.abs(shift).max(2) > .06).mean())
            if uneven > UNEVEN:
                report["light"] = max(report["light"], uneven)
                calm = smooth(out, detail)
                new = (calm + 8) * np.exp(shift) - 8 + (out - calm) * np.exp(shift) * gain[..., None]
                new = np.where((new > 200) & (new > out), np.maximum(out, np.minimum(200 + (new - 200) * .4, 235)), new)   # светлое не выжигать
                out = np.clip(new, 0, 255)
            T = same_tone(out, B, good)
        bad = good_seams(out, np.clip(T, 0, 255), bad, detail)
        # цветная клякса поверх рисунка: рисунок остаётся свой, с другого снимка — только оттенок. Черты лица это не меняет
        tints = [x - x.mean(2, keepdims=True) for x in (out, np.clip(T, 0, 255))]   # один оттенок, без рисунка
        dye = good_seams(out, np.clip(T, 0, 255), blemishes(*tints, inside, detail), detail)
        # рядом с заменённым куском оттенок не трогаем: вышла бы каёмка; большое — это уже не клякса, а другой свет на вещи
        _, blots, box, _ = cv2.connectedComponentsWithStats(dye.astype("u1"))
        dye &= box[blots, 2:4].max(2) < detail * 6
        dye &= ~np.isin(blots, np.unique(blots[cv2.dilate(bad.astype("u1"), _disk(detail / 2)) > 0]))
        if dye.any():
            out[dye] += (fit_edge(*tints, dye, detail) - tints[0])[dye]
            out = np.clip(out, 0, 255)
            report["dyed"] |= dye
        dirt = specks(lum(np.clip(out, 0, 255).astype("u1")).astype("f4"), lum(np.clip(T, 0, 255).astype("u1")).astype("f4"),
                      la["con"], lb["con"], detail) & inside & ~bad
        if marks[j]["sharp"] < .92 * marks[base]["sharp"]:   # на мягком снимке тонкая деталь тоже «пропадает» — соринкой её не считать
            dirt[:] = False
        for x, y, fw, fh in boxes:   # на лице — только точки: длинная «соринка» там может быть бровью или морщиной
            face = np.s_[max(0, int(y - .1 * fh)):int(y + 1.1 * fh), max(0, int(x - .1 * fw)):int(x + 1.1 * fw)]
            dirt[face] &= small_on_faces(dirt, [(x, y, fw, fh)])[face]
        dirt &= who == base
        for mask, size_ in ((bad, detail), (dirt, max(3, detail / 4))):
            if mask.any():
                out[mask] = fit_edge(out, T, mask, size_)[mask]
                who[mask] = j
        report["taken"][j] = {"places": float(bad.mean()), "dirt": float(dirt.mean()), "dye": float(dye.mean())}
    moved = float((who != base).mean()) + sum(t["dye"] for t in report["taken"].values())
    report["changed"] = moved
    if moved < .0008 and not report["light"]:
        raise Refuse(f"сводить незачем: на других снимках нет ничего, что улучшило бы лучший — «{paths_in[base].name}»", report)
    result = np.clip(out + .5, 0, 255).astype("u1")
    before, after = sharpness(shrink(lum(A), MEASURE)), sharpness(shrink(lum(result), MEASURE))
    report["sharp_before"], report["sharp_after"] = before, after
    if after < .93 * before:
        raise Refuse(f"итог вышел мягче лучшего исходника ({after:.3f} против {before:.3f}) — остаётся «{paths_in[base].name}»", report)
    warped[base], full[base] = A, np.ones((h, w), bool)
    return result, who, base, warped, report


def explain(names, rep) -> str:
    lines = ["Снимок | резкость | контраст | полнота карточки | пятна | пересвет | блик | тень | итог"]
    for i, (nm, m) in enumerate(zip(names, rep["marks"])):
        lines.append(f"{'→' if i == rep['base'] else ' '} {nm} | {m['sharp']:.3f} | {m['contrast']:.0f} | {m['full']:.0%} | {m['dirt']:.1%} | "
                     f"{m['blown']:.1%} | {m['glare']:.1%} | {m['shadow']:.1%} | {m['score']:.2f}")
    return "\n".join(lines)


def sheet(tiles: list[tuple[str, np.ndarray]], out: Path) -> None:
    row(tiles, min(1400, max(t.shape[0] for _, t in tiles))).save(out, quality=90)


def looks(photos: list[Path], out: Path) -> None:
    """Один лист на все сомнительные пары пачки: пары пронумерованы, по две в ряду."""
    tiles = [(f"{i // 2 + 1}{'аб'[i % 2]}. {p.name}", read(p)) for i, p in enumerate(photos)]
    rows = [row(tiles[i:i + 4], 620) for i in range(0, len(tiles), 4)]
    page = Image.new("RGB", (max(r.width for r in rows), sum(r.height for r in rows)), "white")
    y = 0
    for r in rows:
        page.paste(r, (0, y))
        y += r.height
    out.parent.mkdir(parents=True, exist_ok=True)
    page.save(out, quality=88)


def row(tiles: list[tuple[str, np.ndarray]], high: int) -> Image.Image:
    """Картинки одного роста в ряд, над каждой — подпись."""
    ims = [Image.fromarray(cv2.cvtColor(cv2.resize(t, (max(1, int(t.shape[1] * high / t.shape[0])), high), interpolation=cv2.INTER_AREA),
                                        cv2.COLOR_BGR2RGB)) for _, t in tiles]
    page = Image.new("RGB", (sum(i.width for i in ims) + 16 * (len(ims) + 1), high + 70), "white")
    pen, font = ImageDraw.Draw(page), None
    for f in ("/System/Library/Fonts/Supplemental/Arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(f).exists():
            font = ImageFont.truetype(f, 24)
            break
    x = 16
    for (name, _), im in zip(tiles, ims):
        page.paste(im, (x, 54))
        if font:   # без шрифта с кириллицей подписи вышли бы квадратами
            while len(name) > 4 and pen.textlength(name, font=font) > im.width:
                name = "…" + name[2:]
            pen.text((x, 14), name, fill="black", font=font)
        x += im.width + 16
    return page


def command(photos: list[Path], out: Path, checked: bool, prints: bool = False, base: Path | None = None) -> int:
    photos = list(dict.fromkeys(p.resolve() for p in photos))
    if base and base.resolve() not in photos:
        print("--base — один из сводимых снимков.")
        return 2
    out = out.resolve()
    if missing := [p for p in photos if not p.is_file()]:
        print("Нет файла: " + ", ".join(map(str, missing)))
        return 2
    if len(photos) < 2:
        print("Нужно хотя бы два разных снимка.")
        return 2
    chart, table = beside(out)
    if out.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        print("Итог — .jpg или .png.")
        return 2
    if out.is_relative_to(paths.SOURCES.resolve()):
        print("В 1_sources лежат только оригиналы. Место итога — 2_transcripts/photos_processed/.")
        return 2
    if busy := [p.name for p in (out, chart, table) if p.exists()]:
        print("Уже есть: " + ", ".join(busy) + ". Чужое не затираю — дать другое имя.")
        return 2
    names = [p.name for p in photos]
    try:
        result, who, main, warped, rep = merge(photos, checked, photos.index(base.resolve()) if base else None)
    except Refuse as e:
        if e.report:
            print(explain(names, e.report))
        print(f"Не свожу: {e}")
        return 1
    print(explain(names, rep))
    print(f"Основа — {names[main]}: " + ("выбрана глазами (--base)." if base else "лучшая сумма резкости, контраста и полноты за вычетом бликов, пятен и тени."))
    for j, t in rep["taken"].items():
        f = rep["fit"][j]
        print(f"С {names[j]} взято: испорченные места — {t['places']:.1%} площади, соринки — {t['dirt']:.2%}, только оттенок — {t['dye']:.2%} "
              f"(наложение: сходство {f['match']:.2f}, расхождение {f['shift']:.1f} точки)")
    if prints:
        print("Это разные бумажные отпечатки одного негатива: взятое с другого могло закрыть и грязь самой бумаги.")
    print(f"Свет выровнен на {rep['light']:.0%} площади. Лиц: {rep['faces']}. "
          f"Резкость: лучший исходник {rep['sharp_before']:.3f}, итог {rep['sharp_after']:.3f}")
    write(out, names, result, who, main, warped, rep, prints)
    print(f"Итог: {out}\nКарта: {chart}\nСравнение: {table}\nПосмотреть лист сравнения: лица, швы, не пропало ли что-то нужное.")
    return 0


def beside(out: Path) -> tuple[Path, Path]:
    """Что ложится рядом с итогом: карта источников и лист сравнения."""
    return out.with_name(out.stem + "_карта.png"), out.with_name(out.stem + "_сравнение.jpg")


def write(out: Path, names: list[str], result, who, main: int, warped: dict, rep: dict, prints: bool) -> None:
    chart, table = beside(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    back = cv2.cvtColor(lum(result), cv2.COLOR_GRAY2BGR)
    order = [main] + [j for j in range(len(names)) if j != main]
    tint = np.array([COLORS[order.index(i) % len(COLORS)] for i in range(len(names))], "f4")[who]   # серая — всегда основа
    share = np.where(who == main, .15, .6)[..., None]
    tint, share = np.where(rep["dyed"][..., None] & (who == main)[..., None], np.float32(COLORS[1]), tint), np.where(rep["dyed"][..., None], .35, share)
    colored = (back * (1 - share) + tint * share).astype("u1")
    ps.save_image(out, result)
    ps.save_image(chart, colored)
    sheet([(("основа: " if j == main else "") + names[j], warped[j]) for j in order] + [("итог" + (" — из двух разных отпечатков" if prints else ""), result), ("цветное — с другого снимка", colored)], table)


def pair(a: Path, b: Path, out: Path, kind: str, only_best: bool) -> dict:
    """Для photo_watch.py: {"best": номер лучшего или None, "draft": черновик или None, "sheet": лист, "why": почему}.
    kind — ответ find: сводим только «один кадр»; у копии лучше та, где больше точек; сомнительную пару только показываем.
    Черновик прошлого раза перезаписывается."""
    names, table = [a.name, b.name], beside(out)[1]
    best, why = None, "решать глазами"
    pics = [read(a), read(b)]
    if kind == "copy":
        size = [(p.shape[0] * p.shape[1], f.stat().st_size) for p, f in zip(pics, (a, b))]
        best, why = int(size[1] > size[0]), "у лучшего больше точек или меньше сжатие"
    elif kind == "same":
        try:
            result, who, best, warped, rep = merge([a, b], only_best=only_best)
            write(out, names, result, who, best, warped, rep, False)
            return {"best": best, "draft": str(out), "sheet": str(table), "why": "с другого снимка закрыты дефекты лучшего"}
        except Refuse as e:
            why, best = str(e), e.report["base"] if e.report else None
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet([(("лучше: " if best == i else "") + names[i], p) for i, p in enumerate(pics)], table)
    return {"best": best, "draft": None, "sheet": str(table), "why": why}
