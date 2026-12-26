#!/usr/bin/env python3
"""Одинаковые фотографии: найти и свести в одну чистую.

Старую карточку часто переснимают телефоном дважды: на одном снимке блик, на другом тень. Команда находит такие пары и
собирает из них один снимок. Исходники не меняет и не удаляет — удаления здесь нет вообще.

  rodo photo-same find [папка или файлы] [--new <файлы>] [--json ФАЙЛ] [--all]
      без папки — все семейные снимки (messages и photos_family); --new — сверить только эти снимки с остальными;
      решённые пары не показывает, --all — показать и их
  rodo photo-same merge <снимок> <снимок> [ещё…] --out <файл.jpg> [--checked] [--prints] [--base <снимок>]
      рядом с итогом ложатся «…_карта.png» (что с какого снимка взято) и «…_сравнение.jpg» (исходники и итог);
      --checked — пару из группы «посмотреть глазами» человек или помощник посмотрел: это один кадр;
      --prints — на снимках два разных бумажных отпечатка: в листе сравнения так и будет написано;
      --base — основу выбрали глазами: числа не знают, что блик на пустом фоне лучше блика на лице
  rodo photo-same pair <снимок> <снимок> --out <файл.jpg> --kind same|copy|look [--no-draft]
      для программы: который лучше, черновик сведения, если он есть, и лист сравнения; ответ — JSON (так зовёт photo_watch.py)
  rodo photo-same looks <снимок> <снимок> [ещё пара…] --out <лист.jpg>
      один лист на все пары, которые надо посмотреть глазами
  rodo photo-same decide <снимок> <снимок> [ещё…] --best <снимок> | --different | --merged <файл> | --same
      запомнить решение; хранится в дереве (3_research/tree_data/photo_same.tsv), карточек не меняет. Передумали — позвать ещё раз;
      --same — один кадр, а какой снимок брать, ещё не решено: пара остаётся в «ждут решения»

find делит найденное на пять групп: копия файла; один кадр (можно сводить); вырезка из большого снимка; посмотреть
глазами; другой кадр той же сцены (не сводить). Одна это карточка или два отпечатка
с одного негатива, по числам не отличить: общие соринки бывают и у отпечатков, — это решают глазами, по заломам и пятнам бумаги.
Признаки снимков хранятся по содержимому файла: второй запуск — секунды.
Не больше пяти процессов (--jobs). Нужен OpenCV — он в окружении для фото (tools/setup/photo.sh), команда уходит туда сама.
"""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

for _v in ("OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "OMP_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402


def photo_python() -> Path | None:
    """Python окружения для фото, если сейчас работает не он."""
    py = paths.PHOTO_VENV / "bin" / "python"
    return py if py.exists() and Path(sys.prefix).resolve() != paths.PHOTO_VENV.resolve() else None


try:
    import cv2  # noqa: F401
except ImportError:
    if __name__ != "__main__":
        raise
    if not (_py := photo_python()):
        sys.exit("Нет OpenCV. Поставить окружение для фото: bash tools/setup/photo.sh")
    os.execv(_py, [str(_py), __file__, *sys.argv[1:]])

import numpy as np  # noqa: E402

import _photo_align as al  # noqa: E402
import _photo_decided as decided  # noqa: E402

IMG = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tif", ".tiff"}
CACHE = paths.CACHE / "photo_same"
VERSION = "6"        # поменял признаки или сверку — подними: старый кэш не подойдёт
STRONG = 200         # сколько самых сильных точек смотрит грубый отсев
QUICK = 900          # сколько — быстрая прикидка перед полной сверкой
FACE = .96           # у повторов лица сходятся на 0,98 и выше; у пары с другим выражением — 0,91
KINDS = {"copy": "Тот же файл или его сжатая копия", "same": "Один кадр: карточка снята ещё раз или второй отпечаток — можно сводить",
         "crop": "Вырезка из большого снимка — не повтор, оставить", "look": "Посмотреть глазами",
         "other": "Другой кадр той же сцены или похожий бланк — не сводить"}


def verdict(r: dict) -> tuple[str, str]:
    """Кто это друг другу и почему. Границы — по настоящим парам, разобранным глазами (26.12.2026): у одной карточки
    на месте от 52 до 99 % клеток и спорят до 16 %; у других кадров на месте не больше 44 %, спорят от 27 %. Между ними —
    человеку. Сдвинувшаяся фигура решает сама, как бы хорошо ни лёг фон."""
    small, big = sorted((r["cover_a"], r["cover_b"]))
    if r["cells"] < 20 or r["seen"] < .15:
        return "look", "мало деталей, чтобы сравнить"
    if r["face"] < FACE and r["match"] >= .45 and r["clash"] <= .25:
        return "look", f"кадр совпал, а лицо — нет (сходство {r['face']:.2f}): другое выражение или лицо испорчено; не сводить"
    if r["corr"] >= .995 and r["diff"] < 3 and small > .97:
        return "copy", "яркость совпадает точка в точку"
    if r["match"] < .45 or r["clash"] > .25:
        return "other", f"на месте только {r['match']:.0%} деталей"
    if r["hole"] > .15:
        return "other", f"фон совпал, но сплошное пятно в {r['hole']:.0%} кадра — другое"
    if r["moved"] > .025:
        return "other", f"фон совпал, но {r['moved']:.1%} деталей сдвинулись"
    if r["moved"] > .008:   # так бывает и у повтора: на столе сдвинулся соседний предмет
        return "look", f"почти всё совпало, но {r['moved']:.1%} деталей сдвинулись"
    if r["match"] < .72 or r["clash"] > .17 or r["hole"] > .06:
        return "look", f"на месте {r['match']:.0%} деталей, спорят {r['clash']:.0%}"
    if small < .6:
        return ("crop", f"это {small:.0%} большого снимка") if big > .85 else ("look", "кадры перекрываются частью")
    return "same", f"на месте {r['match']:.0%} деталей, спорят {r['clash']:.0%}"


# ── Признаки снимков ────────────────────────────────────────────────────────────────────────────────────────────────

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:32]


def _save(file: Path, **data) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(f".{os.getpid()}.npz")
    np.savez(tmp, **data)
    tmp.replace(file)


def _write(file: Path, text: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(f".{os.getpid()}")
    tmp.write_text(text)
    tmp.replace(file)


def _feature_file(key: str) -> Path:
    return CACHE / f"v{VERSION}" / f"{key}.npz"


def prepare(path: str) -> tuple[str, str, str]:
    """(путь, ключ по содержимому, ошибка). Признаки кладёт в кэш."""
    try:
        key = sha(Path(path))
        if not _feature_file(key).exists():
            g = al.gray(Path(path))
            pts, desc = al.features(g)
            _, jpg = cv2.imencode(".jpg", g, [cv2.IMWRITE_JPEG_QUALITY, 96])
            _save(_feature_file(key), gray=jpg, pts=pts, desc=np.round(desc * 255).astype("u1"))
        return path, key, ""
    except Exception as e:   # один битый файл не должен остановить весь прогон; он попадёт в отчёт
        return path, "", f"{type(e).__name__}: {e}"


def load(key: str):
    with np.load(_feature_file(key)) as z:
        d = z["desc"].astype("f4") / 255
        return cv2.imdecode(z["gray"], cv2.IMREAD_GRAYSCALE), (z["pts"], d / (np.linalg.norm(d, axis=1, keepdims=True) + 1e-6))


def _strong(key: str) -> np.ndarray:
    with np.load(_feature_file(key)) as z:
        d = z["desc"][:STRONG].astype("f4") / 255
    d /= np.linalg.norm(d, axis=1, keepdims=True) + 1e-6
    return np.pad(d, ((0, STRONG - len(d)), (0, 0)))


_ALL = None


def _set_all(a):
    global _ALL
    _ALL = a


def _rough(i: int) -> list[int]:
    """С какими снимками после i-го есть хоть восемь общих сильных точек."""
    rest = _ALL[i + 1:]
    if not len(rest):
        return []
    s = (_ALL[i] @ rest.reshape(-1, 128).T).reshape(STRONG, len(rest), STRONG)
    two = np.partition(s, STRONG - 2, 2)[:, :, -2:]
    near = (2 - 2 * two[:, :, 1]) < .6 * (2 - 2 * two[:, :, 0])
    return [i + 1 + int(j) for j in np.nonzero(near.sum(0) >= 8)[0]]


def check(pair: tuple[str, str]) -> tuple[tuple[str, str], dict | None]:
    """Полная сверка двух снимков по ключам; None — общих точек нет."""
    ka, kb = sorted(pair)
    file = CACHE / f"v{VERSION}" / "pairs" / ka[:2] / f"{ka}_{kb}.json"
    if file.exists():
        return (ka, kb), json.loads(file.read_text())
    (ga, fa), (gb, fb) = load(ka), load(kb)
    r = compare_gray(ga, fa, gb, fb)
    _write(file, json.dumps(r))
    return (ka, kb), r


def compare_gray(ga, fa, gb, fb) -> dict | None:
    H, _ = al.homography(*[(p[:QUICK], d[:QUICK]) for p, d in (fa, fb)])
    if H is None or not al.worth(ga, gb, H):   # дёшево отбросить явно разные: таких — девять пар из десяти
        return None
    H, n = al.homography(fa, fb)
    if H is None:
        return None
    u, v = al.positions(H, None, ga.shape)
    here = float(((u >= 0) & (v >= 0) & (u < gb.shape[1]) & (v < gb.shape[0])).mean())
    if al._back_cover(H, ga.shape, gb.shape) > here:   # основой — тот, что целиком есть на другом: так вырезка не мельчает
        ga, gb = gb, ga
        H, n = al.homography(fb, fa)
        if H is None:
            return None
    r = al.compare(ga, gb, H)
    r["points"], r["face"] = n, 1.
    if verdict(r)[0] in ("copy", "same", "look"):   # распознавание лиц небыстрое — только там, где оно решает
        r["face"] = al.face_match(ga, gb, H)
    return r


def save_image(out: Path, img: np.ndarray) -> None:
    ok, data = cv2.imencode(out.suffix, img, [cv2.IMWRITE_JPEG_QUALITY, 96])
    if not ok:
        sys.exit(f"Не записать {out}")
    out.write_bytes(data.tobytes())


# ── Поиск ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def pictures(where: list[Path]) -> list[Path]:
    out = []
    for w in where:
        if not w.exists():
            sys.exit(f"Нет такого файла или папки: {w}")
        out += sorted(p for p in w.rglob("*") if p.suffix.lower() in IMG and p.is_file()) if w.is_dir() else [w]
    return list(dict.fromkeys(p.resolve() for p in out))


def groups(keys: list[str], kind: dict[tuple[str, str], str], again=lambda pair: None) -> tuple[list[list[str]], list[tuple[str, str]]]:
    """Собрать пары «одна карточка» в группы. В группе каждый похож на каждого: A–B и B–C не тянут за собой непохожих A
    и C. again(пара) — доспросить пару, которую грубый отсев не увидел. Второе — пары, которые из-за этого не вошли."""
    def same(a, b):
        p = tuple(sorted((a, b)))
        if p not in kind:
            kind[p] = again(p) or "none"
        return kind[p] in ("same", "copy")
    home = {k: [k] for k in keys}
    left = []
    for a, b in [p for p, k in kind.items() if k in ("copy", "same")]:   # пары приходят от самых похожих
        ga, gb = home[a], home[b]
        if ga is gb:
            continue
        if all(same(x, y) for x in ga for y in gb):
            ga += gb
            for x in gb:
                home[x] = ga
        else:
            left.append((a, b))
    seen, out = set(), []
    for g in home.values():
        if len(g) > 1 and id(g) not in seen:
            seen.add(id(g))
            out.append(g)
    return out, left


def pool(jobs: int, init=None, arg=()):
    import multiprocessing as mp
    return mp.get_context("spawn").Pool(jobs, init, arg)


def find(where: list[Path], new: list[Path], jobs: int, say=print) -> dict:
    t0 = time.time()
    new = pictures(new)
    files = list(dict.fromkeys(pictures(where) + new))
    with pool(jobs) as P:
        ready = P.map(prepare, [str(f) for f in files], chunksize=4)
        broken = [(p, e) for p, k, e in ready if e]
        by_key: dict[str, list[str]] = {}
        for p, k, e in ready:
            if not e:
                by_key.setdefault(k, []).append(p)
        fresh = {k for k, ps in by_key.items() if any(Path(p) in new for p in ps)}
        keys = sorted(by_key, key=lambda k: by_key[k][0])
        say(f"Снимков: {len(files)}, разных файлов: {len(keys)}; признаки готовы, {time.time() - t0:.0f} с", file=sys.stderr)
    # грубый отсев пар помнит, кого с кем уже сверял: второй раз считаем только новые файлы
    memo = CACHE / f"v{VERSION}" / "rough.json"
    old = json.loads(memo.read_text()) if memo.exists() else {"keys": [], "pairs": []}
    known = {k for k in old["keys"] if _feature_file(k).exists()}
    # файл удалили или переписали — признаки его остались: с ними новый сверяем тоже, иначе память о парах была бы дырявой
    now, keys = set(keys), keys + sorted(known - set(keys))
    keys.sort(key=lambda k: k in known)
    unseen = sum(k not in known for k in keys)
    if unseen:   # известный файл со всеми известными сверен — значит, строк столько, сколько незнакомых
        with pool(jobs, _set_all, (np.stack([_strong(k) for k in keys]),)) as P:
            old["pairs"] += [[keys[i], keys[j]] for i, js in enumerate(P.imap(_rough, range(unseen), 2)) for j in js]
        _write(memo, json.dumps({"keys": keys, "pairs": old["pairs"]}))
    keys = [k for k in keys if k in now]
    pairs = [(a, b) for a, b in old["pairs"] if a in now and b in now and (not new or a in fresh or b in fresh)]
    with pool(jobs) as P:
        say(f"Похожих на вид пар: {len(pairs)}, {time.time() - t0:.0f} с", file=sys.stderr)
        got = {p: r for p, r in P.imap_unordered(check, pairs, 2) if r}
    judged = {p: verdict(r) for p, r in got.items()}
    order = sorted(judged, key=lambda p: -got[p]["match"])
    kind = {p: judged[p][0] for p in order}

    def again(p):
        r = check(p)[1]
        if r:
            got[p], judged[p] = r, verdict(r)
            return judged[p][0]
        return None
    sets, left = groups(keys, kind, again)
    out = {k: [] for k in KINDS}
    for k in keys:
        if len(by_key[k]) > 1:
            out["copy"].append({"files": by_key[k], "why": "файлы одинаковы до байта"})
    for g in sets:
        inside = [tuple(sorted((a, b))) for i, a in enumerate(g) for b in g[i + 1:]]
        worst = min(inside, key=lambda p: got[p]["match"])
        # в группе и копии файла, и другой снимок той же карточки — это «одна карточка»; только копии — «копия»
        what = "copy" if all(kind[p] == "copy" for p in inside) else "same"
        out[what].append({"files": [by_key[k][0] for k in g], "why": judged[worst][1]})
    member = {k: i for i, g in enumerate(sets) for k in g}
    told = set()
    for p in order:
        what, why = judged[p]
        if what in ("copy", "same"):
            if p not in left:
                continue
            what, why = "look", why + "; но с остальными из своей группы один из них не совпал"
        elif member.get(p[0], p[0]) == member.get(p[1], p[1]):
            continue
        mark = (what, *sorted(str(member.get(k, k)) for k in p))
        if mark in told:   # та же пара через копию
            continue
        told.add(mark)
        if what == "other" and got[p]["match"] < .25:   # общего слишком мало, чтобы об этом говорить
            continue
        out[what].append({"files": [by_key[k][0] for k in p], "why": why})
    return {"groups": out, "broken": broken, "photos": len(files), "seconds": round(time.time() - t0, 1)}


def show(res: dict) -> None:
    for k, title in KINDS.items():
        rows = res["groups"][k]
        print(f"\n{title}: {len(rows)}")
        for r in rows:
            if k == "copy":   # копий бывает под сотню, решать по ним нечего — по строке на группу
                print("  — " + " = ".join(str(paths.rel(f)) for f in r["files"]))
                continue
            print(f"  — {r['why']}")
            for f in r["files"]:
                print(f"      {paths.rel(f)}")
    if res["broken"]:
        print(f"\nНе прочитались, в поиск не попали: {len(res['broken'])}")
        for f, e in res["broken"]:
            print(f"      {paths.rel(f)} — {e}")
    print(f"\nВсего снимков: {res['photos']}, время: {res['seconds']} с")


def hide_decided(res: dict) -> int:
    """Убрать из найденного то, о чём уже решили; возвращает, сколько групп убрано."""
    known = decided.closed()
    gone = 0
    for what in ("copy", "same", "look", "other") if known else ():
        rows = res["groups"][what]
        res["groups"][what] = [r for r in rows if not decided.all_decided([decided.key(Path(f)) for f in r["files"]], known)]
        gone += len(rows) - len(res["groups"][what])
    return gone


def decide(photos: list[Path], best: Path | None, different: bool, merged: Path | None, same: bool = False) -> int:
    photos = list(dict.fromkeys(p.resolve() for p in photos))
    if missing := [p for p in (*photos, *filter(None, (best, merged))) if not p.is_file()]:
        print("Нет файла: " + ", ".join(map(str, missing)))
        return 2
    if len(photos) < 2 or best and best.resolve() not in photos:
        print("Нужно хотя бы два разных снимка." if len(photos) < 2 else "--best — один из этих снимков.")
        return 2
    answer = decided.SAME if same else decided.DIFFERENT if different else decided.ONE if best else decided.MERGED
    n = decided.decide(photos, answer, best or merged)
    print(f"Запомнил: {answer}{' ' + (best or merged).name if best or merged else ''} (пар: {n}). Карточки не менял. "
          f"Файл решений — {paths.rel(paths.PHOTO_DECIDED)}, в git.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="rodo photo-same", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find", help="найти одинаковые")
    f.add_argument("where", nargs="*", type=Path)
    f.add_argument("--new", nargs="+", type=Path, default=[], help="сверить только эти снимки с остальными")
    f.add_argument("--json", type=Path, help="записать найденное ещё и сюда")
    f.add_argument("--all", action="store_true", help="показать и решённые пары")
    f.add_argument("--jobs", type=int, default=5, help="процессов, не больше 5")
    m = sub.add_parser("merge", help="свести в один")
    m.add_argument("photos", nargs="+", type=Path)
    m.add_argument("--out", required=True, type=Path)
    m.add_argument("--checked", action="store_true", help="пару посмотрели глазами: это один кадр")
    m.add_argument("--prints", action="store_true", help="это два разных отпечатка одного негатива — так подписать лист")
    m.add_argument("--base", type=Path, help="какой снимок взять основой (иначе выберет по числам)")
    p = sub.add_parser("pair", help="для программы: лучший снимок, черновик и лист сравнения")
    p.add_argument("photos", nargs=2, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--kind", choices=("same", "copy", "look"), default="same", help="что ответил find; look и copy не сводим")
    p.add_argument("--no-draft", action="store_true", help="не сводить, только назвать лучший")
    k = sub.add_parser("looks", help="один лист на несколько пар")
    k.add_argument("photos", nargs="+", type=Path)
    k.add_argument("--out", required=True, type=Path)
    d = sub.add_parser("decide", help="запомнить решение о паре")
    d.add_argument("photos", nargs="+", type=Path)
    how = d.add_mutually_exclusive_group(required=True)
    how.add_argument("--best", type=Path, help="один кадр, берём этот снимок")
    how.add_argument("--different", action="store_true", help="это разные кадры")
    how.add_argument("--same", action="store_true", help="один кадр; какой брать — решим потом")
    how.add_argument("--merged", type=Path, help="один кадр, свели в этот файл")
    a = ap.parse_args(argv)
    if a.cmd == "find":
        res = find(a.where or [paths.FAMILY / "messages", paths.PHOTOS_FAMILY], a.new, max(1, min(5, a.jobs)))
        gone = 0 if a.all else hide_decided(res)
        show(res)
        if gone:
            print(f"Уже решено и не показано групп: {gone} (показать — --all)")
        if a.json:
            a.json.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0
    if a.cmd == "decide":
        return decide(a.photos, a.best, a.different, a.merged, a.same)
    sys.modules.setdefault("photo_same", sys.modules[__name__])   # _photo_merge берёт приговор отсюда, а не из второй копии
    import _photo_merge
    if a.cmd == "pair":
        print(json.dumps(_photo_merge.pair(*a.photos, a.out, a.kind, a.no_draft), ensure_ascii=False))
        return 0
    if a.cmd == "looks":
        _photo_merge.looks(a.photos, a.out)
        return 0
    return _photo_merge.command(a.photos, a.out, a.checked, a.prints, a.base)


if __name__ == "__main__":
    sys.exit(main())
