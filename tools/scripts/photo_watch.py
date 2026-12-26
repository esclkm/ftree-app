#!/usr/bin/env python3
"""Новые фото сверяются на повторы сами, без Claude.

Что делает. Появились снимки в 1_sources/family/messages или photos_family — программа ждёт конца копирования, сверяет их
со всеми прежними (photo_same.py find) и по каждому отвечает: новое / такое уже есть и прежнее лучше / такое уже есть и
новое лучше / можно свести / посмотреть глазами. Для повторов сразу готовит лист сравнения, а где можно свести — черновик.
Черновики лежат в кэше (photo_watch/), не в дереве и не в облаке. Нашлись повторы — уведомление и строка в сводке при старте
разговора; нет — без шума. Карточки, описи и 1_sources не меняет, ничего не удаляет: решает человек.

Когда запускается. macOS зовёт при изменении папок, которые были при установке, и ещё раз в 15 минут: вложенные папки,
появившиеся позже, macOS не видит. И при старте разговора (sync.py status), если остались несверенные. Всё в фоне, один
проход за раз, два процесса.

Команды:
  rodo photo-watch install     — включить; всё, что уже лежит, считается сверенным
  rodo photo-watch status      — что ждёт решения и чем кончилась последняя сверка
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
from collections import Counter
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
            clear.append({"file": f, "answer": "exact", "why": twin})
        st["index"][f] = [*now[f], k]
        seen.add(k)
    st["seen"] = sorted(seen)
    return fresh, clear


# ── Сверка ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def photo_same(*args) -> None:
    """photo_same.py: не вышло — исключение с последней строкой его жалобы."""
    r = subprocess.run([str(paths.PY), str(Path(__file__).with_name("photo_same.py")), *map(str, args)], cwd=paths.ROOT,
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(((r.stderr or r.stdout).strip().splitlines() or [f"код {r.returncode}"])[-1])
    photo_same.said = r.stdout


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


def compare(st: dict, new: str, olds: list[str], kind: str, why: str) -> dict:
    """Пара, которая ждёт решения: кто лучше, лист сравнения и черновик. Старых несколько — рядом кладём первый."""
    keys = [st["index"][f][2] for f in (new, *olds)]
    row = {"file": new, "keys": keys, "answer": "look", "why": why}
    try:
        photo_same("pair", *(paths.ROOT / f for f in (olds[0], new)), "--kind", kind,
                   "--out", DRAFTS / f"{keys[0][:10]}_{keys[1][:10]}.jpg")
        got = json.loads(photo_same.said.splitlines()[-1])
    except (RuntimeError, ValueError, IndexError) as e:   # одна пара не сравнилась — остальные не ждут
        return row | {"why": f"{why}; лист не собрался: {e}"}
    if got["best"] is not None:
        row["best"] = keys[1 - got["best"]]   # в паре первым шёл прежний
        row["answer"] = "merge" if got["draft"] else "new" if got["best"] else "old"
    return row | {"draft": got["draft"], "sheet": got["sheet"], "why": f"{why}; {got['why']}"}


def judge(st: dict, new: list[str]) -> list[dict]:
    """Ответ по каждому новому снимку. Две новые пересъёмки одной карточки: первая — новая, вторая — повтор."""
    res = find([f for f in FOLDERS if f.is_dir()], new)
    known, late = decided.load(), {f: i for i, f in enumerate(new)}
    broken = {paths.rel(f): e for f, e in res["broken"]}
    out = []
    for f in new:
        if f in broken:
            out.append({"file": f, "answer": "broken", "why": broken[f]})
            continue
        row = {"file": f, "answer": "fresh", "why": ""}
        for kind in ("same", "copy", "look"):
            near = [(g, r["why"]) for r in res["groups"][kind] if f in r["files"]
                    for g in r["files"] if g != f and late.get(g, -1) < late[f] and g in st["index"]]
            open_ = [(g, why) for g, why in near if decided.pair(st["index"][f][2], st["index"][g][2]) not in known]
            if open_:
                row = compare(st, f, [g for g, _ in open_], kind, open_[0][1])
                break
            if near:
                row = {"file": f, "answer": "known", "why": near[0][0]}
        out.append(row)
    return out


def judge_asked(st: dict) -> list[dict]:
    """Пары, которые человек сам поставил в очередь (wait)."""
    asked = [p for p in st["ask"] if all(f in st["index"] for f in p)]
    if not asked:
        return []
    res = find([paths.ROOT / f for f in dict.fromkeys(sum(asked, []))], [])
    out = []
    for a, b in asked:
        kind, why = next(((k, r["why"]) for k in ("same", "copy", "look") for r in res["groups"][k]
                          if a in r["files"] and b in r["files"]), ("look", "сама программа повтора здесь не видит"))
        row = compare(st, a, [b], kind, why)   # обе давно лежат: «новое» и «прежнее» здесь ни о чём
        out.append(row | {"answer": "repeat"} if row["answer"] in ("old", "new") else row)
    return out


def waiting(st: dict) -> list[dict]:
    """Что ждёт решения: пара не решена, и оба снимка ещё лежат в папках. Имена — нынешние."""
    known, where = decided.load(), {row[2]: f for f, row in st["index"].items()}
    out = []
    for r in st["pending"]:
        first, *rest = r["keys"]
        left = [k for k in rest if decided.pair(first, k) not in known and k in where]
        if first in where and left:
            out.append(r | {"files": [where[first], *(where[k] for k in left)]})
    return out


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
                st["batch"] = {"at": f"{t0:%Y-%m-%d %H:%M}", "rows": rows}
                WATCH.log(f"{batch_line(rows)}; {(datetime.datetime.now() - t0).seconds} с")
            WATCH.save(st)
            if found := say([r for r in rows if "keys" in r]):
                _watch.notify(f"Фото: {len(rows)}. {found[0].upper() + found[1:]} — ждёт решения")
            if new and not ready:
                break
    return 0


def cmd_install() -> int:
    with WATCH.alone() as alone:
        if not alone:
            print("Сейчас идёт сверка — повторить через пару минут.")
            return 1
        if not load():
            st = {"root": str(paths.ROOT), "index": {}, "seen": [], "pending": [], "ask": [], "batch": None, "error": ""}
            take(st, list(on_disk()))
            WATCH.save(st)
            print(f"Уже лежащее считается сверенным: {len(st['index'])}.")
    inside = [d for f in FOLDERS if f.is_dir() for d in (f, *(p for p in sorted(f.rglob("*")) if p.is_dir()))]
    if err := WATCH.install(__file__, inside, EVERY):
        print(f"launchctl не принял: {err}")
        return 1
    print(f"Слежение стоит: папок {len(inside)}, и раз в {EVERY // 60} минут — догоняющий проход. Лог: {paths.rel(WATCH.log_file)}")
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


def cmd_status() -> int:
    st = load()
    if not st:
        print("Слежение за фото не включали: rodo photo-watch install")
        return 0
    print(f"Слежение: {'стоит' if WATCH.on() else 'не стоит (rodo photo-watch install)'}")
    if st["error"]:
        print(f"Прошлая сверка не вышла: {st['error']}")
    if st["batch"]:
        print(f"Последняя пачка, {st['batch']['at']}: {batch_line(st['batch']['rows'])}")
        for r in st["batch"]["rows"]:
            if r["answer"] in ("broken", "exact"):
                print(f"  {ANSWERS[r['answer']]}: {r['file']} — {r['why']}")
    if new := unseen(st):
        print(f"Ещё не сверены: {len(new)}")
    if st["ask"]:
        print(f"В очереди на сравнение пар: {len(st['ask'])}")
    rows = waiting(st)
    print(f"Ждут решения: {len(rows)}")
    for r in rows:
        best = next((f for f, row in st["index"].items() if row[2] == r.get("best")), "")
        print(f"\n— {ANSWERS[r['answer']]}: {r['why']}")
        for f in r["files"]:
            print(f"    {f}{'   ← лучше' if f == best else ''}")
        for name, f in (("черновик", r.get("draft")), ("лист", r.get("sheet"))):
            if f:
                print(f"    {name}: {f}")
    if rows:
        print("\nРешили — rodo photo-same decide <снимок> <снимок> --best <снимок> | --different | --merged <файл>")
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
    if st["error"]:
        out.append(f"сверка фото не вышла: {st['error']}")
    return "; ".join(out) or None


if __name__ == "__main__":
    cmd, *rest = sys.argv[1:] or [""]
    fn = {"run": cmd_run, "install": cmd_install, "uninstall": cmd_uninstall, "status": cmd_status, "wait": cmd_wait}.get(cmd)
    if not fn or rest and cmd != "wait":
        print(__doc__)
        sys.exit(2)
    sys.exit(fn(*rest))
