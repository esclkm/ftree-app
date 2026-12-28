#!/usr/bin/env python3
"""Рассказ о фотографиях, забранный с телефона, → текст по каждому снимку. Всё на этом Mac, в чужие сервисы — ничего.

Что на входе. Программа связи с приложением ScanStory складывает в одну папку снимки, catalog.json (названия, годы,
заметки, где какой файл) и рассказ каждой папки телефона: talk.aac — звук, talk.json — отметки «в эту секунду говорили
об этом снимке».

Что делает.
  1. Звук — сразу в папку проверки на личное (1_sources/family/audio/.на_проверке/): в git, облако и на сайт оттуда
     ничего не идёт. Распознаёт asr_pipeline.py, как любую семейную запись (audio_watch.py). Распознанное второй раз не
     распознаёт; рассказ на телефоне продолжили — берёт только новый хвост, время остаётся сквозным.
  2. Текст режет по отметкам. Отметка — опора, а не точная граница: ищем паузу рядом. Паузы нет или снимок сняли под
     разговор — фразы около границы попадают к обоим снимкам с пометкой «сомнительно». Не угадываем.
  3. Пишет один файл — рассказ_по_снимкам.json, рядом с черновиком записи: снимок, путь, прежние название, год и
     заметка, куски рассказа со временем; отдельно — речь ни о каком снимке. Дальше — навык photo-story.

Команды:
  photo_story.py [<папка архива>] [--folder "<папка на телефоне>"]   распознать новое и разложить по снимкам
  photo_story.py [<папка архива>] --list                             что есть и что уже распознано; ничего не меняет
Папка архива по умолчанию — FTREE_PHOTO_ARCHIVE или [photo_story] archive в ftree.toml, иначе ~/PrivateProjects/photo-archive.
Поправили отметки на телефоне и забрали снова — та же команда: звук тот же, разложится заново за секунду.
Состояние — tools/.cache/photo_story.json (только на этом Mac).
"""
import argparse
import datetime
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_watch  # noqa: E402
import media  # noqa: E402
import paths  # noqa: E402

ARCHIVE = paths.setting_path("FTREE_PHOTO_ARCHIVE", "~/PrivateProjects/photo-archive", toml="photo_story.archive")
STATE = paths.CACHE / "photo_story.json"
OUT = "рассказ_по_снимкам.json"
LANGUAGE = "ru"    # на каком языке рассказывают; других проходов нет. Менять — здесь, и научить asr_pipeline.py all

# Правила приложения (talkPlaces.ts): те же числа, чтобы куски здесь и на телефоне совпадали
TOGETHER = 5.0     # снимки, снятые так близко, — одна страница альбома
SHORTEST = 1.0     # показали и сразу перелистнули — не кусок
# Наши правила границ
PAUSE = 0.8        # короче — вдох, длиннее — человек мог сменить тему
NEAR = 12.0        # дальше от отметки сомневаться не в чем: столько она может опоздать или поспешить
NEAR_SHOT = 20.0   # снимают и под конец рассказа об этом же снимке — смотрим дальше назад
MIN_SOUND = 1.0    # короче — записи по сути нет


class Stop(Exception):
    """Дальше нельзя; текст — для человека."""


def clock(sec: float) -> str:
    s = int(sec)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


# ---------- звук: ADTS — кадры подряд, у каждого свой заголовок; продолжение дописывается в конец ----------

RATES = (96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350)


def adts(data: bytes) -> tuple[float, int]:
    """Длина в секундах и сколько байт занимают целые кадры. Считаем кадры: ffmpeg длину такого файла только прикидывает."""
    at, seconds = 0, 0.0
    while at + 7 <= len(data):
        if data[at] != 0xFF or data[at + 1] & 0xF6 != 0xF0 or (rate := data[at + 2] >> 2 & 15) >= len(RATES):
            raise Stop("talk.aac повреждён или это не AAC (ADTS)")
        size = (data[at + 3] & 3) << 11 | data[at + 4] << 3 | data[at + 5] >> 5
        if size < 7 or at + size > len(data):   # последний кадр не дописан — его и телефон отбрасывает
            break
        seconds += 1024 / RATES[rate]
        at += size
    return seconds, at


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------- что забрано с телефона ----------

def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Stop(f"нет файла {path}") from None
    except ValueError:
        raise Stop(f"не читается {path}") from None


def inside(archive: Path, relative: str | None) -> Path | None:
    """Путь из каталога — данные с телефона: наружу из архива не ведёт."""
    if not relative:
        return None
    p = (archive / relative).resolve()
    return p if p.is_relative_to(archive.resolve()) and p.is_file() else None


def talks(archive: Path, only: str = "") -> list[dict]:
    """Папки телефона, у которых есть рассказ."""
    catalog = read_json(archive / "catalog.json")
    names = {str(f["id"]): f["name"] for f in catalog["folders"]}
    files: dict[str, dict] = {}
    for s in catalog.get("stories", []):
        files.setdefault(str(s["folder"]), {})[s["name"]] = inside(archive, s.get("path"))
    out = []
    for folder, own in files.items():
        name = names.get(folder, f"папка {folder}")
        if not own.get("talk.aac") or (only and only not in (name, folder)):
            continue
        marks = read_json(own["talk.json"]) if own.get("talk.json") else {}
        out.append({"id": folder, "name": name, "sound": own["talk.aac"], "marks": marks, "catalog": catalog})
    if only and not out:
        raise Stop(f"нет рассказа у папки «{only}». Есть: " + (", ".join(names.get(f, f) for f in files) or "ни у одной"))
    return out


# ---------- распознать, но не дважды ----------

def load_state() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"talks": {}}


def save_state(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STATE)


def known_parts(entry: dict, data: bytes) -> list[dict]:
    """Уже распознанные куски этого звука — подряд с начала, пока байты те же."""
    out, at = [], 0
    for p in entry.get("parts", []):
        if sha(data[at:at + p["bytes"]]) != p["sha256"]:
            break
        out.append(p)
        at += p["bytes"]
    return out


def to_review(data: bytes, title: str) -> tuple[str, str]:
    """Кусок звука — в папку проверки; возвращает имя записи и номер черновика. Перекладываем в .m4a без пересжатия: у него точная длина."""
    paths.CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=paths.CACHE) as tmp:
        raw, m4a = Path(tmp) / "talk.aac", Path(tmp) / f"{title}.m4a"
        raw.write_bytes(data)
        r = subprocess.run([media.ffmpeg(), "-nostdin", "-loglevel", "error", "-y", "-i", str(raw), "-vn", "-c:a", "copy",
                            str(m4a)], capture_output=True, text=True)
        if r.returncode:
            raise Stop(f"звук не читается: {r.stderr.strip()[-300:]}")
        return audio_watch.take(m4a, audio_watch.load_state())


def recognise(talk: dict) -> list[dict]:
    """Куски записи с их черновиками. Новый хвост распознаёт; упавшее в прошлый раз — пробует снова."""
    data = talk["sound"].read_bytes()
    st = load_state()
    parts = known_parts(st["talks"].get(talk["id"], {}), data)
    others = [p for t in st["talks"].values() for p in t["parts"]]
    with audio_watch.WATCH.alone() as alone:
        if not alone:
            raise Stop("сейчас распознаётся другая запись (rodo audio-watch status) — повторите команду, когда закончится")
        rest = data[sum(p["bytes"] for p in parts):]
        seconds, whole = adts(rest)
        rest = rest[:whole]
        if seconds >= MIN_SOUND:
            digest = sha(rest)
            same = next((p for p in others if p["sha256"] == digest), None)   # рассказ переехал в другую папку телефона
            title = re.sub(r"[^\w .,()-]+", " ", talk["name"]).strip(" .") or "папка"
            record, slug = ((same["record"], same["slug"]) if same
                            else to_review(rest, f"Рассказ {title[:60]} {datetime.date.today()}"))
            parts.append({"sha256": digest, "bytes": whole, "seconds": round(seconds, 3), "record": record, "slug": slug})
            st["talks"][talk["id"]] = {"folder": talk["name"], "parts": parts}
            save_state(st)   # до распознавания: оборвётся — повтор возьмёт эту же запись
        for p in parts:
            if audio_watch.load_state()["files"].get(p["record"], {}).get("status") in ("asr", "failed"):
                audio_watch.recognise(p["record"], p["slug"], LANGUAGE)
    return parts


# ---------- текст: фразы со временем ----------

def silences(wav: Path) -> list[tuple[float, float]]:
    """Паузы не короче PAUSE. По звуку, а не по словам: Whisper растягивает слово на тишину вокруг него."""
    with wave.open(str(wav)) as w:
        rate = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype("f4") / 32768
    step = rate // 20                                             # 50 мс
    x = x[:len(x) // step * step].reshape(-1, step)
    if not len(x):
        return []
    db = 20 * np.log10(np.sqrt((x ** 2).mean(axis=1)) + 1e-5)
    # тише речи и рядом с фоном комнаты; тише −55 дБ — не речь, даже если вся запись такая
    quiet = db < max(min(np.percentile(db, 5) + 10, np.percentile(db, 90) - 15), -55)
    edges = np.flatnonzero(np.diff(np.concatenate(([0], quiet.astype("i1"), [0]))))
    return [(a / 20, b / 20) for a, b in edges.reshape(-1, 2).tolist() if (b - a) / 20 >= PAUSE]


def phrases(draft: Path) -> list[dict]:
    """Черновик → фразы. Основа — Whisper; что он пропустил — из спасательного прохода или GigaAM v3, с пометкой."""
    def load(name):
        return json.loads((draft / name).read_text(encoding="utf-8")) if (draft / name).exists() else []

    segments = (load("whisper.json") or {"segments": []})["segments"]
    words = [w for s in segments for w in s.get("words", []) if w["word"].strip()]
    wav = draft / "audio.wav"
    quiet = silences(wav) if wav.exists() else []

    def silent(a, b):
        return sum(max(0.0, min(q1, b) - max(q0, a)) for q0, q1 in quiet)

    def pause(a, b):
        left, right = (a["start"] + a["end"]) / 2, (b["start"] + b["end"]) / 2
        return b["start"] - a["end"] >= PAUSE or any(left < (q0 + q1) / 2 < right for q0, q1 in quiet)

    out: list[dict] = []
    for i, w in enumerate(words):
        new = not i or pause(words[i - 1], w)
        if new or re.search(r"[.!?…]$", words[i - 1]["word"].strip()):
            out.append({"start": w["start"], "end": w["end"], "text": "", "after_pause": new})
        out[-1]["text"] += w["word"]
        out[-1]["end"] = w["end"]
    rescue, giga = load("rescue.json"), load("gigaam3.json")
    ends = [0.0, *(s["end"] for s in segments)]
    last = max([*ends, *(c["end"] for c in giga + rescue)])
    if wav.exists():   # спасательное окно бывает длиннее самой записи
        with wave.open(str(wav)) as w:
            last = min(last, w.getnframes() / w.getframerate())
    starts = [*(s["start"] for s in segments), last]
    for a, b in zip(ends, starts):
        if b - a <= 3 or b - a - silent(a, b) < 1.5:   # короткая заминка или там и правда тихо
            continue
        found = [s for s in rescue if min(s["end"], b) - max(s["start"], a) >= (s["end"] - s["start"]) / 2]
        for s in found:
            out.append({"start": max(s["start"], a), "end": min(s["end"], b), "text": s["text"], "after_pause": True,
                        "heard": "основной проход пропустил, слышит повторный"})
        near = " / ".join(c["text"].strip() for c in giga if min(c["end"], b) - max(c["start"], a) >= 2 and c["text"].strip())
        if near and not found:
            out.append({"start": a, "end": b, "text": near, "after_pause": True,
                        "heard": "слышит только вторая модель; кусок крупный, может захватить соседние фразы"})
    for p in out:
        p["text"] = p["text"].strip()
        if silent(p["start"], p["end"]) > 0.8 * (p["end"] - p["start"]):
            p["heard"] = "на записи в это время тихо: похоже, модель фразу выдумала"
    return sorted(out, key=lambda p: p["start"])


# ---------- отметки → куски → чьи фразы ----------

def places(marks: list[dict], recordings: list[dict], total: float) -> list[dict]:
    """Какой кусок записи о каких снимках. Как talkPlaces в приложении; photos пуст — речь до первого снимка."""
    begins = sorted({r["start"] / 1000 for r in recordings if not r.get("resumed")} | {0.0})
    out = []
    for i, begin in enumerate(begins):
        end = begins[i + 1] if i + 1 < len(begins) else total
        if end <= begin:
            continue
        own = sorted((m for m in marks if m["photos"] and begin <= m["time_ms"] / 1000 < end
                      or i + 1 == len(begins) and m["photos"] and m["time_ms"] / 1000 >= end), key=lambda m: m["time_ms"])
        here = [{"start": begin, "photos": [], "cause": None, "checked": False}]
        for m in own:
            at, last = min(m["time_ms"] / 1000, end), here[-1]
            checked = bool(m.get("checked"))
            together = (last["cause"] == m["cause"] == "shot" and at - last["start"] < TOGETHER
                        and (at == last["start"] or not (checked or last["checked"])))
            if last["photos"] and (together or set(last["photos"]) == set(m["photos"])):
                last["photos"] = list(dict.fromkeys([*last["photos"], *m["photos"]]))
                continue
            if at - last["start"] < SHORTEST:
                here.pop()
            here.append({"start": at, "photos": list(m["photos"]), "cause": m["cause"], "checked": checked})
        for j, p in enumerate(here):
            p["end"] = here[j + 1]["start"] if j + 1 < len(here) else end
            p["first"] = j == 0
        out += here
    return out


def share(place_list: list[dict], said: list[dict]) -> None:
    """Раздать фразы кускам: place["said"] = [(фраза, почему сомнительно или None)]."""
    for p in place_list:
        p["said"] = []
    owner = []
    for ph in said:   # чья фраза по отметкам: где её большая часть
        owner.append(max(range(len(place_list)), default=None, key=lambda i: (
            min(ph["end"], place_list[i]["end"]) - max(ph["start"], place_list[i]["start"]))))
    for ph, i in zip(said, owner):
        place_list[i]["said"].append((ph, None))
    for i in range(1, len(place_list)):
        a, b = place_list[i - 1], place_list[i]
        if b["first"] or b["checked"]:   # новая запись — не продолжение; проверенное человеком — точно
            continue
        near = [ph for ph in said if ph["end"] > a["start"] and ph["start"] < b["end"]]
        for ph, why in around(b["start"], b["cause"], near):
            for place in (a, b):
                place["said"] = [(q, w) for q, w in place["said"] if q is not ph] + [(ph, why)]
    for p in place_list:
        p["said"].sort(key=lambda x: x[0]["start"])


def around(mark: float, cause: str, said: list[dict]) -> list[tuple[dict, str]]:
    """Фразы у отметки, о которых нельзя сказать, к какому из двух снимков они."""
    cross = [n for n, ph in enumerate(said) if ph["start"] < mark < ph["end"]]
    after = next((n for n, ph in enumerate(said) if ph["start"] >= mark), len(said))
    out = {n: "фраза идёт через отметку" for n in cross}
    joined = bool(cross) or 0 < after < len(said) and not said[after]["after_pause"]
    if joined:   # говорили без остановки: отметка могла и опоздать, и поспешить — сомнительно до ближайших пауз
        n = after
        while n < len(said) and not said[n]["after_pause"] and said[n]["start"] - mark < NEAR:
            out.setdefault(n, "сказано без паузы после отметки")
            n += 1
    if joined or cause == "shot":
        far = NEAR_SHOT if cause == "shot" else NEAR
        n = (cross[0] if cross else after) - 1
        broken = bool(cross) and said[cross[0]]["after_pause"]
        while n >= 0 and not broken and mark - said[n]["end"] < far:
            out.setdefault(n, "сказано прямо перед съёмкой" if cause == "shot" else "сказано без паузы перед отметкой")
            broken = said[n]["after_pause"]
            n -= 1
    return [(said[n], why) for n, why in out.items()]


def pieces(place: dict) -> list[dict]:
    """Соседние фразы с одинаковой пометкой — один кусок: время, текст, сомнение."""
    out = []
    for ph, why in place["said"]:
        if out and out[-1].get("doubt") == why and out[-1].get("heard") == ph.get("heard"):
            out[-1]["end"] = ph["end"]
            out[-1]["text"] += " " + ph["text"]
        else:
            out.append({"start": ph["start"], "end": ph["end"], "text": ph["text"], "doubt": why, "heard": ph.get("heard")})
    return [{"time": f"{clock(p['start'])}-{clock(p['end'])}", "start": round(p["start"], 2), "end": round(p["end"], 2),
             "text": p["text"], **{k: p[k] for k in ("doubt", "heard") if p[k]}} for p in out]


# ---------- один файл ----------

def photo_cards(talk: dict, archive: Path, spoken: list[str]) -> list[dict]:
    """Снимки папки по порядку, потом те, о ком говорили, но лежат в другой папке или в каталоге их нет."""
    cards = {}
    for doc in talk["catalog"]["documents"]:
        for page in doc["pages"]:
            if talk["id"] in map(str, doc["folders"]) or page["id"] in spoken:
                path = inside(archive, (page.get("image") or {}).get("path"))
                cards[page["id"]] = {"photo": page["id"], "path": str(path) if path else None, "batch": doc["name"],
                                     "title": page["title"], "year": page["year"], "note": page["note"]}
    for one in spoken:
        cards.setdefault(one, {"photo": one, "path": None, "missing": "в забранном каталоге этого снимка нет"})
    return list(cards.values())


def lay_out(talk: dict, archive: Path, part: dict, begin: float) -> dict:
    """Рассказ по снимкам для одного куска записи; время — от начала всего разговора папки, как на телефоне."""
    draft = paths.audio_draft(part["slug"])
    said = [ph | {"start": ph["start"] + begin, "end": ph["end"] + begin} for ph in phrases(draft)]
    end = begin + part["seconds"]
    marks, recordings = talk["marks"].get("marks", []), talk["marks"].get("recordings", [])
    whole = places(marks, recordings, max(adts(talk["sound"].read_bytes())[0], end))
    here = [p for p in whole if p["end"] > begin and p["start"] < end]
    share(here, said)
    by_photo: dict[str, list[dict]] = {}
    without = []
    for p in here:
        found = pieces(p)
        if not p["photos"]:
            without += found
        for photo in p["photos"]:
            others = [x for x in p["photos"] if x != photo]   # сняты вместе — одна страница альбома, рассказ общий
            by_photo.setdefault(photo, []).extend(q | ({"together_with": others} if others else {}) for q in found)
    photos = photo_cards(talk, archive, list(by_photo))
    for card in photos:
        card["story"] = sorted(by_photo.get(card["photo"], []), key=lambda q: q["start"])
    return {"folder": talk["name"], "folder_id": talk["id"], "record": part["record"], "slug": part["slug"],
            "draft": str(draft / "draft.txt"), "time": f"{clock(begin)}-{clock(end)}", "begin": round(begin, 3),
            "review": "на личное не проверено: не коммитить, не отправлять, не пересказывать",
            "photos": photos, "without_photo": without}


def report(data: dict, path: Path) -> None:
    told = [p for p in data["photos"] if p["story"]]
    doubt = sum(any("doubt" in q or "heard" in q for q in p["story"]) for p in told)
    print(f"«{data['folder']}» {data['time']}: снимков с рассказом — {len(told)} из {len(data['photos'])}, "
          f"с сомнительными кусками — {doubt}; кусков ни о каком снимке — {len(data['without_photo'])}\n  {path}")


def run(archive: Path, only: str) -> int:
    found = talks(archive, only)
    if not found:
        print("Рассказов в забранном нет.")
    code = 0
    for talk in found:
        parts, begin = recognise(talk), 0.0
        if not parts:
            print(f"«{talk['name']}»: рассказ пуст — распознавать нечего")
        for part in parts:
            status = audio_watch.load_state()["files"].get(part["record"], {}).get("status")
            draft = paths.audio_draft(part["slug"])
            if status == "check" and draft.parent == paths.AUDIO_REVIEW:
                data, path = lay_out(talk, archive, part, begin), draft / OUT
                path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
                report(data, path)
            elif status == "failed":
                print(f"✋ «{talk['name']}»: {part['slug']} не распозналось — лог {paths.rel(audio_watch.LOG)}; "
                      "запись цела, повторить — той же командой")
                code = 1
            else:
                print(f"«{talk['name']}» {clock(begin)}-{clock(begin + part['seconds'])}: запись {part['slug']} уже прошла "
                      "проверку на личное (или она начата) — заново не распознаю")
            begin += part["seconds"]
    return code


def show(archive: Path, only: str) -> int:
    for talk in talks(archive, only):
        data = talk["sound"].read_bytes()
        done = known_parts(load_state()["talks"].get(talk["id"], {}), data)
        rest = adts(data[sum(p["bytes"] for p in done):])[0]
        print(f"«{talk['name']}»: {clock(adts(data)[0])}, отметок {len(talk['marks'].get('marks', []))}; распознано "
              f"кусков {len(done)} ({', '.join(p['slug'] for p in done) or '—'}), нового {clock(rest)}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("archive", nargs="?", type=Path, default=ARCHIVE)
    ap.add_argument("--folder", default="", help="только эта папка телефона (название или номер)")
    ap.add_argument("--list", action="store_true", help="что есть и что уже распознано")
    a = ap.parse_args(argv)
    try:
        return (show if a.list else run)(a.archive.expanduser(), a.folder)
    except Stop as e:
        print(f"✋ {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
