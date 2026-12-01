"""Замеры производительности KAR (практическая работа №7).

Запуск:  python tools/bench.py            (из папки проекта)
Что меряет: время (time.perf_counter), процессорное время (time.process_time) и прирост памяти процесса (psutil).
Каждая операция повторяется REPEATS раз на каждом уровне нагрузки. Результат: таблица в консоли и bench_results.json.
Windows-функции и сеть не используются: меряются разбор команд, хранение и сканирование файлов."""
import ctypes
import datetime
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
if not hasattr(ctypes, "windll"):          # запуск вне Windows (песочница)
    ctypes.windll = MagicMock()
for _name in ("winreg", "winsound"):
    sys.modules.setdefault(_name, MagicMock())

import psutil  # noqa: E402

REPEATS = 5
LEVELS = (100, 1000, 10000)
KAZAKH = ["ютубты аш", "қараңғы тема қос", "дыбысты арттыр", "флешканы шығар", "батарея заряды қанша",
          "Word ашып сәлем деп жаз", "спотифайды ашып махаббат әнін ізде", "бұл команда емес", "жарықтықты азайт"]
RUSSIAN = ["открой ютуб", "громче", "сколько заряда", "включи темную тему", "найди рецепт борща",
           "поставь таймер на 5 минут", "какая погода в алматы", "сделай скриншот", "закрой блокнот",
           "включи игровой режим", "что запускается с windows", "это совсем не команда"]


def measure(fn, level):
    """Один замер: (секунды, секунды процессора, прирост памяти в МБ)."""
    proc = psutil.Process()
    rss0 = proc.memory_info().rss
    c0, t0 = time.process_time(), time.perf_counter()
    fn(level)
    t1, c1 = time.perf_counter(), time.process_time()
    return t1 - t0, c1 - c0, (proc.memory_info().rss - rss0) / 1024 ** 2


def run(name, fn, levels):
    rows = []
    for level in levels:
        samples = [measure(fn, level) for _ in range(REPEATS)]
        wall = [s[0] for s in samples]
        rows.append({"operation": name, "level": level, "repeats": REPEATS,
                     "wall_s": wall, "wall_mean_s": statistics.mean(wall), "wall_min_s": min(wall),
                     "wall_max_s": max(wall), "wall_stdev_s": statistics.pstdev(wall),
                     "cpu_mean_s": statistics.mean(s[1] for s in samples),
                     "mem_delta_mb": max(s[2] for s in samples)})
    return rows


def make_actions(tmp):
    import actions as A
    A.AppIndex.build = lambda self: None
    cfg = {"sites": {"ютуб": "https://www.youtube.com"}, "apps": {}, "app_aliases": {}, "replies": {}, "city": "Алматы"}
    return A, A.Actions(cfg, tmp, None)


def main():
    import kazakh
    import pcctl
    import reminders as R
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        A, act = make_actions(tmp)

        def route_lookup(n):                       # OP-1: поиск маршрута для n фраз
            phrases = (RUSSIAN * (n // len(RUSSIAN) + 1))[:n]
            for p in phrases:
                c = A.norm(p)
                for pattern, _fn in act.routes:
                    if __import__("re").search(pattern, c):
                        break

        def canon(n):                              # OP-2: перевод казахских фраз в команды
            phrases = (KAZAKH * (n // len(KAZAKH) + 1))[:n]
            for p in phrases:
                kazakh.canon(p)

        def scan_files(n):                         # OP-3: сканирование n файлов (очистка диска)
            folder = os.path.join(tmp, f"scan{n}")
            if not os.path.isdir(folder):
                os.makedirs(folder)
                for i in range(n):
                    with open(os.path.join(folder, f"f{i}.tmp"), "wb") as f:
                        f.write(b"x" * 64)
                    os.utime(os.path.join(folder, f"f{i}.tmp"), (1000, 1000))
            pcctl.old_files(folder, days=2)

        def reminders_store(n):                    # OP-4: n напоминаний: добавление и загрузка
            path = os.path.join(tmp, "rem.json")
            if os.path.exists(path):
                os.remove(path)
            now = datetime.datetime(2026, 11, 21, 10, 0)
            r = R.Reminders(path, clock=lambda: now)
            for i in range(n):
                r.add(now + datetime.timedelta(minutes=i + 1), f"дело {i}")
            R.Reminders(path, clock=lambda: now).upcoming()

        def handle_readonly(n):                    # OP-5: handle() для команд без побочных эффектов
            phrases = ["сколько оперативной памяти", "сколько заряда батареи", "сколько места на диске"]
            for i in range(n):
                act.handle(phrases[i % 3])

        results += run("OP-1 поиск маршрута (фраз)", route_lookup, LEVELS)
        results += run("OP-2 kazakh.canon (фраз)", canon, LEVELS)
        results += run("OP-3 сканирование файлов (шт.)", scan_files, LEVELS)
        results += run("OP-4 хранилище напоминаний (шт.)", reminders_store, (100, 500, 2000))
        results += run("OP-5 handle() без побочных эффектов (вызовов)", handle_readonly, (30, 300, 3000))

    starts = []                                    # OP-6: время импорта (холодный старт модулей)
    for _ in range(REPEATS):
        t0 = time.perf_counter()
        subprocess.run([sys.executable, "-c", "import sys,ctypes;from unittest.mock import MagicMock;"
                        "sys.modules.setdefault('winreg',MagicMock());sys.modules.setdefault('winsound',MagicMock());"
                        "ctypes.windll=getattr(ctypes,'windll',MagicMock());import actions"],
                       cwd=ROOT, check=False, capture_output=True)
        starts.append(time.perf_counter() - t0)
    results.append({"operation": "OP-6 импорт actions.py (холодный)", "level": 1, "repeats": REPEATS, "wall_s": starts,
                    "wall_mean_s": statistics.mean(starts), "wall_min_s": min(starts), "wall_max_s": max(starts),
                    "wall_stdev_s": statistics.pstdev(starts), "cpu_mean_s": None, "mem_delta_mb": None})

    env = {"python": sys.version.split()[0], "os": platform.platform(), "cpu_count": os.cpu_count(),
           "ram_gb": round(psutil.virtual_memory().total / 1024 ** 3, 1), "repeats": REPEATS,
           "routes": len(act.routes), "kazakh_rules": len(kazakh.RULES)}
    with open(os.path.join(ROOT, "bench_results.json"), "w", encoding="utf-8") as f:
        json.dump({"env": env, "results": results}, f, ensure_ascii=False, indent=1)
    print(json.dumps(env, ensure_ascii=False))
    for r in results:
        print(f"{r['operation']:<52} {r['level']:>6}  среднее {r['wall_mean_s'] * 1000:9.1f} мс  "
              f"min {r['wall_min_s'] * 1000:9.1f}  max {r['wall_max_s'] * 1000:9.1f}  "
              f"память +{(r['mem_delta_mb'] or 0):.1f} МБ")


if __name__ == "__main__":
    main()
