"""Память о решениях по похожим снимкам — для photo_same.py и photo_watch.py. Сам не запускается.

Решение хранится в дереве, под git (paths.PHOTO_DECIDED), строкой на пару: «один кадр, берём такой-то», «разные кадры»,
«свели в такой-то файл». Пара узнаётся по содержимому картинок, а не по именам: переименование решения не ломает. Имена
файлов в строке — только для глаз. Решили пару заново — новая строка встаёт вместо старой.
"""
import datetime
import hashlib
from pathlib import Path

import paths

HEAD = ("снимок_1", "снимок_2", "решение", "файл", "дата", "имена")
ONE, DIFFERENT, MERGED = "один кадр, берём", "разные кадры", "свели в"
SAME = "один кадр"   # какой из снимков брать, ещё не сказано: пара остаётся в «ждут решения»


def key(path: Path) -> str:
    """Отпечаток картинки. У jpg — без служебных полей: имена людей на лицах (photo_faces.py) пишут внутрь файла, а
    снимок остаётся тем же."""
    data = path.read_bytes()
    h = hashlib.sha256()
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 4 <= len(data) and data[i] == 0xff and data[i + 1] != 0xda:
            size = 2 + int.from_bytes(data[i + 2:i + 4], "big")
            if not (0xe0 <= data[i + 1] <= 0xef or data[i + 1] == 0xfe):
                h.update(data[i:i + size])
            i += size
        data = data[i:]
    h.update(data)
    return h.hexdigest()[:32]


def pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a <= b else (b, a)


def load() -> dict[tuple[str, str], list[str]]:
    """{(отпечаток, отпечаток): [решение, файл, дата, имена]}"""
    f = paths.PHOTO_DECIDED
    if not f.exists():
        return {}
    rows = [ln.split("\t") for ln in f.read_text(encoding="utf-8").splitlines()[1:] if ln.strip()]
    return {pair(r[0], r[1]): r[2:] for r in rows if len(r) == len(HEAD)}


def closed() -> dict[tuple[str, str], list[str]]:
    """Пары, о которых решено всё: их больше не показываем."""
    return {k: v for k, v in load().items() if v[0] != SAME}


def decide(files: list[Path], answer: str, result: Path | None = None) -> int:
    """Записать ответ про каждую пару из files; возвращает, сколько пар."""
    known, keys = load(), {f: key(f) for f in files}
    n = 0
    for i, a in enumerate(files):
        for b in files[i + 1:]:
            names = " = ".join(paths.rel(f.resolve()) for f in (a, b))
            known[pair(keys[a], keys[b])] = [answer, paths.rel(result.resolve()) if result else "",
                                             f"{datetime.date.today():%Y-%m-%d}", names]
            n += 1
    out = paths.PHOTO_DECIDED
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text("\n".join("\t".join(r) for r in [HEAD, *([*k, *v] for k, v in sorted(known.items()))]) + "\n", encoding="utf-8")
    tmp.replace(out)
    return n


def all_decided(keys: list[str], known: dict) -> bool:
    return all(pair(a, b) in known for i, a in enumerate(keys) for b in keys[i + 1:])
