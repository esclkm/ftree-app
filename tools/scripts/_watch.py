"""Общее у слежений за папками (audio_watch.py, photo_watch.py): запуск от macOS, замок, состояние, лог, уведомление.
Сам не запускается.

macOS (launchd) зовёт «<скрипт> run», когда в папке что-то появилось. WatchPaths видит только саму папку, не вложенные:
кому это важно, перечисляет вложенные и задаёт every — запуск ещё и раз в столько-то секунд.
"""
import contextlib
import datetime
import fcntl
import json
import os
import plistlib
import subprocess
import time
from pathlib import Path

import destinations
import paths


class Watch:
    def __init__(self, name: str):
        self.name = name                                          # «audio-watch»; файлы в кэше — audio_watch.*
        stem = name.replace("-", "_")
        self.state, self.log_file, self.lock_file = [paths.CACHE / f"{stem}.{e}" for e in ("json", "log", "lock")]
        self.label = f"com.ftree.{destinations.tree_name()}.{name}"   # своё у каждого дерева: два дерева — два слежения
        self.plist = Path.home() / "Library" / "LaunchAgents" / f"{self.label}.plist"

    def log(self, msg: str) -> None:
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        with self.log_file.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")

    def load(self, empty: dict) -> dict:
        return json.loads(self.state.read_text(encoding="utf-8")) if self.state.exists() else empty

    def save(self, st: dict) -> None:
        self.state.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.state)

    @contextlib.contextmanager
    def alone(self):
        """Замок от второго прохода: True — мы одни; False — проход уже идёт."""
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.lock_file, "w") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
            else:
                yield True

    def install(self, script: str, folders: list[Path], every: int = 0, kind: str = "Background") -> str:
        """Поставить слежение; возвращает ошибку launchctl или пусто."""
        self.plist.parent.mkdir(parents=True, exist_ok=True)
        conf = {"Label": self.label, "ProgramArguments": [str(paths.PY), str(Path(script).resolve()), "run"],
                "WatchPaths": [str(f) for f in folders], "WorkingDirectory": str(paths.ROOT),
                "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
                "StandardOutPath": str(self.log_file), "StandardErrorPath": str(self.log_file), "ProcessType": kind}
        if every:
            conf["StartInterval"] = every
        with self.plist.open("wb") as f:
            plistlib.dump(conf, f)
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{self.label}"], capture_output=True)
        r = subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(self.plist)], capture_output=True, text=True)
        return (r.stderr.strip() or f"код {r.returncode}") if r.returncode else ""

    def uninstall(self) -> None:
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{self.label}"], capture_output=True)
        self.plist.unlink(missing_ok=True)

    def on(self) -> bool:
        return subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{self.label}"], capture_output=True).returncode == 0


def notify(text: str) -> None:
    subprocess.run(["osascript", "-e", f'display notification {json.dumps(text, ensure_ascii=False)} with title "Родословная"'],
                   capture_output=True)


def settled(files: list[Path], wait: float = 5, rounds: int = 3) -> list[Path]:
    """Дождаться конца копирования: размер не менялся три замера подряд. Возвращает докопированные; исчезнувших нет."""
    last, same = {}, dict.fromkeys(files, 0)
    while any(n < rounds for n in same.values()):
        for p in list(same):
            try:
                size = p.stat().st_size
            except OSError:
                del same[p]
                continue
            same[p] = same[p] + 1 if size == last.get(p) and size > 0 else 0
            last[p] = size
        time.sleep(wait)
    return list(same)
