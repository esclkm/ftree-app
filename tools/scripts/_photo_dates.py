"""Когда сделан снимок — «от и до» — для сайта, photo_dates.py и photo_watch.py. Сам не запускается.

Год снимка берётся по старшинству (when):
  1. вручную — слово владельца дерева (rodo photo-dates decide);
  2. запись — дата в описи, подписи или имени файла (photo_info.year), затем надпись на снимке или обороте (decide --written);
  3. оценка — по возрасту людей, по той же съёмке, по виду снимка (rodo photo-dates suggest). Записанную дату не перекрывает.

Первое, надписи и третье лежат в дереве, под git (paths.PHOTO_DATES), строкой на картинку. Снимок узнаётся по самой
картинке, как в _photo_decided.py: переименование и имена на лицах ничего не ломают. Имя файла в строке — для глаз и для
машины, где вместо фото пустышки (GitHub).
"""
from __future__ import annotations

import datetime
import functools
import re
from dataclasses import dataclass
from pathlib import Path

import _photo_decided
import paths
import photo_info

N = photo_info.N
HEAD = ("снимок", "от", "до", "основа", "уверенность", "почему", "дата", "файл")
MANUAL, WRITTEN, AGES, SHOOT, LOOK = "вручную", "надпись", "возраст людей", "та же съёмка", "вид снимка"
RECORD = "запись"                                  # прочли из описи или имени (photo_info); в файле — только у копий: записано у другого файла кадра
GUESSES = (AGES, SHOOT, LOOK)
SAID = (MANUAL, WRITTEN)                           # слово человека: пересчёт его не трогает
RANK = (MANUAL, WRITTEN, RECORD, AGES, SHOOT, LOOK)        # от сильного к слабому
SURE = ("высокая", "средняя", "низкая")


@dataclass(frozen=True)
class When:
    """Когда снято: не раньше lo, не позже hi (None — с этой стороны не известно). year — одно число, для порядка."""
    lo: int | None
    hi: int | None
    year: int
    basis: str
    sure: str = ""
    why: str = ""

    @property
    def guess(self) -> bool:
        """Оценила программа. Надпись, которую прочла она, а не человек (уверенность не «высокая»), — тоже пока оценка."""
        return self.basis in GUESSES or self.basis == WRITTEN and self.sure != SURE[0]

    @property
    def rough(self) -> bool:
        return self.guess or self.lo != self.hi

    def fields(self) -> dict:
        """Для data/*.json сайта: year — одно число для порядка; from и to — только если год не точный."""
        ends = {} if self.lo == self.hi else {k: v for k, v in (("from", self.lo), ("to", self.hi)) if v is not None}
        return {"year": self.year, **ends, **({"approx": True} if self.rough else {}), **({"guess": True} if self.guess else {})}

    @property
    def label(self) -> str:
        return label(self.lo, self.hi, self.year, self.guess)


@dataclass(frozen=True)
class Row:
    key: str
    lo: int | None
    hi: int | None
    basis: str
    sure: str
    why: str
    day: str
    file: str

    def when(self) -> When:
        return When(self.lo, self.hi, middle(self.lo, self.hi), self.basis, self.sure, self.why)


def middle(lo: int | None, hi: int | None) -> int:
    return (lo + hi) // 2 if lo is not None and hi is not None else lo if lo is not None else hi


def label(lo: int | None, hi: int | None, year: int, guess: bool) -> str:
    """«1976», «1976–1980», «1930-е», «до 1965»; оценка — со знаком ≈. «Около 1965» из описи (±ROUGH) — «≈ 1965»."""
    about = "≈ " if guess else ""
    if lo is None or hi is None:
        return f"{about}{'до' if lo is None else 'после'} {year}"
    if lo == hi:
        return f"{about}{lo}"
    if lo % 10 == 0 and hi % 10 == 9:
        return f"{about}{lo}-е" + (f"–{hi - 9}-е" if hi - lo > 9 else "")
    if not guess and (year - lo, hi - year) == (photo_info.ROUGH,) * 2:
        return f"≈ {year}"
    return f"{about}{lo}–{hi}"


# ---------- что написал человек ----------

Y = r"(1[89]\d\d|20\d\d)"
DEC = r"(1[89]|20)?(\d0)-?[ех]"


def parse(text: str) -> tuple[int | None, int | None]:
    """«1976», «1976–1980», «30-е», «1930-е–1940-е», «1970-80-е», «около 1965», «до 1965», «после 1965» → (от, до).
    Непонятное — ошибка: опечатка не должна стать годом."""
    t = re.sub(r"\s*[-–—]\s*", "-", N(text).strip().lower())
    t = re.sub(r"\s*(?:гг?\.?|годы?|года)$", "", t)

    def ten(century, n):
        return int((century or ("20" if int(n) < 20 else "19")) + n)
    if m := re.fullmatch(Y, t):
        got = int(m[1]), int(m[1])
    elif m := re.fullmatch(rf"{Y}-(\d\d(?:\d\d)?)", t):
        got = int(m[1]), int(m[2] if len(m[2]) == 4 else m[1][:2] + m[2])
    elif m := re.fullmatch(DEC, t):
        got = ten(m[1], m[2]), ten(m[1], m[2]) + 9
    elif m := re.fullmatch(rf"(1[89]|20)?(\d0)(?:-?[ех])?-{DEC}", t):
        a = ten(m[1] or m[3], m[2])
        got = a, ten(m[3] or str(a)[:2], m[4]) + 9
    elif m := re.fullmatch(rf"(?:около|ок\.?|примерно|≈|~)\s*{Y}", t):
        got = int(m[1]) - photo_info.ROUGH, int(m[1]) + photo_info.ROUGH
    elif m := re.fullmatch(rf"(до|не позже|после|не раньше)\s+{Y}", t):
        got = (None, int(m[2])) if m[1] in ("до", "не позже") else (int(m[2]), None)
    else:
        raise ValueError(f"не понял год: «{text}». Можно: 1976, 1976–1980, 1930-е, 30-е, 1930-е–1940-е, около 1965, до 1965, после 1965")
    if None not in got and got[0] > got[1]:
        raise ValueError(f"«{text}»: конец раньше начала")
    if (got[0] or got[1]) > datetime.date.today().year:
        raise ValueError(f"«{text}»: этот год ещё не наступил")
    return got


# ---------- файл ----------

def load(file: Path | None = None) -> dict[str, Row]:
    """{отпечаток картинки: строка}"""
    f = file or paths.PHOTO_DATES
    if not f.exists():
        return {}
    out = {}
    for n, ln in enumerate(f.read_text(encoding="utf-8").splitlines()[1:], 2):
        if not ln.strip():
            continue
        r = ln.split("\t")
        if len(r) != len(HEAD) or r[3] not in RANK or not (r[1] or r[2]) or any(x and not re.fullmatch(r"\d{4}", x) for x in r[1:3]):
            raise SystemExit(f"{f.name}, строка {n}: не по образцу ({', '.join(HEAD)}): {ln[:120]}")
        out[r[0]] = Row(r[0], int(r[1]) if r[1] else None, int(r[2]) if r[2] else None, *r[3:7], N(r[7]))
    return out


def save(rows: dict[str, Row], file: Path | None = None) -> None:
    out = file or paths.PHOTO_DATES
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [HEAD] + [(r.key, str(r.lo or ""), str(r.hi or ""), r.basis, r.sure, re.sub(r"\s+", " ", r.why), r.day, r.file)
                      for r in sorted(rows.values(), key=lambda r: (r.file, r.key))]
    tmp = out.with_suffix(".tmp")
    tmp.write_text("\n".join("\t".join(x) for x in lines) + "\n", encoding="utf-8")
    tmp.replace(out)
    forget()


def forget() -> None:
    for f in (_rows, _names, _where):
        f.cache_clear()


@functools.cache
def _rows() -> dict[str, Row]:
    return load()


@functools.cache
def _names() -> dict[str, Row]:
    return {r.file: r for r in _rows().values()}


@functools.cache
def _where() -> dict[str, Path]:
    import avatar
    return avatar.media_paths()


@functools.cache
def _key(path: Path, _changed: int) -> str:
    return _photo_decided.key(path)


def row_of(name: str, path: Path | None = None) -> Row | None:
    """Строка файла о снимке. Картинки на диске нет (или пустышка) — узнаём по имени."""
    if not _rows():
        return None
    name = N(Path(name).name)
    path = path or _where().get(name)
    if path and path.exists() and path.stat().st_size:
        return _rows().get(_key(path, path.stat().st_mtime_ns))
    return _names().get(name)


# ---------- когда снято ----------

def recorded(name: str, inf: dict | None = None) -> When | None:
    """Дата, записанная в описи, подписи или имени файла."""
    inf = inf if inf is not None else photo_info.info(name)
    if not (y := photo_info.year(name, inf)):
        return None
    return When(*photo_info.year_range(name, y, inf), y, RECORD)


def when(name: str, path: Path | None = None) -> When | None:
    """Когда сделан снимок — с учётом старшинства; ничего не известно — None."""
    row = row_of(name, path)
    if row and row.basis == MANUAL:
        return row.when()
    return recorded(name) or (row.when() if row else None)


def year(name: str) -> int | None:
    """Год для порядка снимков; у промежутка — середина."""
    w = when(name)
    return w.year if w else None
