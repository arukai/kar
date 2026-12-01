"""Ввод текста: пробел и Enter печатаются настоящими клавишами, остальное — юникод-символами."""
import pytest

import automation as A
import kazakh


@pytest.fixture
def sent(monkeypatch):
    """Записывает всё, что отправлено через SendInput: список (wVk, wScan, flags)."""
    events = []

    def fake_send_input(n, arr, size):
        for i in range(n):
            ki = arr[i].u.ki
            events.append((ki.wVk, ki.wScan, ki.dwFlags))
        return n
    monkeypatch.setattr(A.u, "SendInput", fake_send_input)
    monkeypatch.setattr(A.time, "sleep", lambda *_: None)
    return events


def test_space_is_a_real_space_key_not_a_unicode_packet(sent):
    A.type_text("a b")
    assert sent == [(0, ord("a"), 4), (0, ord("a"), 6),        # буква: юникод, нажатие и отпускание
                    (0x20, 0x39, 0), (0x20, 0x39, 2),          # пробел: настоящая клавиша Space
                    (0, ord("b"), 4), (0, ord("b"), 6)]


def test_no_plus_is_sent_for_spaces(sent):
    A.type_text("привет мир как дела")
    plus = [e for e in sent if e[1] == ord("+")]
    assert plus == []
    assert sum(1 for e in sent if e[0] == 0x20 and e[2] == 0) == 3   # три пробела = три нажатия Space


def test_plus_sign_in_text_is_still_typed_as_plus(sent):
    A.type_text("2+2")
    assert [e[1] for e in sent if e[2] == 4] == [ord("2"), ord("+"), ord("2")]


def test_newline_is_enter_and_cyrillic_stays_unicode(sent):
    A.type_text("ә\nү")
    assert (0x0D, 0x1C, 0) in sent
    assert (0, ord("ә"), 4) in sent and (0, ord("ү"), 4) in sent


def test_empty_text_sends_nothing(sent):
    A.type_text("")
    assert sent == []


# ---------- что именно печатается: текст как сказан/написан, без «порчи» нормализацией
@pytest.fixture
def typed(actions, monkeypatch):
    import actions as AC
    out = []
    monkeypatch.setattr(A, "input_text", lambda t: out.append(t))
    monkeypatch.setattr(A, "foreground_is_own", lambda: False)
    monkeypatch.setattr(A, "foreground_title", lambda: "Документ1 - Word")
    monkeypatch.setattr(A, "find_window", lambda kw: None)
    monkeypatch.setattr(A, "refocus", lambda ctx, timeout=6: 1)
    monkeypatch.setattr(A, "restore_external", lambda: None)
    monkeypatch.setattr(A, "snapshot_windows", lambda: set())
    monkeypatch.setattr(A, "wait_new_window", lambda *a, **k: 1)
    monkeypatch.setattr(AC, "send_keys", lambda k: None)
    monkeypatch.setattr(AC.time, "sleep", lambda *_: None)
    actions.out = out
    return actions


@pytest.mark.parametrize("phrase,expected", [
    ("напиши Привет, мир!", "Привет, мир!"),
    ("напиши 2+2=4", "2+2=4"),
    ("напиши Привет, Мир и отправь", "Привет, Мир"),
    ("Напиши привет мир", "привет мир"),
    ("напечатай Иван Иванов, 25 лет", "Иван Иванов, 25 лет"),
    ("напиши в поиске Котики Прикол", "Котики Прикол"),
])
def test_typed_text_keeps_case_punctuation_and_plus(typed, phrase, expected):
    typed.handle(phrase)
    assert typed.out == [expected]


def test_chain_keeps_text_as_written(typed):
    typed.handle_one = lambda s: __import__("actions").Reply("ок")
    typed.handle("открой блокнот и напиши Привет, Алия! 2+2")
    assert typed.out == ["Привет, Алия! 2+2"]


def test_kazakh_phrase_keeps_original_letters(typed):
    """Казахская фраза: после перевода в команду регистр и знаки уже потеряны, текст берётся из исходной фразы."""
    original = "Word ашып Сәлем, Әлем деп жаз"
    typed._orig, typed._raw = original, kazakh.canon(original)
    assert typed._raw == "открой ворд и напиши сәлем әлем"
    assert typed._restore_typed("сәлем әлем") == "Сәлем, Әлем"


def test_falls_back_to_normalized_text_when_raw_does_not_match(typed):
    typed._raw = "что-то совсем другое"
    assert typed._restore_typed("привет мир") == "привет мир"
