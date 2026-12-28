#!/usr/bin/env python3
"""Вырезать из записи личное до архива — или стереть запись целиком. Стирает насовсем, мимо Корзины.

Зачем. В разговоре с роднёй бывает то, чему в архиве не место: здоровье и ссоры живых, деньги, болтовня. Запись ждёт
в 1_sources/family/audio/.на_проверке/ (её кладёт туда audio_watch.py). Человек решает, какие отрезки ОСТАВИТЬ, —
эта команда делает из них новый звук и новый черновик, а всё прежнее стирает.

Файл решения — отрезки, которые оставить, по одному в строке, «мм:сс-мм:сс» (можно «ч:мм:сс», доли секунды «12:30.5»,
вместо конца записи — слово «конец»). После «#» — примечание. Содержание вырезанного в него не писать.
    00:00-12:30
    15:10-конец
Удобно держать его в самой папке проверки: оттуда он сотрётся вместе с записью.

Команды (без --yes — только показать, ничего не меняя):
  audio_cut.py <запись> --keep <файл решения> [--slug audioNN] [--yes]
  audio_cut.py <запись> --delete-all [--slug audioNN] [--yes]
<запись> — имя файла в папке проверки. --slug — номер черновика, если запись положили на проверку руками.

Порядок с --yes:
  1. новый .opus (без метаданных и глав) и новый черновик собираются в папке проверки, длина звука сверяется.
     Не вышло — всё прежнее цело;
  2. стираются копии вне папки: закрытое облако (только файл этой записи, мимо корзины облака), Корзина macOS, кэш
     сжатого звука, строка описи. Облако не ответило — стоп: запись и черновик остаются, команду повторить позже;
  3. новый звук — в папку аудио, новый черновик — в 2_transcripts/audio/_raw_audioNN/;
  4. стираются запись, audio.wav, audio_boost.wav, прежний черновик, файл решения. В конце — отчёт.
В черновике остаётся только то, что целиком внутри оставленных отрезков: кусок распознавания на границе (у GigaAM это
22 секунды) выбрасывается весь. Файл незнакомого вида в новый черновик не переносится — о нём скажет отчёт.
"""
import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import asr_pipeline  # noqa: E402
import audio_watch  # noqa: E402
import media  # noqa: E402
import paths  # noqa: E402

REVIEW = paths.AUDIO_REVIEW
AUDIO_EXT = audio_watch.EXT | {".opus"}
WAV = ("audio.wav", "audio_boost.wav")


class Stop(Exception):
    """Дальше нельзя; текст — для человека."""


# ---------- решение: какие отрезки оставить ----------

def seconds(text: str) -> float:
    if not re.fullmatch(r"\d+(:[0-5]\d){1,2}(\.\d+)?", text):
        raise Stop(f"непонятное время «{text}» — нужно мм:сс или ч:мм:сс")
    total = 0.0
    for part in text.split(":"):
        total = total * 60 + float(part)
    return total


def read_keep(text: str, length: float) -> list[tuple[float, float]]:
    """Отрезки по порядку, без пересечений; соседние склеены."""
    keep: list[tuple[float, float]] = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        a, dash, b = (x.strip() for x in line.replace("–", "-").partition("-"))
        if not dash:
            raise Stop(f"непонятная строка решения «{line}» — нужно мм:сс-мм:сс")
        start, end = seconds(a), length if b == "конец" else seconds(b)
        if math.floor(length) <= end <= length + 1:   # конец записи, записанный без долей секунды
            end = length
        if not start < end <= length:
            raise Stop(f"отрезок {line} не помещается в запись длиной {clock(length)}")
        if keep and start < keep[-1][1]:
            raise Stop(f"отрезок {line} пересекается с предыдущим или стоит не по порядку")
        if keep and start == keep[-1][1]:
            keep[-1] = (keep[-1][0], end)
        else:
            keep.append((start, end))
    if not keep:
        raise Stop("в файле решения нет ни одного отрезка; стереть запись целиком — --delete-all")
    return keep


def clock(t: float) -> str:
    return f"{int(t) // 60:02d}:{int(t) % 60:02d}"


def total(keep) -> float:
    return sum(b - a for a, b in keep)


def moved(keep, start: float, end: float) -> tuple[float, float] | None:
    """Время куска в новом звуке; None — кусок хоть краем задевает вырезанное."""
    before = 0.0
    for a, b in keep:
        if a <= start and end <= b:
            return round(before + start - a, 3), round(before + end - a, 3)
        before += b - a
    return None


# ---------- новый черновик ----------

def cut_pieces(items: list[dict], keep) -> list[dict]:
    """Куски распознавания {start, end, text} и реплики со словами. Есть время слов — реплику на границе собираем из
    оставшихся слов; нет — выбрасываем целиком. Переносим только известные поля: в tokens у Whisper спрятан весь текст."""
    out = []
    for it in items:
        new = {k: it[k] for k in ("id", "speaker") if k in it}
        if it.get("words"):
            words = [{k: w[k] for k in ("word", "probability", "speaker") if k in w} | {"start": at[0], "end": at[1]}
                     for w in it["words"] if (at := moved(keep, w["start"], w["end"]))]
            if not words:
                continue
            new |= {"start": words[0]["start"], "end": words[-1]["end"],
                    "text": "".join(w["word"] for w in words), "words": words}
        elif at := moved(keep, it["start"], it["end"]):
            new |= {"start": at[0], "end": at[1], "text": it["text"]}
        else:
            continue
        out.append(new)
    return out


def cut_json(data, keep):
    """Файл распознавания в новом времени; None — вид незнакомый, переносить нельзя."""
    if isinstance(data, dict) and isinstance(data.get("segments"), list):            # Whisper
        segments = cut_pieces(data["segments"], keep)
        return {"language": data.get("language"), "text": "".join(s["text"] for s in segments), "segments": segments}
    if isinstance(data, list) and all(isinstance(x, dict) and {"start", "end", "text"} <= x.keys() for x in data):
        return cut_pieces(data, keep)                                                # GigaAM, wav2vec2, rescue, turns
    window = re.compile(r"(\d+:\d\d)-(\d+:\d\d)\|(\w+)")
    if isinstance(data, dict) and data and all(window.fullmatch(k) for k in data):   # spot: «07:00-07:50|ru»
        out = {}
        for k, text in data.items():
            a, b, lang = window.fullmatch(k).groups()
            if at := moved(keep, seconds(a), seconds(b)):
                out[f"{clock(at[0])}-{clock(at[1])}|{lang}"] = text
        return out
    return None


def cut_draft(old: Path, new: Path, keep, length: float) -> list[str]:
    """Новый черновик из прежнего; возвращает файлы, которые не перенеслись. draft.txt собирается заново из вырезанных
    проходов — в прежнем под репликами стоят длинные куски GigaAM, задевающие соседнее."""
    if not all((old / n).exists() for n in ("whisper.json", "gigaam.json")):
        raise Stop(f"черновик {old.name} неполный: нет whisper.json или gigaam.json — распознайте запись заново")
    if keep[-1][1] == length:   # оставлено до конца: у последнего куска время бывает на сотую больше длины файла
        keep = [*keep[:-1], (keep[-1][0], math.inf)]
    skipped = []
    for f in sorted(p for p in old.rglob("*") if p.is_file()):
        name = f.relative_to(old).as_posix()
        if name in (*WAV, "draft.txt", ".DS_Store"):
            continue
        try:
            data = cut_json(json.loads(f.read_text(encoding="utf-8")), keep) if f.suffix == ".json" else None
        except (ValueError, KeyError, TypeError):
            data = None
        if data is None:
            skipped.append(name)
            continue
        (new / name).parent.mkdir(parents=True, exist_ok=True)
        (new / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    if {"whisper.json", "gigaam.json"} & set(skipped):
        raise Stop("whisper.json или gigaam.json не читается — распознайте запись заново")
    with contextlib.redirect_stdout(io.StringIO()):
        asr_pipeline.merge(new)
    return skipped


# ---------- новый звук ----------

def build_sound(src: Path, out: Path, keep) -> None:
    parts = [f"[0:a:0]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[p{i}]" for i, (a, b) in enumerate(keep)]
    graph = ";".join(parts) + ";" + "".join(f"[p{i}]" for i in range(len(keep))) + f"concat=n={len(keep)}:v=0:a=1[out]"
    r = subprocess.run([media.ffmpeg(), "-nostdin", "-loglevel", "error", "-y", "-i", str(src), "-filter_complex", graph,
                        "-map", "[out]", "-map_metadata", "-1", "-map_chapters", "-1", *media.OPUS, str(out)],
                       capture_output=True, text=True)
    if r.returncode or not out.exists():
        raise Stop(f"новый звук не собрался: {r.stderr.strip()[-500:]}")
    got, want = audio_watch.duration(out), total(keep)
    if abs(got - want) > 0.5:
        raise Stop(f"новый звук длиной {got:.1f} с, а должно быть {want:.1f} с")


# ---------- где ещё лежит эта запись ----------

def digest(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Copies:
    """Копии записи вне папки проверки. Ищем по содержимому (сумме), а не по имени: чужое не заденем."""

    def __init__(self, record: Path):
        self.ctx = media.make_ctx(str(paths.ROOT))
        self.sha = digest(record)
        self.cache = self.ctx.cache / "opus" / f"{self.sha}.opus"
        self.rows = {p: r for p, r in media.load(self.ctx).items() if r["sha256"] == self.sha}
        known = [*self.rows.values(), *self._old_rows()]
        self.pushed = any(r.get("pushed") for r in known)
        self.remote = {r["remote"] for r in known if r.get("remote") and r.get("store", media.CRYPT) == media.CRYPT}
        same = {self.sha}
        if self.cache.exists():
            same.add(digest(self.cache))
            self.remote.add(media.remote_name(digest(self.cache), ".opus"))
        self.elsewhere = [p for p in self.rows if (paths.ROOT / p).exists()]
        self.trash, self.trash_error = self._in_trash(same, record.stat().st_size)

    def _old_rows(self) -> list[dict]:
        """Строки этой записи из прошлых версий описи: из нынешней её могли уже убрать, а в облаке файл остался."""
        log = subprocess.run(["git", "-C", str(paths.ROOT), "log", "--all", "--format=", "-p", "-U0", "--",
                              media.MANIFEST.as_posix()], capture_output=True, text=True).stdout
        return [json.loads(ln[1:]) for ln in log.splitlines() if ln[:2] in ("+{", "-{") and f'"{self.sha}"' in ln]

    def _in_trash(self, same: set[str], size: int) -> tuple[list[Path], str]:
        trash = Path(os.environ.get("MEDIA_TRASH") or Path.home() / ".Trash")
        sizes = {size} | ({self.cache.stat().st_size} if self.cache.exists() else set())
        try:
            files = [p for p in trash.iterdir() if p.is_file() and not p.is_symlink()] if trash.is_dir() else []
            return [p for p in files if p.stat().st_size in sizes and digest(p) in same], ""
        except PermissionError:
            return [], "macOS не пускает в Корзину — очистите её сами"

    def erase_cloud(self) -> str:
        """Стереть из закрытого облака; возвращает строку отчёта. Не вышло — Stop."""
        if not self.remote:
            return "в облако не попадала"
        if not self.ctx.remote:
            if self.pushed:
                raise Stop("запись есть в облаке, а закрытое хранилище в ftree.toml не задано — стереть там нечем")
            return "в облако не попадала (закрытое хранилище не задано)"
        wanted = {(media.CRYPT, media.nfc(n)) for n in self.remote}
        found = self._listing() & wanted
        for k in found:
            media.rclone("deletefile", "--jottacloud-hard-delete", self.ctx.remote + self.ctx._names[k], check=False)
        if found and self._listing() & wanted:
            raise Stop("облако не стёрло файл этой записи")
        return f"облако: стёрто файлов — {len(found)}" if found else "в облаке её нет"

    def _listing(self) -> set:
        listing = media.remote_listing(self.ctx)
        if listing is None:
            raise Stop("облако не ответило")
        return set(listing)

    def forget(self) -> None:
        """Убрать запись из описи и кэша."""
        self.cache.unlink(missing_ok=True)
        with media.locked(self.ctx):
            rows = media.load(self.ctx)
            for p in self.rows:
                rows.pop(p, None)
                self.ctx._hashes.pop(p, None)
            media.save(self.ctx, rows)


def git_note(slug: str) -> str:
    """Черновик, который успел попасть в git, из истории не стереть — об этом сказать прямо."""
    folder = paths.rel(paths.TRANSCRIPTS_AUDIO / f"_raw_{slug}")
    n = len(subprocess.run(["git", "-C", str(paths.ROOT), "log", "--all", "--format=%h", "--", folder],
                           capture_output=True, text=True).stdout.split())
    return (f"прежний черновик есть в истории git (коммитов: {n}); если их отправляли — и на GitHub. "
            "Оттуда команда не стирает") if n else ""


# ---------- команда ----------

def find_record(name: str) -> Path:
    p = REVIEW / Path(name).name
    if p.is_file() and p.suffix.lower() in AUDIO_EXT:
        return p
    raise Stop(f"в папке проверки нет записи «{Path(name).name}». Там: "
               + (", ".join(sorted(x.name for x in REVIEW.glob("*") if x.suffix.lower() in AUDIO_EXT)) or "пусто")
               + ". Если команду уже выполняли — всё сделано")


def find_slug(record: Path, given: str) -> str:
    entry = audio_watch.load_state()["files"].get(record.name, {})
    slug = given or (entry.get("slug", "") if entry.get("review") else "")
    if not re.fullmatch(r"audio\w+", slug):
        raise Stop("номер черновика неизвестен (запись положили руками) — добавьте --slug audioNN")
    if entry.get("status") == "asr":
        raise Stop("запись ещё распознаётся (rodo audio-watch status)")
    return slug


def same_record(draft: Path, length: float) -> None:
    """Черновик точно от этой записи? Не тот номер — вырезали бы чужое."""
    wav = draft / "audio.wav"
    if wav.exists():
        got = audio_watch.duration(wav)
        if abs(got - length) > 2:
            raise Stop(f"черновик {draft.name} от другой записи: там {clock(got)}, а запись — {clock(length)}")
    elif (draft / "whisper.json").exists():
        ends = [s["end"] for s in json.loads((draft / "whisper.json").read_text(encoding="utf-8"))["segments"]]
        if ends and max(ends) > length + 5:
            raise Stop(f"черновик {draft.name} от другой записи: он длиннее неё")


def free_opus(record: Path) -> Path:
    out, n = paths.AUDIO / f"{record.stem}.opus", 2
    while out.exists():
        out, n = paths.AUDIO / f"{record.stem}_{n}.opus", n + 1
    return out


def erase(p: Path, done: list, left: list) -> None:
    if not p.exists():
        return
    try:
        shutil.rmtree(p) if p.is_dir() else p.unlink()
        done.append(paths.rel(p))
    except OSError as e:
        left.append(f"{paths.rel(p)}: {e.strerror}")


def show(record: Path, length: float, keep, draft: Path, copies: Copies) -> None:
    print(f"{record.name}: {clock(length)}, черновик {draft.name}{'' if draft.is_dir() else ' (его нет)'}")
    if keep:
        for a, b in keep:
            print(f"  оставить {clock(a)}-{clock(b)}")
        print(f"  останется {total(keep) / 60:.1f} мин, вырезать {(length - total(keep)) / 60:.1f} мин")
    else:
        print("  стереть запись целиком")
    print("Сотрётся насовсем: запись, audio.wav, audio_boost.wav, прежний черновик"
          + (", сжатая копия в кэше" if copies.cache.exists() else "")
          + "".join(f", в Корзине «{p.name}»" for p in copies.trash)
          + (", копия в закрытом облаке, если она там есть" if copies.remote else ""))


def run(record: Path, slug: str, keep_file: Path | None, yes: bool) -> int:
    length = audio_watch.duration(record)
    if not length:
        raise Stop("не вышло узнать длину записи — файл не читается")
    keep = read_keep(keep_file.read_text(encoding="utf-8"), length) if keep_file else None
    old = REVIEW / f"_старое_{slug}"      # прежний черновик, пока его не стёрли
    target = paths.TRANSCRIPTS_AUDIO / f"_raw_{slug}"
    entry = audio_watch.load_state()["files"].get(record.name, {})
    if entry.get("status") == "ready" and entry.get("source") == digest(record):   # по сумме: имя бывает и у другой
        return finish(record, old, entry["opus"], keep_file, yes)
    draft = old if old.is_dir() else paths.audio_draft(slug)   # old — прошлый запуск оборвался на полпути
    for d in {draft, target}:
        same_record(d, length)
    if keep and not draft.is_dir():
        raise Stop(f"нет черновика {draft.name} — сначала распознать запись, прочитать и решить, что оставить")
    if keep and draft == REVIEW / target.name and target.exists():
        raise Stop(f"черновиков два: в папке проверки и {paths.rel(target)} — оставьте один")
    copies = Copies(record)
    show(record, length, keep, draft, copies)
    if copies.elsewhere:
        raise Stop("эта же запись лежит ещё и здесь: " + ", ".join(copies.elsewhere) + " — сначала уберите её оттуда")
    if not yes:
        print("Показано, ничего не изменено. Выполнить — та же команда с --yes")
        return 0

    audio_watch.open_review()
    work = REVIEW / f"_новое_{slug}"      # собираем здесь: до конца сборки прежнее не тронуто
    shutil.rmtree(work, ignore_errors=True)
    skipped: list[str] = []
    try:
        if keep:
            (work / "draft").mkdir(parents=True)
            build_sound(record, work / "new.opus", keep)
            skipped = cut_draft(draft, work / "draft", keep, length)
        done, left = [copies.erase_cloud()], []
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    for p in copies.trash:
        erase(p, done, left)
    if copies.cache.exists():
        done.append("сжатая копия в кэше")
    copies.forget()

    out = None
    if keep:
        target.parent.mkdir(parents=True, exist_ok=True)   # в новом дереве папки расшифровок ещё нет
        if draft != old:
            draft.rename(old)
        elif target.exists():
            shutil.rmtree(target)
        (work / "draft").rename(target)
        out = free_opus(record)
        (work / "new.opus").rename(out)
        shutil.rmtree(work)
        audio_watch.mark(record.name, status="ready", slug=slug, review=True, opus=paths.rel(out),
                         source=copies.sha)
        audio_watch.log(f"{record.name}: вырезано {(length - total(keep)) / 60:.0f} мин")
    else:
        for p in (REVIEW / target.name, target):
            erase(p, done, left)
    erase(record, done, left)
    erase(old, done, left)
    if keep_file and keep_file.resolve().parent == REVIEW.resolve():
        erase(keep_file, done, left)
    elif keep_file:
        left.append(f"{keep_file}: файл решения лежит не в папке проверки — уберите сами")
    if copies.trash_error:
        left.append(copies.trash_error)
    if note := git_note(slug):
        left.append(note)

    whole = not any(p.exists() for p in (record, old, *(() if keep else (target, REVIEW / target.name))))
    if keep:
        print(f"Готово: {paths.rel(out)} ({clock(total(keep))}), черновик 2_transcripts/audio/_raw_{slug}. "
              "В опись и облако уйдёт со следующим коммитом")
    elif whole:
        audio_watch.forget(record.name)
        audio_watch.log(f"{record.name}: стёрто целиком, {length / 60:.0f} мин")
        print("Готово: запись стёрта целиком")
    else:
        print("✋ Стёрлось не всё — повторите команду")
    print("Стёрто: " + "; ".join(done))
    if skipped:
        print("Не перенесено в новый черновик (вид файла незнакомый), стёрто с прежним: " + ", ".join(skipped))
    for x in left:
        print(f"⚠ Не стёрто — {x}")
    print("Не проверялись: резервные копии Mac (Time Machine), телефон и пересланные копии")
    return 0 if whole else 1


def finish(record: Path, old: Path, opus: str, keep_file: Path | None, yes: bool) -> int:
    """Новый звук уже в архиве, а прежнее в прошлый раз не стёрлось (файл был занят): стереть только остаток."""
    print(f"{record.name}: новый звук уже в архиве ({opus}, его команда не трогает), осталось стереть прежнюю запись и черновик")
    if not yes:
        print("Показано, ничего не изменено. Выполнить — та же команда с --yes")
        return 0
    done, left = [], []
    for p in (record, old, *([keep_file] if keep_file and keep_file.resolve().parent == REVIEW.resolve() else [])):
        erase(p, done, left)
    print("Стёрто: " + "; ".join(done))
    for x in left:
        print(f"⚠ Не стёрто — {x}")
    return 1 if left else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("record")
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--keep", type=Path, metavar="ФАЙЛ")
    what.add_argument("--delete-all", action="store_true")
    ap.add_argument("--slug", default="")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    try:
        record = find_record(a.record)
        if a.keep and not a.keep.is_file():
            raise Stop(f"нет файла решения {a.keep}")
        return run(record, find_slug(record, a.slug), a.keep, a.yes)
    except Stop as e:
        print(f"✋ {e}. Запись и черновик не тронуты")
        return 1


if __name__ == "__main__":
    sys.exit(main())
