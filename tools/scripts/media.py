"""Опись медиа и облако: фото, сканы, PDF, звук и видео живут вне git, их копия — в хранилище, которое задал владелец дерева.

Что это. Картинки, PDF, звук и короткие видео не хранятся в git (там им тесно и опасно: GitHub, история). Вместо них в git —
опись `media/manifest.jsonl`: по строке на файл — путь, контрольная сумма, размер, вид, куда и под каким именем ушёл
в облако. Сам файл лежит на диске, как раньше. Хранилищ два, оба — в ftree.toml дерева (destinations.py); значений по
умолчанию в коде нет: не задано — медиа никуда не уходит, `media.py push` говорит, что вписать.
  • открытое `[storage.media]` — **фото** (jpg, png, webp, heic…) под своими путями, как в проекте: эти папки можно
    дать родне посмотреть. Переименовал на диске — `media.py mv`, и в хранилище тоже;
  • закрытое `[storage.private]` — **звук и PDF** (записи разговоров, документы живых) и старое из истории git. Файл
    назван по контрольной сумме (`media/ab/ab12….pdf`): одинаковое не дублируется. `encrypted = true` — remote rclone
    вида crypt (имена и содержимое зашифрованы): в remote другого вида с этой пометкой отправка не пойдёт.
    **Видео** (mp4, mov) — тоже сюда, как есть: на нём видны и слышны живые люди.
    Звук идёт сжатой копией (Opus 24 кбит/с, моно: 100 МБ → ~10 МБ); оригинал — только на Mac.
Подробно — документ дерева проект/ХРАНЕНИЕ.md (опись медиа и облако; пароль шифрования).

Команды:
  media.py status                 — что в описи, что не отправлено, что новое или изменилось на диске, чего нет локально
  media.py add                    — только внести новое в опись, без облака (так делает pre-commit; отправит post-commit)
  media.py push [--history] [-n]  — внести новое в опись и отправить в облако; --history — ещё медиа из истории git,
                                    которых уже нет на диске (вид history); -n — только показать
  media.py pull <путь>… | --all [--dest папка] [--history]
                                  — скачать из облака (новый Mac); звук приходит сжатой копией `<имя>.opus`
  media.py verify [--deep]        — облако против описи: каждый файл на месте, размер совпадает; --deep — ещё сверка
                                    содержимого (rclone check / cryptcheck) для того, что есть на диске
  media.py mv <старый> <новый>    — переименовать файл на диске, в описи и в открытом облаке, поправить ссылки в .md
  media.py prune [-n] [--yes]     — показать лишнее в облаке: скачанное, которое дереву не нужно, и старые копии, которых
                                    нет в описи (семейные — отдельной строкой). Стирает только с --yes и насовсем, мимо
                                    корзины облака; на диске ничего не трогает. -n — только показать, даже с --yes
  media.py rm <путь> [--force]    — убрать файл с диска (в Корзину), из описи и из открытого облака (в его корзину);
                                    семейный оригинал — только с --force
  media.py check-staged           — для pre-commit: медиа в индексе git — стоп (новое на диске pre-commit вносит сам: add)
  media.py stub                   — только на GitHub (CI): пустые файлы по описи, чтобы проверки видели «файл есть»

Что идёт в облако (решение владельца дерева, 26.12.2026): только то, что связано с деревом, — не склад скачанного.
  • всё семейное (1_sources/family, вместе со звуком) и обработанное (2_transcripts) — всегда, даже если на сайте его нет;
  • скачанное из сети (1_sources/found, 1_sources/others_trees) и черновики (1_sources/inbox) — только если на файл
    ссылается карточка дерева (люди, места, события, источники, биографии в 3_research/tree) или его показывает сайт
    как снимок (выгрузка 4_outputs/site_export/media). Ссылка из отчёта, журнала, сверки или навыка — не считается;
  • файл из списка 1_sources/found/_ОТКУДА_СКАЧАТЬ.tsv (файл, МБ, откуда, ссылка, sha256) — никогда: вместо копии
    хранится запись, где взять его снова. prune, прежде чем стереть скачанное, дописывает туда строку сам, если знает
    источник (Телеграм: telegram/<группа>/files/<номер>_…). Источника не знает — не стирает, а показывает.
Остальное — только на Mac. Привязал к карточке позже — уйдёт со следующим push.

Вид хранилища: `rclone` — любой remote rclone (Jottacloud, S3/R2, Google Drive…), `local` — папка, `none` — никуда.
Переменные (обычно не нужны; или ~/.config/ftree/env — paths.setting): MEDIA_ROOT — корень проекта; MEDIA_REMOTE,
MEDIA_OPEN_REMOTE — адрес закрытого и открытого хранилища вместо ftree.toml (для проверок); MEDIA_CACHE — где хранить сжатый звук и кэш сумм; FFMPEG — путь к ffmpeg. Пароль файла настроек rclone берётся из
Связки ключей (`rclone-config`), если он там есть; в файлах проекта пароля нет.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import destinations  # где хранить: [storage.media] и [storage.private] в ftree.toml дерева, без значений по умолчанию
import paths  # раскладка этажей (пути от корня одинаковы в любом дереве)

_R = paths.rel
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".heic", ".gif"}
AUDIO_EXT = {".m4a", ".wav", ".mp3"}
VIDEO_EXT = {".mp4", ".mov"}
MEDIA_EXT = PHOTO_EXT | AUDIO_EXT | VIDEO_EXT | {".pdf", ".opus"}
# Где искать медиа. Остальное (web/, web/site_assets/ — картинки кода; 4_outputs/ — собирается заново) — не медиа.
SCAN_DIRS = tuple(map(_R, (paths.SOURCES, paths.TRANSCRIPTS, paths.RESEARCH)))
_GASO_OLD = _R(paths.ARCHIVES_ONLINE / "gaso_smolensk")
# Что не идёт ни в опись, ни в облако (раздел 4 плана):
EXCLUDE = (
    f"{_GASO_OLD}/ф48*/*",                             # папки дел — сырьё ГАСО → $ARCHIVES_LOCAL/raw;
    # страница о нашем человеке — файлом прямо в gaso_smolensk/ с именем по содержанию: это находка, идёт в опись
    f"{_R(paths.ARCHIVES_ONLINE)}/rusneb_*/*",          # справочники-сканы >20 МБ → archives/raw (решение 8)
    f"{_R(paths.TRANSCRIPTS_AUDIO)}/_raw_*/*",          # копии звука для распознавания — делаются заново из m4a
    f"{_R(paths.FAMILY)}/social/*.zip",                 # выгрузки соцсетей → ~/Backups/social_raw
)
# Медиа из истории git: что из этого НЕ берём (код, сборки, профиль браузера, чужие переписки, копии звука)
HISTORY_EXCLUDE = (".wbh-profile/*", "tools/*", f"{_R(paths.OUTPUTS)}/*", "web/*", "output/*.pdf", "data/social_export/*",
                   "*/_raw_*/*.wav", f"{_GASO_OLD}/ф48*/*")
CODE_MEDIA = ("web/",)          # картинки, которые остаются в git (это код)
MANIFEST = Path("media") / "manifest.jsonl"
OPUS = ["-c:a", "libopus", "-b:a", "24k", "-ac", "1", "-application", "voip"]
COPY_FORMAT = "opus-24k-mono"
OPEN, CRYPT = "open", "crypt"


@dataclass
class Ctx:
    root: Path
    remote: str | None        # закрытое хранилище (звук, видео, PDF, история); None — не задано, туда ничего не уходит
    open_remote: str | None   # открытое хранилище (фото); None — не задано
    cache: Path
    encrypted: bool = False   # закрытое помечено encrypted = true: remote обязан быть вида crypt
    _hashes: dict = field(default_factory=dict)
    _names: dict = field(default_factory=dict)  # (хранилище, имя в NFC) → имя, как оно записано в облаке

    @property
    def manifest(self) -> Path:
        return self.root / MANIFEST

    @property
    def hash_cache(self) -> Path:
        return self.cache / "hashes.json"

    def base(self, store: str) -> str | None:
        return self.open_remote if store == OPEN else self.remote

    def configured(self) -> list[str]:
        return [s for s in (OPEN, CRYPT) if self.base(s)]


def _slash(remote: str | None) -> str | None:
    if not remote:
        return None
    return remote if remote.endswith((":", "/")) else remote + "/"


STORE_NAME = {OPEN: "открытое ([storage.media])", CRYPT: "закрытое ([storage.private])"}


def make_ctx(root: str | None = None, remote: str | None = None, open_remote: str | None = None) -> Ctx:
    root_p = Path(root or os.environ.get("MEDIA_ROOT") or _tree_root())
    configured = destinations.stores(_toml(root_p))
    private, media_store = configured.get("private"), configured.get("media")
    encrypted = bool(not (remote or paths.setting("MEDIA_REMOTE")) and private and private.encrypted)
    remote = remote or paths.setting("MEDIA_REMOTE") or (private.address if private else None)
    open_remote = open_remote or paths.setting("MEDIA_OPEN_REMOTE") or (media_store.address if media_store else None)
    cache = Path(os.environ.get("MEDIA_CACHE")
                 or (paths.CACHE if root_p.resolve() == paths.ROOT.resolve() else root_p / "tools" / ".cache") / "media")
    ctx = Ctx(root_p, _slash(remote), _slash(open_remote), cache, encrypted=encrypted)
    if ctx.hash_cache.exists():
        ctx._hashes = json.loads(ctx.hash_cache.read_text(encoding="utf-8"))
    return ctx


def _tree_root() -> Path:
    return paths.find_root()


def _toml(root: Path) -> dict:
    f = root / "ftree.toml"
    if not f.exists():
        return {}
    import tomllib
    return tomllib.loads(f.read_text(encoding="utf-8"))


# ---------- опись ----------

def load(ctx: Ctx) -> dict[str, dict]:
    if not ctx.manifest.exists():
        return {}
    rows = (json.loads(line) for line in ctx.manifest.read_text(encoding="utf-8").splitlines() if line.strip())
    return {r["path"]: r for r in rows}


def save(ctx: Ctx, rows: dict[str, dict]) -> None:
    ctx.manifest.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(rows[p], ensure_ascii=False, sort_keys=True) + "\n" for p in sorted(rows))
    tmp = ctx.manifest.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(ctx.manifest)
    ctx.cache.mkdir(parents=True, exist_ok=True)
    ctx.hash_cache.write_text(json.dumps(ctx._hashes, ensure_ascii=False), encoding="utf-8")


@contextlib.contextmanager
def locked(ctx: Ctx):
    """Опись правит один процесс за раз: фоновая отправка (post-commit) и коммит соседней сессии не затрут друг друга."""
    ctx.cache.mkdir(parents=True, exist_ok=True)
    with open(ctx.cache / "manifest.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def excluded(rel: str, patterns=EXCLUDE) -> bool:
    return any(fnmatch.fnmatch(rel, p) for p in patterns)


def is_media(rel: str) -> bool:
    return Path(rel).suffix.lower() in MEDIA_EXT


def icloud_copy(folder: Path, name: str) -> bool:
    """Мусорная копия iCloud: «фото 2.jpg» рядом с «фото.jpg». «Lipowa 2.m4a» без «Lipowa.m4a» — настоящий файл."""
    m = re.fullmatch(r"(.+) \d+(\.[^.]+)", name)
    return bool(m) and (folder / (m.group(1) + m.group(2))).exists()


def unchecked_audio(rel: str) -> bool:
    """Исходная запись в папке аудио (.m4a, .wav, .mp3): её ещё не проверили на личное. Забирает её слежение
    (audio_watch.py), а в архив идёт только .opus, который сделал audio_cut.py после проверки."""
    return rel.startswith(_R(paths.AUDIO) + "/") and Path(rel).suffix.lower() in AUDIO_EXT


def scan(ctx: Ctx) -> list[str]:
    """Медиа на диске (пути от корня), которые должны быть в описи."""
    found = []
    for top in SCAN_DIRS:
        for dirpath, dirs, files in os.walk(ctx.root / top):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in files:
                rel = (Path(dirpath) / name).relative_to(ctx.root).as_posix()
                if is_media(rel) and not excluded(rel) and not icloud_copy(Path(dirpath), name):
                    found.append(rel)
    return sorted(found)


def kind_of(rel: str) -> str:
    if Path(rel).suffix.lower() in AUDIO_EXT:
        return "audio"
    if rel.startswith(_R(paths.FAMILY) + "/"):
        return "family"
    if rel.startswith(_R(paths.PHOTOS_PROCESSED) + "/"):
        return "processed"
    return "found"


_REF_EXT = re.compile(r"\.(?:" + "|".join(e[1:] for e in sorted(MEDIA_EXT)) + r")\b", re.I)
_REF_STOP = re.compile(r"[\[\]()|/\\\"'`\n\t<>]")
# Скачанное: найденное в сети, чужие деревья и черновики, которые ещё не разобраны
_RAW = tuple(_R(p) + "/" for p in (paths.FOUND, paths.OTHERS_TREES, paths.INBOX))
# Карточки дерева. Служебные списки в корне 3_research/tree (_СВЕРКА.md…) и переводы — не карточки
_CARDS = tuple(map(_R, (paths.PEOPLE, paths.PLACES, paths.EVENTS, paths.TREE_SOURCES, paths.BIOS)))
SOURCES_LIST = Path(_R(paths.FOUND)) / "_ОТКУДА_СКАЧАТЬ.tsv"
SOURCES_HEAD = ("файл", "МБ", "откуда", "ссылка", "sha256")
_TELEGRAM = re.compile(re.escape(_R(paths.FOUND)) + r"/telegram/([^/]+)/files/(\d+)_")


@dataclass
class Rule:
    """По чему решаем, нужен ли скачанный файл в облаке."""
    cards: set[str]                 # имена файлов, на которые ссылаются карточки
    site: set[tuple[str, str]] | None  # снимки на сайте: (сумма пути или "", имя); None — выгрузки сайта нет
    listed: set[str]                # _ОТКУДА_СКАЧАТЬ.tsv: пути
    listed_sha: set[str]            # …и суммы: переименованный файл остаётся в списке


def cloud_rule(ctx: Ctx) -> Rule:
    listed, listed_sha = source_list(ctx)
    return Rule(referenced_names(ctx), site_photos(ctx), listed, listed_sha)


def source_list(ctx: Ctx) -> tuple[set[str], set[str]]:
    """Список «откуда скачать снова»: пути и суммы файлов."""
    f = ctx.root / SOURCES_LIST
    rows = [ln.split("\t") for ln in f.read_text(encoding="utf-8").splitlines()[1:] if ln.strip()] if f.exists() else []
    return {nfc(r[0]) for r in rows}, {r[4].strip() for r in rows if len(r) > 4 and r[4].strip()}


def telegram_source(rel: str) -> tuple[str, str] | None:
    """Файл из группы Телеграма → (откуда, ссылка); номер сообщения — в имени файла или папки распакованного архива."""
    m = _TELEGRAM.match(rel)
    if not m:
        return None
    group, number = m.groups()
    if re.fullmatch(r"(-100)?\d+", group):
        group = group.removeprefix("-100")
        return f"Телеграм, группа (закрытая) {group}, сообщение {number}", f"https://t.me/c/{group}/{number}"
    return f"Телеграм, группа @{group}, сообщение {number}", f"https://t.me/{group}/{number}"


def site_name(stem: str) -> str:
    """Имя снимка, как его пишет site_export.py: всё, кроме букв, цифр, точки и дефиса, — подчёркивание."""
    return re.sub(r"[^\w.-]", "_", nfc(stem))


def site_photos(ctx: Ctx) -> set[tuple[str, str]] | None:
    """Снимки в выгрузке сайта. Там два вида имён (site_export.py): photo() — «<имя>.jpg» прямо в media/, thumb() —
    «<6 знаков суммы пути>_<имя до 80 знаков>.jpg» в media/l и media/s."""
    top = ctx.root / _R(paths.SITE_EXPORT) / "media"
    if not top.is_dir():
        return None
    out = {("", nfc(f.stem)) for f in top.glob("*.jpg")}
    for f in (*top.glob("l/*.jpg"), *top.glob("s/*.jpg")):
        digest, _, name = nfc(f.stem).partition("_")
        out |= {("", name), (digest, name[:3])}
    return out


def on_site(ctx: Ctx, rel: str, site: set[tuple[str, str]] | None) -> bool:
    """Сайт показывает этот файл как снимок? По имени, а если сайт вырезал из имени номер дома — по сумме пути."""
    if not site or Path(rel).suffix.lower() not in PHOTO_EXT:
        return False
    name = site_name(Path(rel).stem)
    digest = hashlib.md5(str(ctx.root / rel).encode()).hexdigest()[:6]
    return ("", name) in site or ("", name[:80]) in site or (digest, name[:3]) in site


def referenced_names(ctx: Ctx) -> set[str]:
    """Имена медиа-файлов (без папки, в NFC), на которые ссылаются карточки дерева: люди, места, события, источники,
    биографии. Отчёты, журнал, сверки и навыки — не ссылка: там перечислено всё, что скачивали и смотрели."""
    names: set[str] = set()
    for top in _CARDS:
        for p in (ctx.root / top).rglob("*.md"):
            text = p.read_text(encoding="utf-8", errors="ignore")
            for m in _REF_EXT.finditer(text):  # от расширения назад до разделителя (быстрее regex с +?)
                head = text[max(0, m.start() - 300):m.start()]
                stops = list(_REF_STOP.finditer(head))
                cand = (head[stops[-1].end():] if stops else head) + m.group(0)
                words = cand.strip().split(" ")  # «см. Сергей 1950.jpg» — имя с пробелами: все хвосты
                names.update(nfc(" ".join(words[i:])) for i in range(len(words)))
    return names


def wanted_in_cloud(ctx: Ctx, row: dict, rule: Rule) -> bool:
    """Семейное, обработанное и звук разговоров — всегда. Скачанное (_RAW), в том числе старое из истории git, — только
    если на него ссылается карточка или его показывает сайт. Из списка «откуда скачать» — никогда."""
    rel = row["path"]
    if excluded(rel) or nfc(rel) in rule.listed:  # EXCLUDE — сырьё, которому место в archives/raw
        return False
    if not rel.startswith(_RAW):
        return True
    return row["sha256"] not in rule.listed_sha and (
        nfc(Path(rel).name) in rule.cards or on_site(ctx, rel, rule.site))


def store_of(rel: str, kind: str) -> str:
    """Фото — в открытое хранилище (родня смотрит в приложении); звук, видео, PDF и старое из истории — в шифрованное."""
    return OPEN if Path(rel).suffix.lower() in PHOTO_EXT and kind != "history" else CRYPT


def sha256(ctx: Ctx, rel: str) -> tuple[str, int]:
    """Сумма файла; пересчёт, только если поменялись размер, inode или время (кэш)."""
    p = ctx.root / rel
    st = p.stat()
    key = [st.st_size, st.st_ino, st.st_mtime_ns]
    hit = ctx._hashes.get(rel)
    if hit and hit[:3] == key:
        return hit[3], st.st_size
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    ctx._hashes[rel] = key + [h.hexdigest()]
    return h.hexdigest(), st.st_size


def remote_name(digest: str, ext: str) -> str:
    return f"media/{digest[:2]}/{digest}{ext.lower()}"


def new_row(rel: str, digest: str, size: int) -> dict:
    kind = kind_of(rel)
    store = store_of(rel, kind)
    remote = rel if store == OPEN else None if kind == "audio" else remote_name(digest, Path(rel).suffix)
    return {"path": rel, "sha256": digest, "size": size, "kind": kind, "store": store, "remote": remote,
            "added": date.today().isoformat()}


def refresh(ctx: Ctx, rows: dict[str, dict]) -> dict[str, list[str]]:
    """Сверить опись с диском: новое — внести, изменённое — обновить. Вернуть, что нашлось."""
    report = {"new": [], "changed": [], "missing": [], "unchecked": []}
    on_disk = scan(ctx)
    for rel in on_disk:
        digest, size = sha256(ctx, rel)
        row = rows.get(rel)
        if row and row["sha256"] == digest and (row.get("pushed") or not unchecked_audio(rel)):
            continue
        if unchecked_audio(rel):   # новая или другая запись под старым именем — сначала проверка на личное
            report["unchecked"].append(rel)
            continue
        if row and size == 0 and row.get("size", 0) > 0:
            # пустой файл там, где в описи настоящий, — пустышка (media.py stub для проверок) или недокачанное: опись
            # не трогать, иначе её строка станет пустой, а отправка затрёт настоящий файл в хранилище
            continue
        report["changed" if row else "new"].append(rel)
        rows[rel] = new_row(rel, digest, size) | ({"added": row["added"]} if row else {})
    disk = set(on_disk)
    report["missing"] = [p for p, r in rows.items() if p not in disk and r["kind"] != "history"]
    return report


# ---------- rclone и ffmpeg ----------

def _env() -> dict:
    env = dict(os.environ)
    if "RCLONE_PASSWORD_COMMAND" not in env and not env.get("MEDIA_NO_KEYCHAIN"):
        probe = subprocess.run(["security", "find-generic-password", "-s", "rclone-config", "-w"],
                               capture_output=True, text=True)
        if probe.returncode == 0:
            env["RCLONE_PASSWORD_COMMAND"] = "security find-generic-password -s rclone-config -w"
    return env


def redact(text: str) -> str:
    """Убрать из текста пароли строки подключения (`password=…`): их «маскировка» в rclone обратима."""
    return re.sub(r"(password2?|pass|token)=[^,:'\"\s]+", r"\1=***", text or "")


def rclone(*args, check=True, capture=True) -> subprocess.CompletedProcess:
    r = subprocess.run(["rclone", *args], capture_output=capture, text=True, env=_env())
    if capture:
        r.stderr = redact(r.stderr)
    if check and r.returncode != 0:
        raise SystemExit(f"rclone {args[0]}: ошибка {r.returncode}\n{r.stderr[-2000:]}")
    return r


NO_SPACE = re.compile(r"NO_AVAILABLE_SPACE|HTTP error 460")  # так Jottacloud отвечает, когда место кончилось


def rclone_copy(*args) -> bool:
    """rclone copy с выводом на ходу. Отказы «нет места» (по нескольку строк на файл) не печатает, а возвращает True."""
    full = False
    with subprocess.Popen(["rclone", "copy", *args], stderr=subprocess.PIPE, text=True, env=_env()) as proc:
        for line in proc.stderr:
            if NO_SPACE.search(line):
                full = True
            else:
                print(redact(line), end="", file=sys.stderr, flush=True)
    return full


def space_used(address: str) -> str:
    """«занято 5.0 ГБ из 5.0 ГБ»; облако не говорит — «сколько занято, облако не сообщает»."""
    try:
        about = json.loads(rclone("about", address, "--json", check=False).stdout or "{}")
    except json.JSONDecodeError:
        about = {}
    if "used" not in about:
        return "сколько занято, облако не сообщает"
    return f"занято {about['used'] / 1e9:.1f} ГБ" + (f" из {about['total'] / 1e9:.1f} ГБ" if about.get("total") else "")


def remote_type(address: str) -> str:
    """Вид remote rclone по адресу: «имя:папка» → из rclone listremotes --long; «:crypt,…:» — строка подключения."""
    if address.startswith(":"):
        return re.split(r"[,:]", address[1:], maxsplit=1)[0]
    name = address.split(":", 1)[0] + ":"
    for line in rclone("listremotes", "--long", check=False).stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == name:
            return parts[1]
    return ""


def encryption_problem(ctx: Ctx) -> str | None:
    """Закрытое помечено encrypted = true, а remote не шифрует — текст для человека; всё верно — None."""
    if not ctx.encrypted or not ctx.remote:
        return None
    kind = remote_type(ctx.remote)
    if kind == "crypt":
        return None
    return (f"[storage.private] encrypted = true, а {redact(ctx.remote)} — " + (f"rclone вида {kind}" if kind else "не remote rclone")
            + ": звук, видео и PDF ушли бы незашифрованными. Нужен remote вида crypt (rclone config) или encrypted = false")


def remote_listing(ctx: Ctx) -> dict[tuple[str, str], int] | None:
    """Что лежит в облаке: (хранилище, имя) → размер. None — облако недоступно. Незаданное хранилище — пропускаем."""
    out: dict[tuple[str, str], int] = {}
    for store, base, prefix in ((CRYPT, ctx.remote and ctx.remote + "media", "media/"), (OPEN, ctx.open_remote, "")):
        if not base:
            continue
        r = rclone("lsjson", "-R", "--files-only", "--no-mimetype", "--no-modtime", base, check=False)
        if r.returncode != 0:
            if "directory not found" in (r.stderr or ""):
                continue
            print(f"⚠ облако {redact(base)} недоступно: {r.stderr.strip()[-300:]}", file=sys.stderr)
            return None
        for e in json.loads(r.stdout or "[]"):
            k = (store, nfc(prefix + e["Path"]))
            out[k] = e["Size"]
            ctx._names[k] = prefix + e["Path"]
    return out


def nfc(name: str) -> str:
    """Одна запись букв: macOS пишет «й» двумя знаками (NFD), Jottacloud хранит одним (NFC) — сравниваем в NFC."""
    return unicodedata.normalize("NFC", name)


def key(row: dict) -> tuple[str, str]:
    return row.get("store", CRYPT), nfc(row["remote"])


def ffmpeg() -> str:
    for cand in (os.environ.get("FFMPEG"), shutil.which("ffmpeg"), str(paths.ASR_HOME / "bin/ffmpeg")):
        if cand and Path(cand).exists():
            return cand
    raise SystemExit("нет ffmpeg: brew install ffmpeg (или FFMPEG=путь)")


def audio_copy(ctx: Ctx, row: dict) -> Path:
    """Сжатая копия звука (Opus 24 кбит/с, моно) — в кэше, по сумме оригинала; делается один раз."""
    out = ctx.cache / "opus" / f"{row['sha256']}.opus"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part.opus")
        subprocess.run([ffmpeg(), "-nostdin", "-loglevel", "error", "-y", "-i", str(ctx.root / row["path"]),
                        "-vn", "-map_metadata", "-1", *OPUS, str(tmp)], check=True)
        tmp.replace(out)
    return out


def prepare_audio(ctx: Ctx, row: dict) -> Path:
    src = audio_copy(ctx, row)
    if not row.get("copy"):
        h = hashlib.sha256(src.read_bytes()).hexdigest()
        row["copy"] = {"format": COPY_FORMAT, "sha256": h, "size": src.stat().st_size}
        row["remote"] = remote_name(h, ".opus")
    return src


def remote_size(row: dict) -> int:
    return row["copy"]["size"] if row.get("copy") else row["size"]


# ---------- медиа из истории git ----------

def history_rows(ctx: Ctx, rows: dict[str, dict]) -> list[dict]:
    """Медиа, которые были в git, а на диске и в описи их нет (по содержимому). Сумма — из самого блоба."""
    git = ["git", "-C", str(ctx.root)]
    if subprocess.run([*git, "rev-parse"], capture_output=True).returncode != 0:
        return []
    known = {r["sha256"] for r in rows.values()}
    objs = subprocess.run([*git, "-c", "core.quotepath=false", "rev-list", "--objects", "--all"],
                          capture_output=True, text=True, check=True).stdout.splitlines()
    out, seen = [], set()
    for line in objs:
        oid, _, rel = line.partition(" ")
        if not rel or not is_media(rel) or excluded(rel, HISTORY_EXCLUDE) or oid in seen or rel in rows:
            continue
        seen.add(oid)
        data = subprocess.run([*git, "cat-file", "blob", oid], capture_output=True, check=True).stdout
        digest = hashlib.sha256(data).hexdigest()
        if digest in known:
            continue
        known.add(digest)
        last = subprocess.run([*git, "log", "-1", "--format=%h", "--all", "--", rel],
                              capture_output=True, text=True).stdout.strip()
        out.append({"path": rel, "sha256": digest, "size": len(data), "kind": "history", "store": CRYPT,
                    "blob": oid, "commit": last, "added": date.today().isoformat(),
                    "remote": remote_name(digest, Path(rel).suffix)})
    return out


# ---------- команды ----------

def stage_dir(items: list[tuple[str, Path]]) -> Path:
    """Временная папка со ссылками «имя в облаке → файл на диске» — чтобы отправить всё одним вызовом rclone."""
    tmp = Path(tempfile.mkdtemp(prefix="media_stage_"))
    for name, src in items:
        dst = tmp / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            dst.symlink_to(src.resolve())
    return tmp


def mb(rows_or_sizes) -> str:
    return f"{sum(r['size'] if isinstance(r, dict) else r for r in rows_or_sizes) / 1e6:.1f} МБ"


def say_unchecked(rep: dict) -> None:
    if rep["unchecked"]:
        print(f"записи без проверки на личное — в опись и облако не идут: {len(rep['unchecked'])} "
              "(их забирает слежение: rodo audio-watch status)")


def only_on_mac(local: list[dict]) -> None:
    if local:
        print(f"только на Mac (скачано из сети, дерево на это не ссылается): {len(local)} файлов, {mb(local)}")


def no_site(rule: Rule) -> None:
    if rule.site is None:
        print("⚠ выгрузки сайта нет (rodo site export): какие скачанные снимки он показывает, неизвестно — считаются "
              "только ссылки из карточек")


def drop_marks(ctx: Ctx, rows: dict[str, dict], rule: Rule, listing: dict) -> int:
    """Снять пометку «в облаке» со скачанного, которого там уже нет и быть не должно. Нужное, но пропавшее, не трогаем:
    о нём должен сказать verify."""
    gone = [r for r in rows.values() if r.get("pushed") and r.get("remote") and ctx.base(r.get("store", CRYPT))
            and key(r) not in listing and not wanted_in_cloud(ctx, r, rule)]
    for r in gone:
        del r["pushed"]
    return len(gone)


def cmd_status(ctx: Ctx, args) -> int:
    rows = load(ctx)
    rep = refresh(ctx, dict(rows))
    kinds: dict[str, list] = {}
    for r in rows.values():
        kinds.setdefault(f"{r['kind']} ({r.get('store', CRYPT)})", []).append(r)
    print(f"Опись: {len(rows)} файлов, {sum(r['size'] for r in rows.values()) / 1e6:.0f} МБ на диске")
    for k, rs in sorted(kinds.items()):
        print(f"  {k:20} {len(rs):5}  в облаке {sum(1 for r in rs if r.get('pushed')):5}")
    rule = cloud_rule(ctx)
    local = [r for r in rows.values() if not wanted_in_cloud(ctx, r, rule)]
    skip = {r["path"] for r in local}
    unsent = [p for p, r in rows.items() if not r.get("pushed") and p not in skip]
    no_site(rule)
    only_on_mac(local)
    say_unchecked(rep)
    for label, items in (("не в описи (новые)", rep["new"]), ("изменились на диске", rep["changed"]),
                         ("не отправлены в облако", unsent), ("нет локально (media.py pull)", rep["missing"])):
        if items:
            print(f"{label}: {len(items)}")
            for p in items[:10]:
                print(f"  {p}")
            if len(items) > 10:
                print(f"  … ещё {len(items) - 10}")
    # опись не трогаем — status только смотрит; кэш сумм сохраняем, чтобы в следующий раз не считать заново
    ctx.cache.mkdir(parents=True, exist_ok=True)
    ctx.hash_cache.write_text(json.dumps(ctx._hashes, ensure_ascii=False), encoding="utf-8")
    return 1 if rep["new"] or rep["changed"] or unsent else 0


def cmd_add(ctx: Ctx, args) -> int:
    with locked(ctx):
        rows = load(ctx)
        rep = refresh(ctx, rows)
        if rep["new"] or rep["changed"]:
            save(ctx, rows)
    for p in rep["new"] + rep["changed"]:
        print(f"в опись: {p}")
    return 0


def not_configured(ctx: Ctx) -> int:
    print(destinations.HOW_STORAGE)
    return 0


def cmd_push(ctx: Ctx, args) -> int:
    if not ctx.configured():  # хранилище не задано — ничего никуда; опись живёт и так (её ведёт pre-commit)
        return not_configured(ctx)
    for store in (OPEN, CRYPT):
        if not ctx.base(store):
            print(f"{STORE_NAME[store]} не задано в ftree.toml — туда ничего не отправляется")
    blocked = encryption_problem(ctx)
    if blocked:
        print(f"✋ {blocked}")
    # опись — под замком только на чтение и запись; сама отправка (минуты на большой звук) идёт без замка
    with locked(ctx):
        rows = load(ctx)
        rep = refresh(ctx, rows)
        if args.history:
            for r in history_rows(ctx, rows):
                rows[r["path"]] = r
        print(f"новых {len(rep['new'])}, изменилось {len(rep['changed'])}, нет локально {len(rep['missing'])}")
        say_unchecked(rep)
        usable = {s for s in ctx.configured() if not (s == CRYPT and blocked)}
        rule = cloud_rule(ctx)
        no_site(rule)
        todo = [r for r in rows.values() if not r.get("pushed") and r.get("store", CRYPT) in usable
                and (r["kind"] == "history" or (ctx.root / r["path"]).exists())
                and r["path"] not in rep["unchecked"]]
        local = [r for r in todo if not wanted_in_cloud(ctx, r, rule)]
        skip = {r["path"] for r in local}
        todo = [r for r in todo if r["path"] not in skip]
        only_on_mac(local)
        if args.dry_run:
            for store in sorted(usable):
                part = [r for r in todo if r.get("store", CRYPT) == store]
                print(f"в {redact(ctx.base(store))}: {len(part)} файлов, {sum(r['size'] for r in part) / 1e6:.0f} МБ (до сжатия звука)")
            return 0
        items, blobs_dir = [], Path(tempfile.mkdtemp(prefix="media_blobs_"))
        for r in todo:
            if r["kind"] == "audio":
                items.append((prepare_audio(ctx, r), r))
            elif r["kind"] == "history":
                blob = blobs_dir / r["sha256"]
                blob.write_bytes(subprocess.run(["git", "-C", str(ctx.root), "cat-file", "blob", r["blob"]],
                                                capture_output=True, check=True).stdout)
                items.append((blob, r))
            else:
                items.append((ctx.root / r["path"], r))
        save(ctx, rows)  # опись — до отправки: прервётся rclone — опись уже знает про файлы
    if not items:
        print("отправлять нечего")
        return 0
    full = set()  # хранилища, где кончилось место
    for store in (OPEN, CRYPT):
        part = [(r["remote"], src) for src, r in items if r.get("store", CRYPT) == store]
        if not part:
            continue
        tmp = stage_dir(part)
        print(f"отправляю {len(part)} файлов в {redact(ctx.base(store))} …", flush=True)
        # шифрованное: имя = сумма, значит есть — то же самое; открытое: имя = путь, сверяем по содержимому
        how = ["--ignore-existing"] if store == CRYPT else ["--checksum"]
        if rclone_copy("-L", *how, "--transfers", "4", "--stats-one-line", "--stats", "60s", str(tmp), ctx.base(store)):
            full.add(store)
        shutil.rmtree(tmp, ignore_errors=True)
    shutil.rmtree(blobs_dir, ignore_errors=True)
    listing = remote_listing(ctx)
    sent = {r["path"]: r for _, r in items if listing is not None and listing.get(key(r)) == remote_size(r)}
    with locked(ctx):  # опись перечитать: пока шла отправка, её мог дописать коммит соседней сессии
        rows = load(ctx)
        for path, r in sent.items():
            if path in rows and rows[path]["sha256"] == r["sha256"]:
                rows[path]["pushed"] = date.today().isoformat()
        if listing is not None:
            drop_marks(ctx, rows, rule, listing)
        save(ctx, rows)
    left = [remote_size(r) for _, r in items if r["path"] not in sent and r.get("store", CRYPT) in full]
    if full and listing is not None and left:
        print(f"✋ В облаке кончилось место: {space_used(ctx.base(min(full)))}; не поместилось {len(left)} файлов, {mb(left)}. "
              "Что там лишнее — media.py prune -n")
    print(f"в облаке: {len(sent)} из {len(items)}"
          + ("" if len(sent) == len(items) or full else " — остальное: media.py push ещё раз"))
    return 0 if len(sent) == len(items) and not blocked else 1


def cmd_verify(ctx: Ctx, args) -> int:
    if not ctx.configured():
        return not_configured(ctx)
    rule = cloud_rule(ctx)
    no_site(rule)
    rows = {p: r for p, r in load(ctx).items()  # сверяем только заданное и то, что должно быть в облаке
            if ctx.base(r.get("store", CRYPT)) and wanted_in_cloud(ctx, r, rule)}
    listing = remote_listing(ctx)
    if listing is None:
        return 2
    bad = []
    for r in rows.values():
        if not r.get("remote"):
            bad.append(f"нет имени в облаке (звук не сжат — media.py push): {r['path']}")
        elif key(r) not in listing:
            bad.append(f"нет в облаке: {r['path']}")
        elif listing[key(r)] != remote_size(r):
            bad.append(f"размер в облаке {listing[key(r)]} ≠ {remote_size(r)}: {r['path']}")
        elif r["kind"] != "history" and (ctx.root / r["path"]).exists() and sha256(ctx, r["path"])[0] != r["sha256"]:
            bad.append(f"на диске изменился (media.py push): {r['path']}")
    notes = []
    if args.deep and not bad:
        for store in ctx.configured():
            items = []
            for r in rows.values():
                if r.get("store", CRYPT) != store:
                    continue
                if r["kind"] == "audio":
                    cached = ctx.cache / "opus" / f"{r['sha256']}.opus"
                    if cached.exists():
                        items.append((r["remote"], cached))
                elif r["kind"] != "history" and (ctx.root / r["path"]).exists():
                    items.append((r["remote"], ctx.root / r["path"]))
            if not items:
                continue
            tmp = stage_dir(items)
            if store == CRYPT:
                res = rclone("cryptcheck", "-L", "--one-way", str(tmp / "media"), ctx.remote + "media", check=False)
            else:
                res = rclone("check", "-L", "--one-way", str(tmp), ctx.open_remote, check=False)
            shutil.rmtree(tmp, ignore_errors=True)
            notes.append(f"{store}: содержимое сверено у {len(items)}")
            if res.returncode != 0:
                bad.append(f"{store} check: " + (res.stderr or "").strip()[-1500:])
    expected = {key(r) for r in rows.values() if r.get("remote")}
    orphans = set(listing) - expected
    for b in bad[:50]:
        print("✗", b)
    extra = ""
    if orphans:
        by = {s: sum(1 for k in orphans if k[0] == s) for s in (OPEN, CRYPT)}
        extra = f"; в облаке лишних: открытом {by[OPEN]}, шифрованном {by[CRYPT]} (старые версии, переименованное или скачанное; показать — media.py prune -n)"
    print(f"Проверка: в описи {len(rows)}, в облаке {len(listing)}, расхождений {len(bad)}"
          + (f"; {', '.join(notes)}" if notes else "") + extra)
    return 1 if bad else 0


def old_paths(ctx: Ctx, names: set[str]) -> dict[str, dict]:
    """Чем были старые копии в шифрованном хранилище (там имя — сумма): их строки из прошлых версий описи в git."""
    if not names:
        return {}
    log = subprocess.run(["git", "-C", str(ctx.root), "log", "--format=", "-p", "-U0", "--", MANIFEST.as_posix()],
                         capture_output=True, text=True).stdout
    out: dict[str, dict] = {}
    for line in log.splitlines():
        m = re.search(r'"remote": "([^"]+)"', line) if line.startswith("-{") else None
        if m and m[1] in names:
            with contextlib.suppress(json.JSONDecodeError):
                out.setdefault(m[1], json.loads(line[1:]))
    return out


PRUNE_GROUPS = (  # что показывает prune: ключ, подпись, стирать ли
    ("downloaded", "скачанное, дереву не нужно, источник записан", True),
    ("old_family", "СТАРЫЕ ВЕРСИИ СЕМЕЙНЫХ ФАЙЛОВ (на Mac есть файл с тем же именем)", True),
    ("old_processed", "СТАРЫЕ ВЕРСИИ СЕМЕЙНЫХ ДОКУМЕНТОВ И ОБРАБОТАННЫХ СНИМКОВ (2_transcripts)", True),
    ("old", "старые копии остального: в описи их уже нет", True),
    ("no_source", "скачанное, дереву не нужно, но источник неизвестен — впишите строку в " + SOURCES_LIST.name, False),
    ("only_copy", "на Mac такого файла нет, в облаке может быть единственная копия", False),
    ("unknown", "непонятно, что это: ни в описи, ни в её истории нет", False),
)


def prune_plan(ctx: Ctx, rows: dict[str, dict], rule: Rule, listing: dict) -> tuple[dict[str, list], list[tuple]]:
    """Разложить лишнее в облаке по PRUNE_GROUPS: группа → [(ключ, размер, подпись)]; и строки, которых не хватает в
    списке «откуда скачать»."""
    by_key: dict[tuple, list[dict]] = {}   # шифрованное: одно имя на одинаковое содержимое — строк может быть несколько
    for r in rows.values():
        if r.get("remote"):
            by_key.setdefault(key(r), []).append(r)
    on_mac = {nfc(Path(p).name) for p in rows if (ctx.root / p).exists()}
    before = old_paths(ctx, {name for store, name in listing if store == CRYPT and (store, name) not in by_key})
    plan: dict[str, list] = {g: [] for g, *_ in PRUNE_GROUPS}
    new_sources = []

    def listed(r: dict) -> bool:
        return nfc(r["path"]) in rule.listed or r["sha256"] in rule.listed_sha

    for k, size in sorted(listing.items()):
        store, name = k
        if k in by_key:
            same = by_key[k]
            if any(wanted_in_cloud(ctx, r, rule) for r in same):
                continue
            here = [r for r in same if r["kind"] != "history" and (ctx.root / r["path"]).exists()
                    and sha256(ctx, r["path"])[0] == r["sha256"]]
            known = next((r for r in here if listed(r) or telegram_source(r["path"])), None)
            if known and not listed(known):
                new_sources.append((known["path"], f"{known['size'] / 1e6:.1f}", *telegram_source(known["path"]), known["sha256"]))
            plan["downloaded" if known else "no_source" if here else "only_copy"].append((k, size, (known or same[0])["path"]))
            continue
        was = before.get(name) if store == CRYPT else {"path": name, "kind": kind_of(name)}
        if not was or (store == OPEN and not name.startswith(tuple(d + "/" for d in SCAN_DIRS))):
            plan["unknown"].append((k, size, name))
            continue
        rel = was["path"]
        if rel.startswith(_R(paths.FAMILY) + "/") or was["kind"] == "audio":
            group = "old_family" if nfc(Path(rel).name) in on_mac else "only_copy"
        elif rel.startswith(_R(paths.TRANSCRIPTS) + "/"):
            group = "old_processed"
            rel += "" if nfc(Path(rel).name) in on_mac else " · на Mac файла с таким именем нет"
        elif rel.startswith(_RAW) and nfc(rel) not in rule.listed and nfc(Path(rel).name) not in on_mac:
            group = "no_source"
        else:
            group = "old"
        plan[group].append((k, size, rel))
    return plan, new_sources


def add_sources(ctx: Ctx, new: list[tuple]) -> None:
    """Дописать строки в список «откуда скачать снова»."""
    if not new:
        return
    f = ctx.root / SOURCES_LIST
    text = f.read_text(encoding="utf-8") if f.exists() else "\t".join(SOURCES_HEAD) + "\n"
    if not text.endswith("\n"):
        text += "\n"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text + "".join("\t".join(row) + "\n" for row in new), encoding="utf-8")


def cmd_prune(ctx: Ctx, args) -> int:
    """Показать, а с --yes — стереть из облака то, чему там не место. Диск не трогаем. Стираем насовсем, поэтому только
    то, что есть на Mac (у скачанного ещё и записано, откуда его взять), и старые версии обработанного. Остальное — показать."""
    if not ctx.configured():
        return not_configured(ctx)
    listing = remote_listing(ctx)
    if listing is None:
        return 2
    rule = cloud_rule(ctx)
    no_site(rule)
    with locked(ctx):
        rows = load(ctx)
    plan, new_sources = prune_plan(ctx, rows, rule, listing)
    for group, title, erase in PRUNE_GROUPS:
        if plan[group]:
            print(f"{'стереть' if erase else 'оставить'} — {title}: {len(plan[group])} файлов, "
                  f"{mb(size for _, size, _ in plan[group])}")
            for (store, _), size, label in plan[group]:
                print(f"  {label} · {mb([size])}" + (" · закрытое" if store == CRYPT else ""))
    drop = [k for group, _, erase in PRUNE_GROUPS if erase for k, *_ in plan[group]]
    total = mb(size for group, _, erase in PRUNE_GROUPS if erase for _, size, _ in plan[group])
    if new_sources:
        print(f"в {SOURCES_LIST.name} допишется строк: {len(new_sources)}")
    if args.dry_run or not args.yes:
        stale = drop_marks(ctx, rows, rule, listing)  # rows здесь не сохраняем — только посчитать
        print(f"снять пометку «в облаке» (там этих файлов уже нет): {stale}")
        print(f"показано, ничего не стёрто; стереть {len(drop)} файлов, {total}, насовсем — media.py prune --yes")
        return 0
    if drop and rule.site is None:
        print("✋ не стираю: без выгрузки сайта не понять, какие снимки он показывает")
        return 2
    add_sources(ctx, new_sources)  # сначала запись, откуда скачать, потом удаление
    for store in (OPEN, CRYPT):
        names = [ctx._names[k] for k in drop if k[0] == store]
        if not names:
            continue
        lst = Path(tempfile.mkdtemp(prefix="media_prune_")) / "files.txt"
        lst.write_text("\n".join(names) + "\n", encoding="utf-8")
        # корзина Jottacloud занимает место, а чистить её всю нельзя — там бывают и личные файлы: эти стираем мимо неё
        # (под шифрованным хранилищем лежит тот же Jottacloud; другим видам облака настройка безразлична)
        rclone("delete", "--jottacloud-hard-delete", "--files-from-raw", str(lst), ctx.base(store), check=False, capture=False)
        shutil.rmtree(lst.parent, ignore_errors=True)
    after = remote_listing(ctx) if drop else listing
    if after is None:
        print("✋ облако не ответило после удаления: что стёрто, неизвестно — повторите media.py prune -n")
        return 2
    with locked(ctx):  # опись перечитать: пока шло удаление, её мог дописать коммит соседней сессии
        rows = load(ctx)
        stale = drop_marks(ctx, rows, rule, after)
        save(ctx, rows)
    left = [k for k in drop if k in after]
    print(f"стёрто из облака насовсем: {len(drop) - len(left)} из {len(drop)}; снято пометок «в облаке»: {stale}; "
          "на диске ничего не тронуто")
    return 1 if left else 0


def cmd_pull(ctx: Ctx, args) -> int:
    rows = load(ctx)
    dest = Path(args.dest) if args.dest else ctx.root
    want = [r for r in rows.values() if (args.all and (args.history or r["kind"] != "history"))
            or r["path"] in args.paths]
    unknown = [p for p in args.paths if p not in rows]
    for p in unknown:
        print(f"нет в описи: {p}")
    items = []
    for r in want:
        target = dest / r["path"]
        if r.get("copy"):
            target = target.with_suffix(".opus")  # звук в облаке — сжатая копия
        if target.exists() and not args.dest:
            continue
        if not r.get("pushed"):
            print(f"не было в облаке: {r['path']}")
            continue
        items.append((r, target))
    if not items:
        print("скачивать нечего")
        return 1 if unknown else 0
    lost = sorted({STORE_NAME[r.get("store", CRYPT)] for r, _ in items if not ctx.base(r.get("store", CRYPT))})
    if lost:
        print(f"✋ хранилище не задано в ftree.toml: {', '.join(lost)} — откуда скачивать?\n{destinations.HOW_STORAGE}")
        return 2
    if remote_listing(ctx) is None:
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="media_pull_"))
    real = lambda r: ctx._names.get(key(r), r["remote"])  # noqa: E731 — имя, как его записало облако
    for store in (OPEN, CRYPT):
        names = sorted({real(r) for r, _ in items if r.get("store", CRYPT) == store})
        if names:
            (tmp / f"{store}.txt").write_text("".join(n + "\n" for n in names), encoding="utf-8")
            rclone("copy", "--files-from", str(tmp / f"{store}.txt"), ctx.base(store), str(tmp / store), capture=False)
    bad = 0
    for r, target in items:
        got = tmp / r.get("store", CRYPT) / real(r)
        want_sha = r["copy"]["sha256"] if r.get("copy") else r["sha256"]
        if not got.exists() or hashlib.sha256(got.read_bytes()).hexdigest() != want_sha:
            print(f"✗ не сошлась сумма: {r['path']}")
            bad += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(got, target)  # копия, а не перенос: одинаковые файлы в облаке лежат одним
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"скачано {len(items) - bad} из {len(items)}, суммы сверены")
    return 1 if bad or unknown else 0


def md_files(ctx: Ctx):
    """Где искать ссылки на медиа: все .md, кроме оригиналов (описи `00_ОПИСЬ_*` в оригиналах — можно)."""
    for dirpath, dirs, files in os.walk(ctx.root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", paths.OUTPUTS.name)]
        for name in files:
            if not name.endswith(".md"):
                continue
            p = Path(dirpath) / name
            rel = p.relative_to(ctx.root).as_posix()
            if rel.startswith(_R(paths.SOURCES) + "/") and not name.startswith("00_ОПИСЬ"):
                continue
            yield p


def fix_links(ctx: Ctx, rows: dict, old: str, new: str | None) -> list[str]:
    """Поправить ссылки: полный путь и `[[имя файла]]` (если имя файла в описи одно). new=None — убрать строку media."""
    old_name = Path(old).name
    unique = sum(1 for p in rows if Path(p).name == old_name) <= 1
    touched = []
    for p in md_files(ctx):
        text = p.read_text(encoding="utf-8")
        if old not in text and old_name not in text:
            continue
        orig = text
        if new is None:
            lines = [ln for ln in text.splitlines(keepends=True)
                     if not (unique and ln.strip() in (f'- "[[{old_name}]]"', f"- '[[{old_name}]]'", f"- [[{old_name}]]"))]
            text = "".join(lines)
        else:
            text = text.replace(old, new)
            if unique and Path(new).name != old_name:
                text = text.replace(f"[[{old_name}]]", f"[[{Path(new).name}]]").replace(f"[[{old_name}|", f"[[{Path(new).name}|")
        if text != orig:
            p.write_text(text, encoding="utf-8")
            touched.append(p.relative_to(ctx.root).as_posix())
        if new is None and (old in text or (unique and f"[[{old_name}" in text)):
            print(f"  ⚠ ссылка осталась (убрать руками): {p.relative_to(ctx.root)}")
    return touched


def renumber(ctx: Ctx, old: str, new: str) -> list[str]:
    """Номера людей на снимке (photo_who.py) остаются за ним и под новым именем: прежнее имя запоминаем."""
    f = ctx.root / "3_research" / "tree_data" / "photo_people.json"
    a, b = nfc(Path(old).name), nfc(Path(new).name)
    reg = json.loads(f.read_text(encoding="utf-8")) if f.exists() and a != b else {}
    for e in reg.values():
        if e["file"] == a:
            e.update(file=b, was=[*e.get("was", []), a])
            f.write_text(json.dumps(reg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            return [str(f.relative_to(ctx.root))]
    return []


def cmd_mv(ctx: Ctx, args) -> int:
    rows = load(ctx)
    old, new = args.old, args.new
    if old not in rows:
        raise SystemExit(f"нет в описи: {old}")
    if new in rows or (ctx.root / new).exists():
        raise SystemExit(f"уже есть: {new}")
    row = rows[old]
    if row.get("store") == OPEN and row.get("pushed") and not ctx.open_remote:
        print("⚠ открытое хранилище ([storage.media]) не задано — в облаке файл остался под старым именем")
    elif row.get("store") == OPEN and row.get("pushed"):  # в открытом облаке имя = путь: переименовать и там
        remote_listing(ctx)
        rclone("moveto", ctx.open_remote + ctx._names.get(key(row), old), ctx.open_remote + nfc(new))
    (ctx.root / new).parent.mkdir(parents=True, exist_ok=True)
    if (ctx.root / old).exists():
        (ctx.root / old).rename(ctx.root / new)
    rows.pop(old)
    row["path"] = new
    if row.get("store") == OPEN:
        row["remote"] = new
    rows[new] = row
    ctx._hashes.pop(old, None)
    touched = fix_links(ctx, rows, old, new)
    touched += renumber(ctx, old, new)
    save(ctx, rows)
    print(f"переименовано; ссылки поправлены в {len(touched)} файлах" + "".join(f"\n  {t}" for t in touched))
    return 0


def cmd_rm(ctx: Ctx, args) -> int:
    rows = load(ctx)
    row = rows.get(args.path)
    if not row:
        raise SystemExit(f"нет в описи: {args.path}")
    if row["kind"] in ("family", "audio") and not args.force:
        raise SystemExit("это семейный оригинал: удалять только с --force и после «да» Павла")
    src = ctx.root / args.path
    if src.exists():
        trash = Path(os.environ.get("MEDIA_TRASH") or Path.home() / ".Trash")
        trash.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), trash / f"{src.stem}_{row['sha256'][:8]}{src.suffix}")
    if row.get("store") == OPEN and row.get("pushed") and not ctx.open_remote:
        print("⚠ открытое хранилище ([storage.media]) не задано — из облака файл не убран")
    elif row.get("store") == OPEN and row.get("pushed"):  # родня не должна видеть убранное; облако — в свою корзину
        remote_listing(ctx)
        rclone("deletefile", ctx.open_remote + ctx._names.get(key(row), row["remote"]), check=False)
    rows.pop(args.path)
    ctx._hashes.pop(args.path, None)
    touched = fix_links(ctx, rows | {args.path: row}, args.path, None)
    save(ctx, rows)
    kept = "копия в шифрованном облаке остаётся" if row.get("store") != OPEN else "из открытого облака — в его корзину"
    print(f"убрано в Корзину и из описи; строки media убраны в {len(touched)} файлах; {kept}")
    return 0


def cmd_check_staged(ctx: Ctx, args) -> int:
    staged = subprocess.run(["git", "-C", str(ctx.root), "-c", "core.quotepath=false", "diff", "--cached",
                             "--name-only", "--diff-filter=AM"], capture_output=True, text=True).stdout.splitlines()
    in_git = [p for p in staged if is_media(p) and not p.startswith(CODE_MEDIA)]
    for p in in_git[:20]:
        print(f"✋ медиа в коммите (им место в описи, не в git): {p}")
    review = [p for p in staged if p.startswith(_R(paths.AUDIO_REVIEW) + "/")]
    for p in review[:20]:
        print(f"✋ черновик записи, которую ещё не проверили на личное: {p}")
    return 1 if in_git or review else 0


def cmd_stub(ctx: Ctx, args) -> int:
    """Пустой файл на место каждого файла описи, которого нет на диске, — для проверок без облака (GitHub Actions).
    Проверки тогда отличают «файла нет нигде» от «файл в облаке». Только при CI: на Mac пустышка ушла бы в облако
    поверх настоящего файла."""
    if not os.environ.get("CI"):
        print("✋ stub — только для проверок на GitHub (переменная CI). Здесь нужные файлы — media.py pull")
        return 1
    rows = load(ctx)
    # Рабочая папка на Mac: свой .git (у чистой копии из pre-push .git — файл) и живые снимки. CI=1 здесь — по ошибке:
    # пустышки легли бы на место убранных и переименованных файлов и вернулись в опись нулевыми.
    if not os.environ.get("GITHUB_ACTIONS") and (ctx.root / ".git").is_dir() and any(
            (ctx.root / rel).is_file() and (ctx.root / rel).stat().st_size for rel in rows):
        print("✋ stub — это рабочая папка с настоящими файлами, пустышки сюда не ставим (CI=1 — только для чистой копии)")
        return 1
    stamp = time.time() + 86400  # одно время у всех: «PDF старее страниц» (documents.py) не ловит пустышки
    made = 0
    for rel in rows:
        f = ctx.root / rel
        if not f.exists():
            f.parent.mkdir(parents=True, exist_ok=True)
            f.touch()
            os.utime(f, (stamp, stamp))
            made += 1
    print(f"пустышек по описи: {made}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root")
    ap.add_argument("--remote")
    ap.add_argument("--open-remote")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("add")
    p = sub.add_parser("push")
    p.add_argument("--history", action="store_true")
    p.add_argument("-n", "--dry-run", action="store_true")
    p = sub.add_parser("pull")
    p.add_argument("paths", nargs="*")
    p.add_argument("--all", action="store_true")
    p.add_argument("--history", action="store_true")
    p.add_argument("--dest")
    p = sub.add_parser("verify")
    p.add_argument("--deep", action="store_true")
    p = sub.add_parser("mv")
    p.add_argument("old")
    p.add_argument("new")
    p = sub.add_parser("prune")
    p.add_argument("-n", "--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true")
    p = sub.add_parser("rm")
    p.add_argument("path")
    p.add_argument("--force", action="store_true")
    sub.add_parser("check-staged")
    sub.add_parser("stub")
    args = ap.parse_args(argv)
    ctx = make_ctx(args.root, args.remote, args.open_remote)
    return {"status": cmd_status, "push": cmd_push, "pull": cmd_pull, "verify": cmd_verify, "mv": cmd_mv,
            "rm": cmd_rm, "check-staged": cmd_check_staged, "add": cmd_add, "stub": cmd_stub,
            "prune": cmd_prune}[args.cmd](ctx, args)


if __name__ == "__main__":
    sys.exit(main())
