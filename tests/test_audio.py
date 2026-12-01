"""Подготовка звука для распознавания и совет по микрофону. Сигналы синтетические: проверяется поведение
фильтра и выравнивания громкости, а не точность распознавания (её нужно мерять на настоящем микрофоне)."""
import numpy as np
import pytest

import voice
from voice import AudioConditioner, mic_advice

RATE = voice.RATE
BLOCK = 4000   # 0,25 с — как блок из микрофона


def tone(freq, amp, blocks=1, offset=0.0, phase_blocks=0):
    n = BLOCK * blocks
    t = (np.arange(n) + phase_blocks * BLOCK) / RATE
    return (amp * np.sin(2 * np.pi * freq * t) + offset).astype(np.float32)


def run(conditioner, signal):
    out = [conditioner.process(signal[i:i + BLOCK]) for i in range(0, len(signal), BLOCK)]
    return np.concatenate(out)


def rms(x):
    return float(np.sqrt(np.mean(np.square(x))))


def test_quiet_speech_like_signal_is_amplified():
    c = AudioConditioner()
    out = run(c, tone(500, 0.015, blocks=16))          # rms ≈ 0.011: тихо
    assert rms(out[-BLOCK * 4:]) > 3 * 0.0106
    assert c.gain > 3


def test_loud_signal_is_reduced_and_never_clips():
    c = AudioConditioner()
    loud = tone(500, 0.9, blocks=10)
    out = run(c, loud)
    assert np.max(np.abs(out)) <= 0.99
    assert rms(out[-BLOCK * 2:]) < 0.5 * rms(loud)       # заметно тише исходного (усиление опустилось до минимума)


def test_silence_stays_silent_and_gain_does_not_grow():
    c = AudioConditioner()
    out = run(c, np.zeros(BLOCK * 8, np.float32))
    assert float(np.max(np.abs(out))) == 0.0 and c.gain == pytest.approx(1.0)


def test_background_noise_is_not_pumped_up():
    rng = np.random.default_rng(1)
    noise = (rng.normal(0, 0.003, BLOCK * 16)).astype(np.float32)     # rms 0.003 — ниже порога речи
    c = AudioConditioner()
    out = run(c, noise)
    assert rms(out[-BLOCK * 4:]) < 0.006 and c.gain < 1.2


def test_dc_offset_is_removed():
    c = AudioConditioner(agc=False)
    out = run(c, tone(500, 0.1, blocks=8, offset=0.2))
    assert abs(float(np.mean(out[-BLOCK * 2:]))) < 0.01


def test_low_rumble_is_cut_and_voice_band_is_kept():
    hum = run(AudioConditioner(agc=False), tone(30, 0.2, blocks=8))
    voice_band = run(AudioConditioner(agc=False), tone(1000, 0.2, blocks=8))
    assert rms(hum[-BLOCK * 2:]) < 0.5 * rms(tone(30, 0.2, blocks=2))
    assert rms(voice_band[-BLOCK * 2:]) > 0.95 * rms(tone(1000, 0.2, blocks=2))


def test_no_jumps_between_blocks():
    c = AudioConditioner()
    out = run(c, tone(400, 0.05, blocks=12))
    jumps = np.abs(np.diff(out))
    assert float(np.max(jumps)) < 0.2            # плавная смена усиления, без щелчков на границах блоков


def test_empty_block_is_ok():
    assert len(AudioConditioner().process(np.zeros(0, np.float32))) == 0


# ---------------------------------------------------------------- Listener.process
def int16(x):
    return (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()


def make_listener(**kw):
    return voice.Listener("model", lambda *a: None, lambda *a: None, lambda *a: None, **kw)


def test_listener_amplifies_quiet_speech_when_auto_gain_is_on():
    quiet = tone(500, 0.015, blocks=16)
    on, off = make_listener(auto_gain=True), make_listener(auto_gain=False)
    out_on = out_off = b""
    for i in range(0, len(quiet), BLOCK):
        chunk = int16(quiet[i:i + BLOCK])
        out_on, out_off = on.process(chunk), off.process(chunk)
    rms_on = rms(np.frombuffer(out_on, np.int16) / 32768)
    rms_off = rms(np.frombuffer(out_off, np.int16) / 32768)
    assert rms_on > 3 * rms_off


def test_listener_noise_gate_still_silences_quiet_blocks():
    listener = make_listener(sensitivity=10, auto_gain=True)    # высокий порог: тихое считается тишиной
    out = listener.process(int16(tone(500, 0.02)))
    assert not np.frombuffer(out, np.int16).any()


# ---------------------------------------------------------------- совет по микрофону
def blocks(rms_value, n=20, clipped=0.0):
    return [(rms_value, clipped)] * n


@pytest.mark.parametrize("data,expected", [
    (blocks(0.001), "mic_silent"),
    (blocks(0.01), "mic_quiet"),
    ([(0.004, 0.0)] * 14 + [(0.08, 0.0)] * 6, "mic_good"),      # паузы тихие, голос чёткий
    (blocks(0.1, clipped=0.05), "mic_loud"),
    ([(0.05, 0.0)] * 15 + [(0.1, 0.0)] * 5, "mic_noisy"),    # фон 0,05 при голосе 0,1: паузы почти такие же громкие
])
def test_mic_advice(data, expected):
    assert mic_advice(data) == expected


def test_mic_advice_needs_enough_data():
    assert mic_advice(blocks(0.1, n=3)) is None


def test_clean_mic_with_quiet_background_is_good():
    data = [(0.004, 0.0)] * 14 + [(0.09, 0.0)] * 6
    assert mic_advice(data) == "mic_good"
