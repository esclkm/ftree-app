#!/usr/bin/env python3
"""Слежение за папкой с аудио: скопировал запись — она распознана и ждёт проверки на личное. Дальше — только с человеком.

Что делает. macOS (launchd, WatchPaths) запускает этот скрипт, как только в 1_sources/family/audio что-то поменялось.
Для каждой новой записи (.m4a, .wav, .mp3 …):
  1. ждёт, пока копирование закончится (размер перестал расти);
  2. переносит её в скрытую папку 1_sources/family/audio/.на_проверке/ — оттуда её не берут ни опись, ни облако, ни git
     (в папке лежит свой .gitignore «всё мимо git»);
  3. распознаёт по ОРИГИНАЛУ — asr_pipeline.py all … --ctc (на сжатой копии тихий голос в телефоне модели слышат
     хуже, а дважды одно не распознаём); номер — следующий audioNN, черновик — рядом, .на_проверке/_raw_audioNN/;
  4. показывает уведомление и останавливается: статус «ждёт проверки» (check).
Зачем остановка: в разговоре с роднёй бывает личное, а из истории GitHub стереть его почти нельзя. Поэтому сначала
проверка (навык audio-interview), потом архив. Сжимает, вырезает лишнее и стирает оригинал только audio_cut.py — после
«да» владельца дерева. Не распозналось — запись остаётся на проверке, причина — в логе и в сводке при старте сессии.

Второй язык: имя файла подходит под file_words набора [asr.preset.<имя>] в ftree.toml — этот набор (второй язык и
имена собеседника); иначе обычный проход с --ctc.

Команды:
  audio_watch.py install    — поставить слежение (launchd); всё, что уже лежит в папке, — отмечено как разобранное
  audio_watch.py uninstall  — снять слежение
  audio_watch.py status     — что видит, что распознано, что ждёт
  audio_watch.py run        — один проход (так зовёт launchd; можно руками)
  audio_watch.py compress-old — записи, которые уже в архиве несжатыми, — в .opus, оригинал в Корзину, ссылки в .md —
                              на .opus; записи, которых в описи нет, не трогает: им — проверка
Лог — tools/.cache/audio_watch.log, состояние — tools/.cache/audio_watch.json (только на этом Mac).
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _watch  # noqa: E402
import media  # noqa: E402
import paths  # noqa: E402

ROOT = paths.ROOT
AUDIO = paths.AUDIO
TRANSCRIPTS = paths.TRANSCRIPTS_AUDIO
EXT = {".m4a", ".wav", ".mp3", ".aac", ".ogg", ".flac", ".amr", ".caf", ".aiff"}  # .opus — уже сжатое, не трогаем
STATUS = {"asr": "распознаётся", "check": "ждёт проверки", "ready": "проверено", "failed": "не распозналось"}
WATCH = _watch.Watch("audio-watch")
LOG = WATCH.log_file
log, save_state, notify = WATCH.log, WATCH.save, _watch.notify


def load_state():
    return WATCH.load({"files": {}})


def preset_for(name):
    """Набор распознавания по имени файла: первый [asr.preset.<имя>], чьё file_words подходит (без учёта регистра)."""
    for key, pr in dict(paths.tree_conf("asr.preset", {})).items():
        if pr.get("file_words") and re.search(pr["file_words"], name, re.I):
            return key
    return None


def recordings(folder=AUDIO):
    return sorted(p for p in (folder.iterdir() if folder.is_dir() else ()) if p.suffix.lower() in EXT and not p.name.startswith("."))


def next_slug(st):
    drafts = [d for folder in (TRANSCRIPTS, paths.AUDIO_REVIEW) if folder.is_dir() for d in folder.iterdir()]
    nums = [int(m[1]) for d in drafts
            if (m := re.match(r"(?:_raw_audio|Audio)(\d+)", d.name))]
    nums += [int(f["slug"][5:]) for f in st["files"].values() if f.get("slug", "").startswith("audio")]
    return f"audio{max(nums, default=0) + 1:02d}"


def duration(p):
    out = subprocess.run([media.ffmpeg(), "-nostdin", "-i", str(p)], capture_output=True, text=True).stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", out)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0


def compress(src):
    """Opus рядом с оригиналом; длительность сверить — иначе оригинал не трогаем."""
    out = src.with_suffix(".opus")
    n = 2
    while out.exists():
        out = src.with_name(f"{src.stem}_{n}.opus")
        n += 1
    tmp = out.with_suffix(".part.opus")
    subprocess.run([media.ffmpeg(), "-nostdin", "-loglevel", "error", "-y", "-i", str(src), "-vn", *media.OPUS, str(tmp)],
                   check=True)
    a, b = duration(src), duration(tmp)
    if not b or abs(a - b) > 2:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"сжатая копия длиной {b:.0f} с, оригинал {a:.0f} с")
    tmp.replace(out)
    return out


def to_trash(p):
    trash = Path(os.environ.get("MEDIA_TRASH") or Path.home() / ".Trash")
    dest = trash / p.name
    n = 2
    while dest.exists():
        dest = trash / f"{p.stem} {n}{p.suffix}"
        n += 1
    try:
        shutil.move(str(p), dest)
    except PermissionError:  # фоновой задаче macOS может не дать Корзину напрямую — тогда через Finder
        subprocess.run(["osascript", "-e", f'tell application "Finder" to delete (POSIX file {json.dumps(str(p))})'],
                       check=True, capture_output=True)
        return trash / p.name
    return dest


def mark(name, **fields):
    """Дописать состояние записи. Файл каждый раз перечитываем: распознавание идёт час, а audio_cut.py за это время
    мог закончить другую запись."""
    st = load_state()
    st["files"][name] = st["files"].get(name, {}) | fields
    save_state(st)


def forget(name):
    """Запись стёрли целиком — и в состоянии о ней ни строки."""
    st = load_state()
    st["files"].pop(name, None)
    save_state(st)


def open_review():
    """Папка проверки; .gitignore внутри закрывает её от git в любом дереве, что бы ни стояло в общем .gitignore."""
    paths.AUDIO_REVIEW.mkdir(parents=True, exist_ok=True)
    guard = paths.AUDIO_REVIEW / ".gitignore"
    if not guard.exists():
        guard.write_text("*\n", encoding="utf-8")


def free_name(name, st):
    """Имя для записи на проверке; телефон мог дать новой записи имя прежней — тогда «имя_2»."""
    p, n, new = Path(name), 2, name
    while new in st["files"] or (paths.AUDIO_REVIEW / new).exists():
        new, n = f"{p.stem}_{n}{p.suffix}", n + 1
    return new


def new_recordings(st):
    """Записи, которые слежение ещё не забрало. Имя с пометкой review — та запись уже ушла на проверку, эта — другая."""
    return [p for p in recordings() if p.name not in st["files"] or st["files"][p.name].get("review")]


def take(p, st):
    """Перенести запись в папку проверки; возвращает имя там и номер. Зовёт и photo_story.py."""
    slug = next_slug(st)
    open_review()
    name = free_name(p.name, st)
    record = paths.AUDIO_REVIEW / name
    (paths.AUDIO_REVIEW / f"_raw_{slug}").mkdir()   # есть папка здесь — распознавание пишет черновик сюда
    p.rename(record)
    mark(name, status="asr", slug=slug, review=True, at=datetime.datetime.now().isoformat(timespec="seconds"))
    log(f"{name}: на проверке, распознаю как {slug}")
    notify(f"Новая запись «{name}» — распознаю ({slug}); это может занять час")
    return name, slug


def recognise(name, slug, lang=None):
    """Все проходы по записи из папки проверки; чем кончилось — в состоянии: check или failed. Задан lang — только этот
    язык: набор собеседника со вторым языком по имени файла не включается."""
    record = paths.AUDIO_REVIEW / name
    preset = None if lang else preset_for(name)
    how = ["--preset", preset] if preset else ["--ctc", *(["--lang", lang] if lang else [])]
    cmd = ["nice", "-n", "10", str(paths.PY), str(paths.SCRIPTS / "asr_pipeline.py"), "all", str(record),
           "--slug", slug, *how]
    with LOG.open("a", encoding="utf-8") as f:
        code = subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT).returncode
    if code:
        mark(name, status="failed")
        log(f"{name}: распознавание упало (код {code}) — запись цела, в папке проверки")
        notify(f"«{name}» не распозналось — см. tools/.cache/audio_watch.log")
        return
    mark(name, status="check")
    log(f"{name}: распознано ({slug}), ждёт проверки на личное")
    notify(f"«{name}» распознано ({slug}) и ждёт проверки на личное. Дальше — навык audio-interview")


def cmd_run():
    with WATCH.alone() as alone:
        if alone:   # мы одни, а запись «распознаётся» — прошлый проход оборвался (Mac выключили)
            for name, f in load_state()["files"].items():
                if f.get("status") == "asr" and f.get("review"):
                    mark(name, status="failed", note="распознавание оборвалось")
        while alone:   # не одни — уже идёт проход: он заберёт и новое (после каждой записи смотрит папку заново)
            st = load_state()
            todo = new_recordings(st)
            if not todo:
                return 0
            p = todo[0]
            if _watch.settled([p]):
                recognise(*take(p, st))
    return 0


def cmd_compress_old():
    """Записи, которые уже лежат в папке (распознаны раньше), — в .opus, оригинал в Корзину (решение Павла 01.11.2026).
    Сжатая копия у отправленной записи уже есть в кэше media.py — та самая, что в облаке: берём её, ничего не грузим
    заново; опись указывает на тот же файл в облаке. Ссылки в .md (путь и [[имя]]) — на .opus."""
    ctx = media.make_ctx(str(ROOT))
    st = load_state()
    done = 0
    for p in recordings():
        rel = p.relative_to(ROOT).as_posix()
        with media.locked(ctx):
            rows = media.load(ctx)
        row = rows.get(rel, {})
        if not row.get("pushed") or media.sha256(ctx, rel)[0] != row["sha256"]:   # второе — новая запись под старым именем
            print(f"пропуск — {p.name} не в архиве: сначала проверка на личное (audio_cut.py)")
            continue
        copy = row.get("copy") or {}
        cached = ctx.cache / "opus" / f"{row.get('sha256')}.opus"
        out = p.with_suffix(".opus")
        if out.exists():
            print(f"пропуск — уже есть {out.name}")
            continue
        if copy and cached.exists() and hashlib.sha256(cached.read_bytes()).hexdigest() == copy["sha256"]:
            shutil.copy2(cached, out)
        else:
            out = compress(p)
        a, b = duration(p), duration(out)
        if not b or abs(a - b) > 2:
            out.unlink()
            print(f"✋ {p.name}: сжатая копия {b:.0f} с, оригинал {a:.0f} с — оригинал не тронут")
            continue
        to_trash(p)
        new_rel = out.relative_to(ROOT).as_posix()
        with media.locked(ctx):
            rows = media.load(ctx)
            old = rows.pop(rel, None) or {}
            digest, size = media.sha256(ctx, new_rel)
            rows[new_rel] = media.new_row(new_rel, digest, size) | (
                {"added": old["added"]} if old.get("added") else {}) | (
                {"pushed": old["pushed"]} if old.get("pushed") and digest == copy.get("sha256") else {})
            touched = media.fix_links(ctx, rows | {rel: old}, rel, new_rel)
            media.save(ctx, rows)
        for f in media.md_files(ctx):  # имя файла в тексте: «(`Lipowa 8.m4a`, 26.09.2026)»
            t = f.read_text(encoding="utf-8")
            if f"`{p.name}`" in t:
                f.write_text(t.replace(f"`{p.name}`", f"`{out.name}`"), encoding="utf-8")
                touched.append(f.relative_to(ROOT).as_posix())
        st["files"][p.name] = st["files"].get(p.name, {}) | {"opus": new_rel}
        st["files"][out.name] = {"status": "seeded"}
        done += 1
        print(f"{p.name} → {out.name}: {a / 60:.0f} мин, {row.get('size', 0) / 1e6:.0f} → "
              f"{out.stat().st_size / 1e6:.1f} МБ; ссылки — {len(set(touched))} файлов")
    save_state(st)
    print(f"Сжато: {done}. Оригиналы — в Корзине macOS (место освободится, когда её очистить).")
    return 0


def cmd_install():
    st = load_state()
    seeded = [p.name for p in recordings() if p.name not in st["files"]]
    for name in seeded:
        st["files"][name] = {"status": "seeded"}
    save_state(st)
    if err := WATCH.install(__file__, [AUDIO]):
        print(f"launchctl не принял: {err}")
        return 1
    print(f"Слежение стоит: {AUDIO.relative_to(ROOT)} → распознать и ждать проверки на личное. "
          f"Уже лежащее отмечено разобранным: {len(seeded)}. Лог: {LOG.relative_to(ROOT)}")
    return 0


def cmd_uninstall():
    WATCH.uninstall()
    print("Слежение снято.")
    return 0


def cmd_status():
    st = load_state()
    print(f"Слежение: {'стоит' if WATCH.on() else 'не стоит (audio_watch.py install)'}; папка {AUDIO.relative_to(ROOT)}")
    for name, f in st["files"].items():
        if f.get("status") != "seeded":
            print(f"  {STATUS.get(f['status'], f['status']):15} {f.get('slug', ''):8} {name}  {f.get('note', '')}")
    if new := [p.name for p in new_recordings(st)]:
        print(f"  новые, ещё не распознаны: {', '.join(new)}")
    hand = [p.name for p in recordings(paths.AUDIO_REVIEW) if not st["files"].get(p.name, {}).get("review")]
    if hand:
        print(f"  на проверке, положены туда руками: {', '.join(hand)}")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = {"run": cmd_run, "compress-old": cmd_compress_old, "install": cmd_install, "uninstall": cmd_uninstall, "status": cmd_status}.get(cmd)
    if not fn:
        print(__doc__)
        sys.exit(2)
    sys.exit(fn())
