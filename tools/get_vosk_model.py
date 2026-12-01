"""Скачивает более точную модель распознавания Vosk и подключает её.

    python tools/get_vosk_model.py                 большая казахская модель vosk-model-kz-0.15 (378 МБ)
    python tools/get_vosk_model.py --name vosk-model-small-kz-0.15 --lang kk

По официальной таблице Alpha Cephei (alphacephei.com/vosk/models) большая казахская модель ошибается на 8,06% слов
против 9,60% у маленькой на их проверочных данных (на вашем микрофоне цифры будут другими). Платить за это приходится
памятью и временем запуска: большая модель занимает заметно больше оперативной памяти.
После загрузки скрипт сам пропишет модель в config.json (поле vosk_models). Вернуть прежнюю можно, поправив путь."""
import argparse
import json
import os
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_URL = "https://alphacephei.com/vosk/models/{name}.zip"


def progress(done, total):
    if total > 0:
        sys.stdout.write(f"\r  скачано {done / 1024 ** 2:7.1f} / {total / 1024 ** 2:.1f} МБ ({100 * done // total}%)")
    else:
        sys.stdout.write(f"\r  скачано {done / 1024 ** 2:7.1f} МБ")
    sys.stdout.flush()


def download(url, dst):
    with urllib.request.urlopen(url, timeout=30) as r, open(dst, "wb") as f:
        total, done = int(r.headers.get("Content-Length") or 0), 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            progress(done, total)
    print()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", default="vosk-model-kz-0.15", help="имя модели с alphacephei.com/vosk/models")
    ap.add_argument("--lang", default="kk", choices=("kk", "ru"), help="для какого языка KAR использовать модель")
    ap.add_argument("--url", help="прямая ссылка на zip, если нужна другая")
    args = ap.parse_args()

    models_dir = os.path.join(ROOT, "models")
    target = os.path.join(models_dir, args.name)
    os.makedirs(models_dir, exist_ok=True)
    if os.path.isdir(target):
        print("Модель уже есть:", target)
    else:
        archive = target + ".zip"
        url = args.url or BASE_URL.format(name=args.name)
        print("Скачиваю", url)
        try:
            download(url, archive)
            print("Распаковываю…")
            with zipfile.ZipFile(archive) as z:
                z.extractall(models_dir)
        except Exception as e:
            print("Не получилось:", e)
            print("Скачайте архив вручную со страницы alphacephei.com/vosk/models и распакуйте в папку models.")
            return 1
        finally:
            if os.path.exists(archive):
                os.remove(archive)
    if not os.path.isdir(target):
        print("После распаковки не нашла папку", target, "— проверьте имя модели.")
        return 1

    config = os.path.join(ROOT, "config.json")
    try:
        with open(config, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    paths = dict(cfg.get("vosk_models") or {})
    paths[args.lang] = "models/" + args.name
    cfg["vosk_models"] = paths
    with open(config, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f"Готово: для языка «{args.lang}» теперь используется {args.name}. Перезапустите KAR.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
