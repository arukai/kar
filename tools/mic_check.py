"""Проверка микрофона и распознавания: что слышит KAR на самом деле.

Запуск (из папки проекта):
    python tools/mic_check.py                 записать 6 секунд с микрофона и разобрать
    python tools/mic_check.py --seconds 10    дольше
    python tools/mic_check.py --lang ru       проверять русским (по умолчанию язык из config.json)
    python tools/mic_check.py --wav my.wav    разобрать готовую запись вместо микрофона

Что делает: показывает громкость и шум, даёт совет, затем распознаёт одну и ту же запись тремя способами:
Vosk как есть, Vosk после подготовки звука (как в KAR) и Google. Записи сохраняются в папку mic_test/.
Так видно, кто виноват в «чужих словах»: микрофон (тихо, шумно, обрезается) или сама модель."""
import argparse
import json
import os
import sys
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402

import voice  # noqa: E402

RATE = voice.RATE
BLOCK = 4000
ADVICE = {
    "mic_good": "Громкость и шум в норме: если слова всё равно «чужие», дело в модели распознавания (см. ниже).",
    "mic_quiet": "Звук очень тихий. Поднесите микрофон ближе, поднимите громкость микрофона в Windows "
                 "(Параметры → Система → Звук → Ввод) или усиление в настройках KAR.",
    "mic_loud": "Звук слишком громкий и обрезается. Отодвиньтесь или уменьшите громкость микрофона в Windows.",
    "mic_noisy": "Фоновый шум почти как голос. Найдите тихое место или возьмите наушники с микрофоном.",
    "mic_silent": "Почти ничего не слышно. Проверьте, что выбран нужный микрофон и он не выключен.",
}


def load_config():
    try:
        with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def read_wav(path):
    with wave.open(path, "rb") as w:
        rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        if width != 2:
            raise SystemExit("Нужен WAV 16 бит (PCM).")
        data = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32)
    if channels > 1:
        data = data.reshape(-1, channels)[:, 0]
    if rate != RATE:
        n = int(len(data) * RATE / rate)
        data = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data).astype(np.float32)
    return data


def record(seconds, device):
    import sounddevice as sd
    print(f"Говорите обычным голосом {seconds} с (например: «КАР, ютубты аш» или «открой ютуб»)…")
    data = sd.rec(int(seconds * RATE), samplerate=RATE, channels=1, dtype="int16",
                  device=voice.resolve_device(device))
    sd.wait()
    return data[:, 0].astype(np.float32)


def save_wav(path, samples):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.clip(samples, -32768, 32767).astype(np.int16).tobytes())


def block_stats(samples):
    blocks = []
    for i in range(0, len(samples) - BLOCK + 1, BLOCK):
        x = samples[i:i + BLOCK]
        blocks.append((float(np.sqrt(np.mean(x * x))) / 32768, float(np.mean(np.abs(x) >= 32767))))
    return blocks


def condition(samples):
    c = voice.AudioConditioner()
    out = [c.process(samples[i:i + BLOCK] / 32768.0) * 32768.0 for i in range(0, len(samples), BLOCK)]
    return np.concatenate(out) if out else samples


def vosk_text(model, samples):
    import vosk
    rec = vosk.KaldiRecognizer(model, RATE)
    data = np.clip(samples, -32768, 32767).astype(np.int16).tobytes()
    for i in range(0, len(data), 8000):
        rec.AcceptWaveform(data[i:i + 8000])
    return json.loads(rec.FinalResult()).get("text", "").strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seconds", type=float, default=6)
    ap.add_argument("--lang", choices=("kk", "ru"))
    ap.add_argument("--wav")
    args = ap.parse_args()
    cfg = load_config()
    lang = args.lang or cfg.get("language", "kk")

    if args.wav:
        samples = read_wav(args.wav)
    else:
        print("Микрофоны:", ", ".join(voice.input_devices()) or "не найдены")
        print("Выбран:", cfg.get("mic_device") or voice.default_input_name())
        samples = record(args.seconds, cfg.get("mic_device"))
    save_wav(os.path.join(ROOT, "mic_test", "raw.wav"), samples)

    blocks = block_stats(samples)
    levels = sorted(b[0] for b in blocks) or [0.0]
    print(f"\nГромкость (0..1): тихие паузы {levels[len(levels) // 10]:.4f}, голос {levels[int(len(levels) * 0.9)]:.4f}, "
          f"обрезано {100 * sum(b[1] for b in blocks) / max(1, len(blocks)):.2f}% отсчётов")
    advice = voice.mic_advice(blocks)
    print("Совет:", ADVICE.get(advice, "записи мало для совета, говорите дольше"))

    conditioned = condition(samples)
    save_wav(os.path.join(ROOT, "mic_test", "conditioned.wav"), conditioned)

    models = cfg.get("vosk_models") or {"kk": "models/vosk-model-small-kz-0.15", "ru": "models/vosk-model-small-ru-0.22"}
    path = os.path.join(ROOT, models.get(lang, ""))
    print(f"\nЯзык: {lang}. Модель: {os.path.basename(path)}")
    try:
        import vosk
        vosk.SetLogLevel(-1)
        model = vosk.Model(voice.ascii_model_path(path))
        print("Vosk как есть            :", vosk_text(model, samples) or "(ничего)")
        print("Vosk после подготовки    :", vosk_text(model, conditioned) or "(ничего)")
    except Exception as e:
        print("Vosk не запустился:", e)
    google = voice.google_stt(np.clip(samples, -32768, 32767).astype(np.int16).tobytes(), "kk-KZ" if lang == "kk" else "ru-RU")
    print("Google                   :", google or "(не разобрал или нет связи, подробности в kar.log)")
    print("\nЗаписи: mic_test\\raw.wav (с микрофона) и mic_test\\conditioned.wav (после подготовки). Их можно послушать.")
    print("Если Google понимает, а Vosk нет: модель слабая. Попробуйте большую: python tools/get_vosk_model.py")
    print("Если не понимают оба: микрофон (тихо, шумно, далеко), смотрите «Совет» выше.")


if __name__ == "__main__":
    main()
