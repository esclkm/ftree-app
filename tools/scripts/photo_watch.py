#!/usr/bin/env python3
"""Новые фото сверяются на повторы сами, без Claude.

Что делает. Появились снимки в 1_sources/family/messages или photos_family — программа ждёт конца копирования, сверяет их
со всеми прежними (photo_same.py find) и по каждому отвечает: новое / такое уже есть и прежнее лучше / такое уже есть и
новое лучше / можно свести / посмотреть глазами. Для повторов сразу готовит лист сравнения, а где можно свести — черновик.
Черновики лежат в кэше (photo_watch/), не в дереве и не в облаке. Нашлись повторы — уведомление и строка в сводке при старте
разговора; нет — без шума. Потом
те же снимки получает photo_groups.py: что из них — та же съёмка или событие; итог один, в файл групп ничего не пишется.
Сомнительные пары — на одном листе на пачку. Время пачки ограничено (LIMIT): не уложились —
черновика не будет, только ответ, который снимок лучше. Карточки, описи и 1_sources не меняет, ничего не удаляет: решает человек.

Когда запускается. macOS зовёт при изменении папок, которые были при установке, и ещё раз в 15 минут: вложенные папки,
появившиеся позже, macOS не видит. И при старте разговора (sync.py status), если остались несверенные. Всё в фоне, один
проход за раз, два процесса.

Команды:
  rodo photo-watch install     — включить; всё, что уже лежит, считается сверенным
  rodo photo-watch status      — что ждёт решения и чем кончилась последняя сверка; у повтора назван прежний снимок
                                 (--json — последняя пачка для программ: новые, повторы «новый: прежний», сомнительные)
  rodo photo-watch looked "что увидели"  — лист сомнительных пар посмотрели: второй раз не смотреть
  rodo photo-watch run         — один проход (так зовёт macOS; можно руками, если слежение хоть раз включали)
  rodo photo-watch wait <снимок> <снимок> [ещё пара…]  — поставить известные пары в очередь «ждут решения»
  rodo photo-watch uninstall   — выключить; что сверено и что ждёт — помнит
Решение по паре — rodo photo-same decide: пара больше не покажется, даже если файлы переименовать.
Лог и состояние — photo_watch.log и .json в кэше (только на этом Mac); решения — в дереве, под git.
"""
import datetime
import json
import os
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _photo_decided as decided  # noqa: E402
import _watch  # noqa: E402
import paths  # noqa: E402

WATCH = _watch.Watch("photo-watch")
DRAFTS = paths.CACHE / "photo_watch"
FOLDERS = (paths.FAMILY / "messages", paths.PHOTOS_FAMILY)
IMG = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tif", ".tiff"}
EVERY = 15 * 60      # догоняющий проход, секунд
WAIT = 5             # между замерами размера, пока файл копируется
JOBS = 2
LIMIT, LIMIT_EACH = 60, 4.5   # секунд на пачку: минута, а на большую — по 4,5 на снимок (40 снимков — 3 минуты)
SHOWN = 10           # имён новых снимков без года в status
DRAFT = 25           # столько перед пределом новый черновик уже не начинаем: только называем лучший снимок
ANSWERS = {"merge": "можно свести", "old": "такое уже есть, прежнее лучше", "new": "такое уже есть, новое лучше",
           "repeat": "одно и то же, лучше отмеченное",
           "look": "посмотреть глазами", "fresh": "новое", "exact": "точная копия файла, который уже есть",
           "known": "повтор, о котором уже решили", "broken": "не прочиталось"}


# ── Что лежит в папках и что уже сверено ────────────────────────────────────────────────────────────────────────────

def load() -> dict | None:
    """Состояние слежения; None — его здесь не включали (или кэш достался от другого дерева)."""
    st = WATCH.load({})
    return st if st.get("root") == str(paths.ROOT) else None


def on_disk() -> dict[str, list[int]]:
    """{путь от корня: [размер, время]}. Пустой файл — ещё копируется: появится в следующий раз."""
    out = {}
    for folder in FOLDERS:
        for d, _, names in os.walk(folder):
            for n in names:
                if not n.startswith(".") and os.path.splitext(n)[1].lower() in IMG:
                    p = os.path.join(d, n)
                    try:
                        s = os.stat(p)
                    except OSError:
                        continue
                    if s.st_size:
                        out[paths.rel(p)] = [s.st_size, s.st_mtime_ns]
    return out


def unseen(st: dict) -> list[str]:
    return sorted(f for f, stat in on_disk().items() if st["index"].get(f, [])[:2] != stat)


def take(st: dict, files: list[str]) -> tuple[list[str], list[dict]]:
    """Внести файлы в список виденных. Возвращает (что сверять, что ясно без сверки): переименованный файл и файл, в
    который дописали имена людей, — не новость вовсе; точная копия — ответ уже есть."""
    now, seen = on_disk(), set(st["seen"])
    fresh, clear = [], []
    st["index"] = {f: row for f, row in st["index"].items() if f in now}
    for f in files:
        if f not in now:
            continue
        k = decided.key(paths.ROOT / f)
        twin = next((g for g, row in st["index"].items() if row[2] == k and g != f), None)
        if k not in seen:
            fresh.append(f)
        elif twin and f not in st["index"]:
            clear.append({"file": f, "answer": "exact", "why": twin, "old": twin})
        st["index"][f] = [*now[f], k]
        seen.add(k)
    st["seen"] = sorted(seen)
    return fresh, clear


# ── Сверка ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def photo_same(*args) -> str:
    """Что ответил photo_same.py; не вышло — исключение с последней строкой его жалобы."""
    r = subprocess.run([str(paths.PY), str(Path(__file__).with_name("photo_same.py")), *map(str, args)], cwd=paths.ROOT,
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(((r.stderr or r.stdout).strip().splitlines() or [f"код {r.returncode}"])[-1])
    return r.stdout


def find(where: list[Path], new: list[str]) -> dict:
    out = DRAFTS / "найдено.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    photo_same("find", *where, "--all", "--jobs", JOBS, "--json", out,
               *(["--new", *[paths.ROOT / f for f in new]] if new else []))
    res = json.loads(out.read_text(encoding="utf-8"))
    for rows in res["groups"].values():
        for r in rows:
            r["files"] = [paths.rel(f) for f in r["files"]]
    return res


def compare(st: dict, late: float, new: str, olds: list[str], kind: str, why: str) -> dict:
    """Пара, которая ждёт решения: кто лучше, лист сравнения и черновик. Старых несколько — рядом кладём первый. Позже
    late (часы time.monotonic) черновик не начинаем — только называем лучший."""
    keys = [st["index"][f][2] for f in (new, *olds)]
    row = {"file": new, "keys": keys, "answer": "look", "why": why, "old": olds[0]}
    if kind == "look":   # для них — общий лист на пачку
        return row
    try:
        two = sorted((olds[0], new))   # порядок всегда один: на грани «стоит ли сводить» от него зависит ответ
        said = photo_same("pair", *(paths.ROOT / f for f in two), "--kind", kind,
                          "--out", DRAFTS / f"{keys[0][:10]}_{keys[1][:10]}.jpg", *(["--no-draft"] if time.monotonic() > late else []))
        got = json.loads(said.splitlines()[-1])
    except (RuntimeError, ValueError, IndexError) as e:   # одна пара не сравнилась — остальные не ждут
        return row | {"why": f"{why}; лист не собрался: {e}"}
    if got["best"] is not None:
        best = two[got["best"]]
        row["best"] = st["index"][best][2]
        row["answer"] = "merge" if got["draft"] else "new" if best == new else "old"
    return row | {"draft": got["draft"], "sheet": got["sheet"], "why": f"{why}; {got['why']}"}


def compare_all(st: dict, late: float, pairs: list[tuple]) -> list[dict]:
    """Все пары пачки; сомнительные — на один лист."""
    with ThreadPoolExecutor(JOBS) as pool:
        rows = list(pool.map(lambda p: compare(st, late, *p), pairs))
    if unsure := [r for r in rows if r["answer"] == "look"]:
        out = DRAFTS / f"посмотреть_{datetime.datetime.now():%Y-%m-%d_%H%M%S}.jpg"
        try:
            photo_same("looks", *(paths.ROOT / f for r in unsure for f in (r["old"], r["file"])), "--out", out)
            for i, r in enumerate(unsure, 1):
                r |= {"sheet": str(out), "number": i}
        except RuntimeError as e:
            WATCH.log(f"лист сомнительных пар не собрался: {e}")
    return rows


def judge(st: dict, new: list[str]) -> list[dict]:
    """Ответ по каждому новому снимку. Две новые пересъёмки одной карточки: первая — новая, вторая — повтор."""
    late = time.monotonic() + max(LIMIT, LIMIT_EACH * len(new)) - DRAFT
    res = find([f for f in FOLDERS if f.is_dir()], new)
    known, turn = decided.load(), {f: i for i, f in enumerate(new)}
    broken = {paths.rel(f): e for f, e in res["broken"]}
    out, pairs = [], []
    for f in new:
        if f in broken:
            out.append({"file": f, "answer": "broken", "why": broken[f]})
            continue
        row = {"file": f, "answer": "fresh", "why": ""}
        for kind in ("same", "copy", "look"):
            near = [(g, r["why"]) for r in res["groups"][kind] if f in r["files"]
                    for g in r["files"] if g != f and turn.get(g, -1) < turn[f] and g in st["index"]]
            said = {g: known.get(decided.pair(st["index"][f][2], st["index"][g][2]), [None])[0] for g, _ in near}
            open_ = [(g, why) for g, why in near if said[g] is None]
            if open_:
                row = None
                pairs.append((f, [g for g, _ in open_], kind, open_[0][1]))
                break
            if same := [g for g in said if said[g] != decided.DIFFERENT]:
                row = {"file": f, "answer": "known", "why": same[0], "old": same[0]}
        if row:
            out.append(row)
    return out + compare_all(st, late, pairs)


def judge_asked(st: dict) -> list[dict]:
    """Пары, которые человек сам поставил в очередь (wait)."""
    asked = [p for p in st["ask"] if all(f in st["index"] for f in p)]
    if not asked:
        return []
    res = find([paths.ROOT / f for f in dict.fromkeys(sum(asked, []))], [])
    pairs = []
    for a, b in asked:
        kind, why = next(((k, r["why"]) for k in ("same", "copy", "look") for r in res["groups"][k]
                          if a in r["files"] and b in r["files"]), ("look", "сама программа повтора здесь не видит"))
        pairs.append((a, [b], kind, why))
    rows = compare_all(st, time.monotonic() + LIMIT_EACH * 2 * len(pairs), pairs)
    # обе давно лежат: «новое» и «прежнее» здесь ни о чём
    return [r | {"answer": "repeat"} if r["answer"] in ("old", "new") else r for r in rows]


def waiting(st: dict) -> list[dict]:
    """Что ждёт решения: пара не решена, и оба снимка ещё лежат в папках. Имена — нынешние."""
    known, where = decided.closed(), {row[2]: f for f, row in st["index"].items()}
    said, out = decided.load(), []
    for r in st["pending"]:
        first, *rest = r["keys"]
        left = [k for k in rest if decided.pair(first, k) not in known and k in where]
        if first in where and left:
            sure = {v[0] for k in left if (v := said.get(decided.pair(first, k)))}
            out.append(r | {"files": [where[first], *(where[k] for k in left)], "one": decided.SAME in sure})
    return out


def suggest_groups(batch: dict) -> list[dict]:
    """Какие из новых снимков — та же съёмка или то же событие, что другие (photo_groups.py suggest). Повторы передаём
    как «новый=прежний»; сомнительные пары — нет: сначала решить, повтор ли это. В файл групп ничего не пишем."""
    out = DRAFTS / "группы.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    same = [f"{new}={old}" for new, old in batch["same"].items()]
    if not batch["new"] and not same:
        return []
    r = subprocess.run([str(paths.PY), str(Path(__file__).with_name("photo_groups.py")), "suggest", "--json", str(out),
                        *(["--new", *batch["new"]] if batch["new"] else []), *(["--same", *same] if same else [])],
                       cwd=paths.ROOT, capture_output=True, text=True)
    if not out.exists():
        raise RuntimeError(((r.stderr or r.stdout).strip().splitlines() or [f"код {r.returncode}"])[-1])
    return json.loads(out.read_text(encoding="utf-8"))


def open_groups(st: dict) -> list[dict]:
    """Предложенные группы, которых ещё нет в файле групп (с любым ответом), и снимки которых не пропали."""
    if not st.get("groups"):
        return []
    import photo_groups as pg
    there, known = {Path(f).name for f in st["index"]}, [{pg.key(x) for x in g["photos"]} for g in pg.load()]
    return [g for g in st["groups"] if any(x in there for x in g["photos"]) and not any({pg.key(x) for x in g["photos"]} <= k for k in known)]


def newcomers(st: dict) -> list[str]:
    """Новые снимки всех пачек, пока у них нет года: следующая пачка прежних не вытесняет. Помним по картинке — имя могут сменить."""
    where = {row[2]: f for f, row in st["index"].items()}
    keys = st["newcomers"] if "newcomers" in st else [st["index"][f][2] for f in last_batch(st)["new"] if f in st["index"]]
    return [where[k] for k in keys if k in where]


def undated(st: dict) -> list[str]:
    """Из них — без года. Документы и могилы не считаем: год съёмки им не нужен."""
    if not (new := newcomers(st)):
        return []
    import _photo_dates
    import avatar
    return [f for f in new if not (avatar.GRAVE.search(f) or avatar.DOC.search(Path(f).name) and not avatar.DOC_PHOTO.search(f))
            and not _photo_dates.when(f, paths.ROOT / f)]


def say(rows: list[dict]) -> str:
    """«3 повтора, 1 можно свести»"""
    n = Counter(r["answer"] for r in rows)
    parts = [(n["old"] + n["new"] + n["repeat"], "повторов"), (n["merge"], "можно свести"), (n["look"], "посмотреть глазами")]
    return ", ".join(f"{word}: {k}" for k, word in parts if k)


def batch_line(rows: list[dict]) -> str:
    n = Counter(r["answer"] for r in rows)
    quiet = [(n["exact"], "точных копий"), (n["known"], "уже решённых"), (n["broken"], "не прочиталось")]
    return "; ".join([f"фото сверено: {len(rows)}, новых: {n['fresh']}", *filter(None, [say(rows)]),
                      *(f"{word}: {k}" for k, word in quiet if k)])


# ── Команды ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def cmd_run() -> int:
    with WATCH.alone() as alone:
        st = load() if alone else None
        if not st:   # второй проход не нужен: первый заберёт и новое; не включали — нечего и делать
            return 0
        os.nice(10)
        if not st.get("ready"):   # после установки: признаки всех прежних — в кэш, чтобы первая же пачка не ждала минуты
            try:
                find([f for f in FOLDERS if f.is_dir()], [])
                WATCH.save(st := (load() or st) | {"ready": True, "error": ""})
            except (RuntimeError, ValueError) as e:
                WATCH.log(f"признаки прежних снимков не посчитались: {e}")
                WATCH.save((load() or st) | {"error": str(e)})
                return 1
        while (new := unseen(st)) or st["ask"]:
            ready = [paths.rel(p) for p in _watch.settled([paths.ROOT / f for f in new], WAIT)] if new else []
            t0 = datetime.datetime.now()
            fresh, rows = take(st, ready)
            try:
                rows += judge(st, fresh) if fresh else []
                asked = judge_asked(st)
            except (RuntimeError, ValueError) as e:   # состояние не сохраняем: эти же снимки сверит следующий проход
                WATCH.log(f"сверка не вышла: {e}")
                WATCH.save((load() or st) | {"error": str(e)})
                return 1
            fresh_rows = [r for r in rows + asked if "keys" in r]
            again = {frozenset(r["keys"]) for r in fresh_rows}   # поставили ту же пару второй раз — строка одна
            st["pending"] = [r for r in waiting(st) if frozenset(r["keys"]) not in again] + fresh_rows
            st |= {"ask": [], "error": ""}
            if rows:
                left = undated(st) + [r["file"] for r in rows if r["answer"] == "fresh"]
                st["newcomers"] = list(dict.fromkeys(st["index"][f][2] for f in left if f in st["index"]))
                st["batch"] = {"at": f"{t0:%Y-%m-%d %H:%M}", "rows": rows}
                WATCH.log(f"{batch_line(rows)}; {(datetime.datetime.now() - t0).seconds} с")
            WATCH.save(st)   # повторы записаны; события — отдельно: не нашлись или сломались — повторы уже на месте
            groups = []
            if rows:
                try:
                    groups = suggest_groups(last_batch(st))
                except (RuntimeError, ValueError) as e:
                    WATCH.log(f"события не подобрались: {e}")
                    st["batch"]["groups_error"] = str(e)
                st["groups"] = open_groups(st) + groups
                st["batch"]["seconds"] = (datetime.datetime.now() - t0).seconds
                WATCH.log(f"предложено групп: {len(groups)}; вся пачка — {st['batch']['seconds']} с")
                WATCH.save(st)
            found = [say([r for r in rows if "keys" in r]), f"рядом с другими: {len(groups)}" if groups else ""]
            if text := ", ".join(filter(None, found)):
                _watch.notify(f"Фото: {len(rows)}. {text[0].upper() + text[1:]} — ждёт решения")
            if new and not ready:
                break
    return 0


def cmd_install() -> int:
    with WATCH.alone() as alone:
        if not alone:
            print("Сейчас идёт сверка — повторить через пару минут.")
            return 1
        if not load():
            st = {"root": str(paths.ROOT), "index": {}, "seen": [], "pending": [], "ask": [], "batch": None, "error": "", "ready": False,
                  "groups": []}
            take(st, list(on_disk()))
            WATCH.save(st)
            print(f"Уже лежащее считается сверенным: {len(st['index'])}.")
    # "Background" macOS душит: пачка из 5 снимков шла дольше 160 с вместо 35. Вежливость — os.nice и два процесса
    inside = [d for f in FOLDERS if f.is_dir() for d in (f, *(p for p in sorted(f.rglob("*")) if p.is_dir()))]
    if err := WATCH.install(__file__, inside, EVERY, "Standard"):
        print(f"launchctl не принял: {err}")
        return 1
    print(f"Слежение стоит: папок {len(inside)}, и раз в {EVERY // 60} минут — догоняющий проход. Лог: {paths.rel(WATCH.log_file)}")
    if not load()["ready"]:
        print("Признаки прежних снимков считаются в фоне, один раз: несколько минут.")
        start()
    return 0


def cmd_uninstall() -> int:
    WATCH.uninstall()
    print("Слежение снято.")
    return 0


def cmd_wait(*files) -> int:
    asked = [paths.rel(Path(f).resolve()) for f in files]
    with WATCH.alone() as alone:
        st = load() if alone else None
        if not st:
            print("Сейчас идёт сверка — повторить через пару минут." if not alone else "Сначала rodo photo-watch install.")
            return 1
        if not asked or len(asked) % 2 or (lost := [f for f in asked if f not in st["index"]]):
            print("Нужны пары снимков." if len(asked) % 2 or not asked else "Не среди сверенных семейных фото: " + ", ".join(lost))
            return 2
        st["ask"] += [asked[i:i + 2] for i in range(0, len(asked), 2)]
        WATCH.save(st)
    print(f"В очереди пар: {len(asked) // 2}. Листы сравнения готовятся в фоне; что вышло — rodo photo-watch status.")
    start()
    return 0


def cmd_looked(*words) -> int:
    """Лист сомнительных пар посмотрели: записать, что увидели, — второй раз его не смотрят."""
    with WATCH.alone() as alone:
        st = load() if alone else None
        if not st:
            print("Сейчас идёт сверка — повторить через пару минут." if not alone else "Сначала rodo photo-watch install.")
            return 1
        rows = [r for r in st["pending"] if r["answer"] == "look" and not r.get("looked")]
        for r in rows:
            r["looked"] = " ".join(words) or "посмотрели"
        WATCH.save(st)
    print(f"Отмечено пар: {len(rows)}. Решение — всё ещё за человеком: rodo photo-same decide.")
    return 0


def last_batch(st: dict) -> dict:
    """Последняя пачка для других программ: same — {новый: прежний}, людей, год и событие берут у прежнего."""
    rows = st["batch"]["rows"] if st["batch"] else []
    same = {r["file"]: r["old"] for r in rows if r.get("old") and r["answer"] != "look"}
    return {"new": [r["file"] for r in rows if r["answer"] == "fresh"], "same": same,
            "look": {r["file"]: r["old"] for r in rows if r["answer"] == "look"}}


def cmd_status(*how) -> int:
    st = load()
    if how == ("--json",):
        print(json.dumps(last_batch(st) if st else {}, ensure_ascii=False, indent=1))
        return 0
    if not st:
        print("Слежение за фото не включали: rodo photo-watch install")
        return 0
    print(f"Слежение: {'стоит' if WATCH.on() else 'не стоит (rodo photo-watch install)'}")
    if st["error"]:
        print(f"Прошлая сверка не вышла: {st['error']}")
    if st["batch"]:
        print(f"Последняя пачка, {st['batch']['at']}: {batch_line(st['batch']['rows'])}")
        for r in st["batch"]["rows"]:
            if r.get("old") and r["answer"] != "look":
                print(f"  повтор: {r['file']}\n    прежний — людей, год и событие взять у него: {r['old']}")
            elif r["answer"] == "broken":
                print(f"  {ANSWERS['broken']}: {r['file']} — {r['why']}")
        if e := st["batch"].get("groups_error"):
            print(f"  события не подобрались: {e}")
    if new := unseen(st):
        print(f"Ещё не сверены: {len(new)}")
    if st["ask"]:
        print(f"В очереди на сравнение пар: {len(st['ask'])}")
    rows = waiting(st)
    print(f"Ждут решения: {len(rows)}")
    for r in rows:
        best = next((f for f, row in st["index"].items() if row[2] == r.get("best")), "")
        print(f"\n— {ANSWERS[r['answer']]}: {r['why']}")
        if r["one"]:
            print("    решено: один кадр; осталось выбрать, какой снимок брать")
        if r.get("number"):
            print(f"    на листе — пара {r['number']}{'; уже смотрели: ' + r['looked'] if r.get('looked') else ''}")
        for f in r["files"]:
            print(f"    {f}{'   ← лучше' if f == best else ''}")
        for name, f in (("черновик", r.get("draft")), ("лист", r.get("sheet"))):
            if f:
                print(f"    {name}: {f}")
    if rows:
        print("\nРешили — rodo photo-same decide <снимок> <снимок> --best <снимок> | --different | --merged <файл>")
    if groups := open_groups(st):
        print(f"\nПредлагается поставить рядом: {len(groups)} (навык photo-groups; в файл групп не записано)")
        for g in groups:
            print(f"\n— {g['level']}, {g['when'] or 'год неизвестен'}: {g['title']}{'' if g['decision'] != '?' else ' — под вопросом'}")
            print("\n".join([*(f"    {x}" for x in g["photos"]), *(f"    почему: {w}" for w in g["why"][:2])]))
    if bare := undated(st):
        print(f"\nНовые без года: {len(bare)} (навык photos; оценить — rodo photo-dates suggest --look, поставить самому — rodo photo-dates decide)")
        print("\n".join(f"    {f}" for f in bare[:SHOWN]) + (f"\n    … и ещё {len(bare) - SHOWN}: rodo photo-dates list" if len(bare) > SHOWN else ""))
    return 0


def start() -> None:
    """Проход в фоне: кто позвал — не ждёт."""
    WATCH.log_file.parent.mkdir(parents=True, exist_ok=True)
    with WATCH.log_file.open("a") as f:
        subprocess.Popen([str(paths.PY), str(Path(__file__).resolve()), "run"], cwd=paths.ROOT, stdin=subprocess.DEVNULL,
                         stdout=f, stderr=f, start_new_session=True)


def note() -> str | None:
    """Строка в сводку при старте разговора (sync.py status); остались несверенные — запускает проход в фоне."""
    if not (st := load()):
        return None
    out = []
    if new := unseen(st):
        start()
        out.append(f"фото: ещё не сверены {len(new)} — сверяются в фоне")
    if rows := waiting(st):
        out.append(f"фото ждут решения — {say(rows)} (навык photo-same; rodo photo-watch status)")
    if groups := open_groups(st):
        out.append(f"фото — поставить рядом: предложений {len(groups)} (навык photo-groups; rodo photo-watch status)")
    if bare := undated(st):
        out.append(f"новые фото без года: {len(bare)} (rodo photo-dates list)")
    if st["error"]:
        out.append(f"сверка фото не вышла: {st['error']}")
    return "; ".join(out) or None


if __name__ == "__main__":
    cmd, *rest = sys.argv[1:] or [""]
    fn = {"run": cmd_run, "install": cmd_install, "uninstall": cmd_uninstall, "status": cmd_status, "wait": cmd_wait,
          "looked": cmd_looked}.get(cmd)
    if not fn or rest and cmd not in ("wait", "looked") and rest != ["--json"]:
        print(__doc__)
        sys.exit(2)
    sys.exit(fn(*rest))
