"""Ожидание окна запущенной программы (Word и др.): не сдаваться, если фокус сразу не дался."""
import pytest

import automation as A


class World:
    """Подмена Windows: по «времени» меняется набор окон; каждое окно — (заголовок, exe, получится ли сфокусировать)."""
    def __init__(self, monkeypatch):
        self.now, self.windows, self.alive, self.focused, self.focus_calls = 0.0, {}, set(), None, []
        monkeypatch.setattr(A.time, "time", lambda: self.now)
        monkeypatch.setattr(A.time, "sleep", lambda s: setattr(self, "now", self.now + max(s, 0.01)))
        monkeypatch.setattr(A, "snapshot_windows", lambda: {h for h in self.windows if h in self.alive})
        monkeypatch.setattr(A, "window_title", lambda h: self.windows[h][0] if h in self.windows else "")
        monkeypatch.setattr(A, "window_exe", lambda h: self.windows[h][1] if h in self.windows else None)
        monkeypatch.setattr(A, "_area", lambda h: 1000 + h)
        monkeypatch.setattr(A, "is_foreground", lambda h: self.focused == h)
        monkeypatch.setattr(A.u, "IsWindow", lambda h: h in self.alive)

        def focus(h):
            self.focus_calls.append(h)
            ok = self.windows[h][2](self)
            if ok:
                self.focused = h
            return ok
        monkeypatch.setattr(A, "focus", focus)


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


def test_returns_the_new_window_of_the_right_program(world):
    world.windows = {1: ("Документ1 - Word", r"C:\Office\WINWORD.EXE", lambda w: True),
                     2: ("Блокнот", r"C:\Windows\notepad.exe", lambda w: True)}
    world.alive = {1, 2}
    assert A.wait_new_window(before=set(), timeout=10, process=("winword.exe",)) == 1


def test_ignores_windows_that_existed_before(world):
    world.windows = {1: ("Старый документ - Word", r"C:\WINWORD.EXE", lambda w: True)}
    world.alive = {1}
    assert A.wait_new_window(before={1}, timeout=3, process=("winword.exe",)) is None


def test_does_not_give_up_when_focus_fails_at_first(world):
    """Окно уже есть, но фокус удаётся только со второй-третьей попытки (Word ещё грузится)."""
    world.windows = {7: ("Word", r"C:\WINWORD.EXE", lambda w: len(w.focus_calls) >= 3)}
    world.alive = {7}
    assert A.wait_new_window(before=set(), timeout=20, process=("winword.exe",)) == 7
    assert len(world.focus_calls) == 3


def test_splash_screen_that_disappears_is_skipped(world):
    """Заставка появилась и исчезла (IsWindow=False), настоящее окно пришло позже."""
    world.windows = {5: ("Word", r"C:\WINWORD.EXE", lambda w: False),
                     6: ("Документ1 - Word", r"C:\WINWORD.EXE", lambda w: True)}
    world.alive = {5}
    original_sleep = A.time.sleep

    def sleep(s):
        original_sleep(s)
        if world.now > 1.0:
            world.alive.discard(5)
            world.alive.add(6)
    A.time.sleep = sleep
    assert A.wait_new_window(before=set(), timeout=20, process=("winword.exe",)) == 6


def test_timeout_returns_none_and_logs_what_was_seen(world):
    import logging

    class Catch(logging.Handler):
        def __init__(self):
            super().__init__()
            self.lines = []

        def emit(self, record):
            self.lines.append(record.getMessage())
    handler = Catch()
    logging.getLogger("kar").addHandler(handler)
    logging.getLogger("kar").setLevel(logging.INFO)
    try:
        world.windows = {3: ("Какое-то окно", r"C:\other.exe", lambda w: True)}
        world.alive = {3}
        assert A.wait_new_window(before=set(), timeout=5, process=("winword.exe",)) is None
    finally:
        logging.getLogger("kar").removeHandler(handler)
    text = " ".join(handler.lines)
    assert "other.exe" in text and "Видели новые окна" in text
